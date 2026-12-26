"""Tally v5's acceptance scenarios: each states what its source says and what the model adds.

The numbers these runs produce are findings for the design note, not gates: the assertions pin the
mechanism, and `FINDINGS` collects the measured values (stop rule: a scenario that runs is done).
Most run the v5 deployment itself with fewer replicas and tenants; each says what it changed.

Run: python3 -m unittest discover -s tests -p test_v5_scenarios.py
"""
import json
import unittest
from unittest import mock

import model_path  # noqa: F401
from tally.components.querier import Querier
from tally.media.gossip import GossipNode
from tally.media.kv import ConsensusClient, ConsensusServer
from tally.media.ring import Lifecycler, RingCodec
from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable
from tally.rt.sim import World
from tally.series import http_status
from tally.versions import v5
from test_v4_scenarios import over_seeds, stats

FINDINGS: dict[str, dict] = {}
SEEDS = range(1, 31)
BEAT, TIMEOUT, RECHECK = 15.0, 60.0, 10.0  # ring heartbeat and timeout; a tenant bucket's reread of its limit
MAX_BACKOFF = 5.0                          # Prometheus remote_write max_backoff


def deployment(seed, limits, active=100, counts=None, stripes=None, writer=None, churn=0.0, edit=None):
    """v5 with one tenant, whose limits are given, and fewer replicas; the writer is left out if `writer` is None.
    `edit` returns the configuration to deploy, from this one."""
    cfg, seen = v5.load(), {}
    keep = {'ingester': 6, 'distributor': 3, 'querier': 2, 'store-gateway': 3, 'ruler': 2, **(counts or {})}
    for name in list(cfg['nodes']):
        role = cfg['nodes'][name]['role']
        seen[role] = seen.get(role, 0) + 1
        if seen[role] > keep.get(role, 99) or role in ('writer', 'reader'):
            del cfg['nodes'][name]
    cfg['tenants'] = {'t1': {'active_series': active, 'churn_per_h': churn}}
    cfg['overrides'], cfg['rules'] = {'t1': dict(limits)}, {}
    if writer is not None:
        cfg['nodes']['writer1'] = {'role': 'writer', 'tenant': 't1', 'params': dict(writer, stripes=stripes)}
    if edit is not None:
        cfg = edit(cfg)
    w = World(seed=seed)
    d = v5.deploy_sim(w, cfg)
    while not all(p.ready for p in d.processes.values()):
        w.run(until=w.now() + 1)
        assert w.now() < 200
    return w, d


def done(w, d):
    """The run ends clean: no task failed."""
    w.end()
    assert w.errors == [], w.errors[:2]


# -- 1. ring updates at scale

def ring_updates(args):
    """Heartbeats of `n` lifecyclers of one token each, for a minute, on Consul or on gossip. Every member watches the
    ring. Returns the attempts, the delays and the bytes."""
    store, n, seed = args
    w = World(seed=seed)
    w.writeback(phase=None)
    names = ['m%03d' % i for i in range(n)]
    if store == 'consul':
        ConsensusServer(w.node('consul'))
    start, measure = 40.0, 60.0
    beats, stored, seen = {}, [], []  # (member, stamp) -> intended at; delays to storage; delays to each reader

    async def member(rt):
        await rt.sleep(11.0 + BEAT * rt.rng('start').random())
        if store == 'consul':
            kv = ConsensusClient(rt, 'consul')
        else:
            kv = GossipNode(rt, names, {'ring': RingCodec(rt.wall)}, defer_join=True)
            await kv.fast_join()
        life = Lifecycler(rt, kv, 'ring', rt.name, num_tokens=1)
        beat, known = life._heartbeat, {}

        async def heartbeat():
            due, before = rt.monotonic(), life.stats['heartbeats']
            await beat()
            if start <= due < start + measure:
                stamp = [i for i in (await kv.get('ring') or {'ingesters': {}})['ingesters'].items() if i[0] == rt.name]
                ok = life.stats['heartbeats'] > before
                stored.append(rt.monotonic() - due if ok else None)
                if ok and stamp:
                    beats[rt.name, stamp[0][1]['timestamp']] = due
        life._heartbeat = heartbeat

        def watch(value):
            for name, i in (value or {'ingesters': {}})['ingesters'].items():
                if i['timestamp'] > known.get(name, 0):
                    known[name] = i['timestamp']
                    seen.append((name, i['timestamp'], rt.name, rt.monotonic()))
            return True
        await kv.watch_key('ring', watch)
    for name in names:
        rt = w.node(name)
        rt.spawn(member(rt), 'member')
    w.run(until=start)
    calls = len(w.recorder.calls)
    w.run(until=start + measure + 20.0)
    last = {}
    for name, stamp, reader, at in seen:
        if (name, stamp) in beats and reader != name:
            last.setdefault((name, stamp), []).append(at - beats[name, stamp])
    everyone = [max(v) for v in last.values() if len(v) == n - 1]
    made = [c for c in w.recorder.calls[calls:] if start <= c[0] < start + measure]
    ok = [x for x in stored if x is not None]
    out = {'store': store, 'members': n, 'seed': seed, 'due': len(stored), 'stored': len(ok),
           'cas_calls': sum(1 for c in made if c[3] == 'kv_cas'), 'messages': len(made),
           'store_s': stats(ok), 'all_readers_s': stats(everyone) if everyone else None,
           'beats': len(beats), 'missed_by_a_reader': len(beats) - len(everyone),  # its next heartbeat came first
           'over_2s': sum(1 for x in everyone if x > 2.0)}
    for name in sorted(w.nodes):
        w.crash(name)
    assert w.errors == [], w.errors[:2]
    return out


# -- 3 and 6. the divided rate limit

class Load:
    """Offers one tenant `rate` samples a second in equal pushes, each to a ready distributor drawn at random."""

    def __init__(self, w, d, rate, n=35, tenant='t1', series=40):
        self.w, self.out, self.sent = w, [], []  # (time, distributor, samples, status, seconds); start times
        rt = w.node('load-' + tenant)
        rng = rt.rng('load')

        async def push(k):
            t0, to = rt.monotonic(), d.service('distributor')
            to = to[rng.randrange(len(to))]
            self.sent.append(t0)
            try:
                await rt.rpc(to, 'push', {'tenant': tenant, 'series': [
                    {'labels': [['__name__', 'm'], ['i', str(k % series)]], 'n': n, 't': int(rt.wall() * 1000)}]}, 30.0)
                status = 200
            except RpcError as e:
                status = http_status(e)
            except (RpcTimeout, RpcUnavailable):
                status = 'down'
            self.out.append((t0, to, n, status, rt.monotonic() - t0))

        async def loop():
            await rt.sleep(rng.random() * n / rate)
            k, first = 0, rt.monotonic()
            while True:
                rt.spawn(push(k), 'push')
                k += 1
                await rt.sleep(first + k * n / rate - rt.monotonic())
        rt.spawn(loop(), 'load')

    def admitted(self, since, until, at=None):
        """Samples a second with status 200."""
        return sum(n for t, to, n, s, _ in self.out if since <= t < until and s == 200 and at in (None, to)) / (until - since)


LIMIT = 350.0  # the medium class, scaled


def divided_limit(args):
    """Twice the tenant's rate offered to three distributors; a fourth joins, then one's machine is lost.
    Counts are Mimir's over 1,000, times `x`."""
    seed, x = args
    limit = x * LIMIT
    w, d = deployment(seed, {'ingestion_rate': limit, 'ingestion_burst_size': 10 * limit, 'max_global_series_per_user': 0,
                             'ingestion_tenant_shard_size': 3})
    load = Load(w, d, 2 * limit, n=35 * x)
    t0 = w.now()
    w.run(until=t0 + 90)
    d.cfg['nodes']['dist4'] = dict(d.cfg['nodes']['dist1'])
    d.start('dist4')
    while not d.processes['dist4'].ready:
        w.run(until=w.now() + 0.5)
    joined, registered = w.now(), d.processes['dist4'].started
    counted = d['dist4'].lifecycler.healthy_instances_count
    w.run(until=joined + 100)
    lost = w.now()
    w.crash('dist1', host=True)
    w.run(until=lost + 130)
    bins = [load.admitted(lost + 5 * k, lost + 5 * k + 5) / limit for k in range(26)]
    back = next((5 * k for k in range(26) if min(bins[k:k + 4]) > 0.95), None)
    out = {'seed': seed, 'x': x, 'before': load.admitted(joined - 40, joined) / limit, 'counted_when_ready': counted,
           'ready_after_s': joined - registered, 'joined_40s': load.admitted(joined, joined + 40) / limit,
           'new_one_first_10s': load.admitted(joined, joined + 10, 'dist4') / limit,
           'four': load.admitted(lost - 40, lost) / limit, 'lost_5_to_60s': load.admitted(lost + 5, lost + 60) / limit,
           'whole_again_s': back}
    done(w, d)
    return out


# -- a kept connection, and retries, against the divided limit

def kept_connection(args):
    """The tenant offers a share of its rate from one writer, which keeps its connection or opens one a request."""
    seed, share, idle = args
    active = round(share * LIMIT * 15)
    w, d = deployment(seed, {'ingestion_rate': LIMIT, 'ingestion_burst_size': 10 * LIMIT, 'max_global_series_per_user': 0,
                             'ingestion_tenant_shard_size': 3}, active=active,
                      writer={'max_samples_per_send': 350, 'idle_timeout': idle})
    w.run(until=w.now() + 300)
    t, a = w.now(), dict(d['writer1'].stats)
    w.run(until=t + 300)
    b = d['writer1'].stats
    lost, sent = b['dropped_samples'] - a['dropped_samples'], b['sent_samples'] - a['sent_samples']
    done(w, d)
    return {'seed': seed, 'share': share, 'kept': idle > 0, 'lost': lost / (lost + sent)}


def retries_spend_the_rate(args):
    """Two of the tenant's three ingesters lose their machines for two minutes. The writer offers half the tenant's rate
    in requests of `part` of its burst; `x` multiplies the limits, for a control in which they do not bind."""
    seed, part, x = args
    w, d = deployment(seed, {'ingestion_rate': x * LIMIT, 'ingestion_burst_size': 10 * x * LIMIT,
                             'max_global_series_per_user': 0, 'ingestion_tenant_shard_size': 3}, active=round(0.5 * LIMIT * 15),
                      writer={'max_samples_per_send': round(part * 10 * LIMIT), 'idle_timeout': 0.0})
    w.run(until=w.now() + 60)
    before = dict(d['writer1'].stats)
    down = d['dist1'].ring.ring.shuffle_shard('t1', 3).names()[:2]
    t = w.now()
    for name in down:
        w.crash(name, host=True)
    w.run(until=t + 120)
    during = d['writer1'].stats['dropped_samples'] - before['dropped_samples']
    for name in down:
        w.restart(name, d.processes[name].main)
    w.run(until=t + 420)
    s = d['writer1'].stats
    lost = s['dropped_samples'] - before['dropped_samples']
    out = {'seed': seed, 'part': part, 'x': x, 'lost_during': during, 'lost_after': lost - during,
           'offered': round(0.5 * LIMIT * 15) * 28, 'retries': s['retries'] - before['retries'],
           'limited': sum(d[n].discarded('t1').get('rate_limited', 0) for n in d.service('distributor'))}
    done(w, d)
    return out


# -- the divided series limit when the ring grows

def ring_growth(args):
    """Six ingesters become twelve while a tenant on the whole ring uses `use` of its series limit; then a fifth of its
    series are replaced, as a rollout of its pods does. Counts are Mimir's over 1,000, times `x`."""
    seed, use, grow, x = args
    limit, active = x * 1000, round(use * x * 1000)
    w, d = deployment(seed, {'ingestion_rate': x * 1000.0, 'ingestion_burst_size': x * 10000.0, 'max_global_series_per_user': limit,
                             'ingestion_tenant_shard_size': 15}, active=active, stripes=active,
                      writer={'max_samples_per_send': x * 1000, 'idle_timeout': 0.0})
    w.run(until=w.now() + 60)
    if grow:
        new = ['ing%d' % k for k in range(7, 13)]
        for name in new:
            d.cfg['nodes'][name] = dict(d.cfg['nodes']['ing1'])
            d.start(name)
        while not all(d.processes[n].ready for n in new):
            w.run(until=w.now() + 1)
    w.run(until=w.now() + 60)
    heads = [d['ing%d' % k].head('t1')['series'] for k in range(1, 7)]
    allowed = d['ing1'].series_limit('t1')
    refused = {n: d[n].discarded('t1').get('per_user_series_limit', 0) for n in d if n.startswith('ing')
               and d[n].head('t1')}
    d['writer1'].rollout(0.2)
    w.run(until=w.now() + 45)
    out = []  # a scrape waits up to 5 s to be sent, so the window ends 8 s ago and holds at least one scrape

    async def ask():
        now = int(d.processes['q1'].rt.wall() * 1000)
        out.append(await w.nodes['client'].rpc('q1', 'query', {'tenant': 't1', 'matchers': {}, 'start': now - 28000,
                                                                'end': now - 8000}, 30.0))
    w.node('client').spawn(ask(), 'ask')
    w.run(until=w.now() + 10)
    found = sum(n for _, n, ts in out[0]['series'] if ts)
    late = {n: d[n].discarded('t1').get('per_user_series_limit', 0) for n in d if n.startswith('ing')
            and d[n].head('t1')}
    done(w, d)
    return {'seed': seed, 'x': x, 'use': use, 'grown': grow, 'held': max(heads), 'allowed': allowed,
            'refused_before_rollout': sum(refused.values()), 'refused_after': sum(late.values()) - sum(refused.values()),
            'missing_of_active': active - found, 'replaced': round(0.2 * active), 'active': active}


# -- 2a. a query of death

def query_of_death(args):
    """One tenant's panel sends, every `every` seconds (0: never), a query that crashes the querier that runs it. Five other tenants query every
    5 s. `shard` is every tenant's `max_queriers_per_tenant` (0: all 24), `delay` the scheduler's querier forget delay."""
    seed, shard, delay, every = args

    def edit(cfg):
        cfg['tenants'], cfg['overrides'] = {}, {}
        cfg['limits'] = dict(cfg['limits'], max_queriers_per_tenant=shard)
        for k in range(5):
            cfg['tenants']['ok%d' % k] = {'active_series': 20, 'churn_per_h': 0.0}
            cfg['nodes']['writer%d' % k] = {'role': 'writer', 'tenant': 'ok%d' % k, 'params': {'idle_timeout': 0.0}}
            cfg['nodes']['reader%d' % k] = {'role': 'reader', 'tenant': 'ok%d' % k, 'params': {'interval': 5.0, 'range_s': 300.0}}
        cfg['tenants']['bad'] = {'active_series': 20, 'churn_per_h': 0.0}
        for name, node in cfg['nodes'].items():
            if node['role'] == 'query-scheduler':
                node['params'] = {'querier_forget_delay': delay}
        return cfg
    crashes, process = [], Querier._process

    async def crashing(self, caller, p):
        if p['job']['request'].get('matchers') == {'death': '1'}:
            name = self.rt.name
            crashes.append((w.now(), name))
            w.after(0.0, lambda: w.crash(name))
            await self.rt.sleep(1e6)
        return await process(self, caller, p)
    with mock.patch.object(Querier, '_process', crashing):
        w, d = deployment(seed, {}, counts={'querier': 24}, edit=edit)
        w.run(until=w.now() + 60)
        t0, rt = w.now(), w.node('bad-panel')

        async def panel():
            while every:
                now, to = int(rt.wall() * 1000), d.service('query-frontend')
                rt.spawn(ask(rt, to[0], now), 'death')
                await rt.sleep(every)

        async def ask(rt, to, now):
            try:
                await rt.rpc(to, 'query', {'tenant': 'bad', 'matchers': {'death': '1'}, 'start': now - 300000, 'end': now}, 60.0)
            except (RpcError, RpcTimeout, RpcUnavailable):
                pass
        rt.spawn(panel(), 'panel')
        before = [(d['reader%d' % k].stats['ok'], sum(d['reader%d' % k].stats['failed'].values()),
                   len(d['reader%d' % k].stats['latency'])) for k in range(5)]
        up = []
        for _ in range(600):
            w.run(until=w.now() + 1)
            up.append(sum(1 for n in d.processes if n.startswith('q') and n[1].isdigit() and w.nodes[n].alive))
        s = [d['reader%d' % k].stats for k in range(5)]
        lat = sorted(x for k in range(5) for x in s[k]['latency'][before[k][2]:])
        failed = sum(sum(x['failed'].values()) for x in s) - sum(b[1] for b in before)
        done(w, d)
    n = len(lat) + failed
    return {'seed': seed, 'shard': shard, 'delay': delay, 'every': every, 'crashes': len(crashes),
            'queriers_crashed': len({q for _, q in crashes}), 'first_minute': len({q for t, q in crashes if t < t0 + 60}),
            'least_up': min(up), 'others_failed': failed / n, 'others_over_1s': sum(1 for x in lat if x > 1.0) / n,
            'others_p99_s': lat[int(0.99 * len(lat))] if lat else None}


# -- 2b. a tenant's write load

CPU = 1000 / 20_000  # s per sample: a sample here stands for 1,000, at Mimir's 20,000 samples a second per core


def write_load(args):
    """Fifteen tenants write 4 samples/s each in requests of 2 to twelve ingesters of 2 cores; one more writes `rate`.
    Every tenant's ingester shard is `shard` (12: the whole ring)."""
    seed, shard, rate = args

    def edit(cfg):
        cfg['tenants'] = {t: {'active_series': 60, 'churn_per_h': 0.0} for t in ['noisy'] + ['ok%02d' % k for k in range(15)]}
        cfg['overrides'] = {}
        cfg['limits'] = dict(cfg['limits'], ingestion_rate=1000.0, ingestion_burst_size=10000.0, max_global_series_per_user=0,
                             ingestion_tenant_shard_size=shard)
        for node in cfg['nodes'].values():
            if node['role'] == 'ingester':
                node['params'] = dict(node.get('params', {}), cpu_per_sample=CPU)
        return cfg
    w, d = deployment(seed, {}, counts={'ingester': 12}, edit=edit)
    for k in range(1, 13):
        w.configure_cpu('ing%d' % k, 2.0)
    loads = {t: Load(w, d, rate if t == 'noisy' else 4.0, n=2, tenant=t, series=30) for t in sorted(d.cfg['tenants'])}
    t0 = w.now()
    w.run(until=t0 + 100)
    hit = 0
    worst = []
    ring = d['dist1'].ring.ring
    noisy = set(ring.shuffle_shard('noisy', shard).names())
    shared = {}
    for t, load in loads.items():
        mine = [x for x in load.out if t0 + 30 <= x[0] < t0 + 80]
        sent = [x for x in load.sent if t0 + 30 <= x < t0 + 80]
        slow = sorted([x[4] for x in mine if x[3] == 200] + [99.0] * (len(sent) - sum(1 for x in mine if x[3] == 200)))
        p99 = slow[int(0.99 * len(slow))]
        if t == 'noisy':
            own = p99
            continue
        hit += p99 > 1.0
        worst.append(p99)
        shared[t] = len(noisy & set(ring.shuffle_shard(t, shard).names()))
    done(w, d)
    return {'seed': seed, 'shard': shard, 'rate': rate, 'others_hit': hit, 'others': len(worst), 'p99_median_s': sorted(worst)[7],
            'p99_worst_s': max(worst), 'noisy_p99_s': own, 'sharing_two_or_more': sum(1 for x in shared.values() if x >= 2)}


# -- 4 and 5b. a tenant's ingester shard changes

H = 3600.0
CHANGES = {'up': (3, 6), 'down': (6, 3), 'down_in_steps': (6, 3)}  # of six: 6 is the whole ring, as with sharding off


def shard_change(args):
    """In a cluster older than the 13 h lookback a tenant's ingester shard changes through the overrides file. Every ten minutes a query
    asks one querier for everything written since the start, and the answer is compared with what was acknowledged.
    The rings are on Consul: the overrides file is the same, and a long run costs less."""
    seed, arm = args
    a, b = CHANGES[arm]
    w, d = deployment(seed, {'ingestion_rate': 100.0, 'ingestion_burst_size': 1000.0, 'max_global_series_per_user': 1000.0,
                             'ingestion_tenant_shard_size': a}, active=40, stripes=40, counts={'distributor': 2, 'ruler': 0},
                      writer={'record_acks': True, 'idle_timeout': 0.0}, edit=v5.on_consul)
    queriers = [n for n in d.processes if d.processes[n].role == 'querier']
    start, out, rt = w.now(), [], w.node('asker')

    def flag(on):
        for n in queriers:
            d.cfg['nodes'][n]['params'] = dict(d.cfg['nodes'][n]['params'], shuffle_sharding_ingesters_enabled=on)
        rolled = d.rollout(queriers, 'consul')
        while not rolled.is_set():
            w.run(until=w.now() + 5)

    async def ask():
        end = int(rt.wall() * 1000) - 30000
        q = d.service('querier')
        ans = await rt.rpc(q[0], 'query', {'tenant': 't1', 'matchers': {}, 'start': 0, 'end': end}, 120.0)
        got = {json.dumps(labels, separators=(',', ':')): set(ts) for labels, _, ts in ans['series']}
        acked = [(k, t) for k, (_, ts) in d['writer1'].acked.items() for t in ts if t <= end]
        out.append((w.now(), sum(1 for k, t in acked if t not in got.get(k, ())), len(acked)))

    def watch(until):
        while w.now() < until:
            w.run(until=min(until, w.now() + 600))
            rt.spawn(ask(), 'ask')
            w.run(until=w.now() + 5)
    w.run(until=start + 13.5 * H)
    watch(start + 14 * H)
    if arm == 'down_in_steps':
        flag(False)
    t0 = w.now()
    d.publish(overrides={'t1': dict(d.cfg['overrides']['t1'], ingestion_tenant_shard_size=b)})
    sees = {}
    while w.now() < t0 + 150:
        w.run(until=w.now() + 0.5)
        for n, p in d.processes.items():
            if n not in sees and p.overrides.get('t1', 'ingestion_tenant_shard_size') == b:
                sees[n] = w.now() - t0
    watch(t0 + 13.2 * H)
    if arm == 'down_in_steps':
        flag(True)
    watch(t0 + 15 * H)
    s, after = d['writer1'].stats, [(round((t - t0) / H, 2), m, n) for t, m, n in out if t >= t0]
    short = [x for x in after if x[1]]
    res = {'seed': seed, 'arm': arm, 'missing_before': max(m for t, m, _ in out if t < t0),
           'worst_missing': max(m / n for _, m, n in after), 'queries_short': len(short), 'queries': len(after),
           'short_from_h': short[0][0] if short else None, 'short_to_h': short[-1][0] if short else None,
           'distributors_see_s': sorted(v for n, v in sees.items() if n.startswith('dist')),
           'all_see_s': [min(sees.values()), max(sees.values())], 'unseen': len([n for n in d.processes if n not in sees and
                                                                                 d.processes[n].role != 'query-scheduler']),
           'dropped': s['dropped_samples']}
    done(w, d)
    return res


# -- 5a. the rings move from Consul to gossip

def migration(args):
    """The six documented steps on a running cluster, with one writing and one reading tenant."""
    seed, = args

    def edit(cfg):
        cfg['nodes']['reader1'] = {'role': 'reader', 'tenant': 't1', 'params': {'interval': 5.0, 'range_s': 300.0}}
        return v5.on_consul(cfg)
    w, d = deployment(seed, {'ingestion_rate': 100.0, 'ingestion_burst_size': 1000.0, 'max_global_series_per_user': 1000.0,
                             'ingestion_tenant_shard_size': 3}, writer={'max_samples_per_send': 100, 'idle_timeout': 0.0}, edit=edit)
    w.run(until=w.now() + 60)
    ringed = [n for n, p in d.processes.items() if p.role in v5.GOSSIP]
    out = []

    def state():
        primaries = {c.primary for n in ringed if w.nodes[n].alive for c in d.processes[n].clients[-1:]}
        views = {tuple(sorted(d[n].ring.ring.desc['ingesters'])) for n in ringed
                 if d.processes[n].role in ('distributor', 'querier') and d.processes[n].ready and n in d}
        return len(primaries) > 1, len(views) > 1

    def counts():
        seen = [m[2] for m in w.recorder.metrics if m[2].startswith('multikv_mirror_write')]
        return seen.count('multikv_mirror_writes_total'), seen.count('multikv_mirror_write_errors_total')
    for k in range(1, 7):
        t, a, m0 = w.now(), (dict(d['writer1'].stats), dict(d['reader1'].stats['failed'])), counts()
        finished, split, differ = v5.migrate_kv(d, k), 0.0, 0.0
        took = None
        while took is None or w.now() < t + took + 130:
            w.run(until=w.now() + 0.5)
            x = state()
            split, differ = split + 0.5 * x[0], differ + 0.5 * x[1]
            if took is None and finished.is_set():
                took = w.now() - t
        m1, s = counts(), d['writer1'].stats
        out.append({'step': k, 'rollout_s': took, 'primaries_differ_s': split, 'views_differ_s': differ,
                    'mirror_writes': m1[0] - m0[0], 'mirror_errors': m1[1] - m0[1],
                    'retries': s['retries'] - a[0]['retries'], 'dropped': s['dropped_samples'] - a[0]['dropped_samples'],
                    'reads_failed': sum(d['reader1'].stats['failed'].values()) - sum(a[1].values())})
    done(w, d)
    return {'seed': seed, 'steps': out}


# -- 6. what a new process allows before it has counted the ring

def before_the_count(args):
    """A distributor and an ingester start in a running cluster: how long each applies no share, and when traffic comes."""
    seed, = args
    w, d = deployment(seed, {'ingestion_rate': LIMIT, 'ingestion_burst_size': 10 * LIMIT, 'max_global_series_per_user': 3000,
                             'ingestion_tenant_shard_size': 0})
    for name, like in (('dist4', 'dist1'), ('ing7', 'ing1')):
        d.cfg['nodes'][name] = dict(d.cfg['nodes'][like])
        d.start(name)
    up, whole, ready = {}, {'dist4': 0.0, 'ing7': 0.0}, {}
    while len(ready) < 2 or w.now() < up['dist4'] + 20:
        w.run(until=w.now() + 0.01)
        for name in whole:
            if name in d:
                up.setdefault(name, w.now())
                off = d[name].limit('t1') == LIMIT if name == 'dist4' else d[name].series_limit('t1') == float('inf')
                if off:
                    whole[name] = w.now() - up[name]
                if d.processes[name].ready and name not in ready:
                    ready[name] = w.now() - up[name]
    done(w, d)
    return {'seed': seed, 'distributor_whole_rate_s': whole['dist4'], 'distributor_ready_s': ready['dist4'],
            'distributor_serves_uncounted_s': whole['dist4'] - ready['dist4'],
            'ingester_no_limit_s': whole['ing7'], 'ingester_ready_s': ready['ing7']}


class ScenarioTest(unittest.TestCase):
    maxDiff = None

    def test_every_heartbeat_is_a_write_the_one_store_orders(self):
        """Source: every ring lives under one key of the store. Model adds: the attempts and the time until every member
        has seen a heartbeat, on Consul and on gossip."""
        arms = [(store, n, s) for n, seeds in ((12, 10), (48, 10), (192, 2)) for store in ('consul', 'memberlist')
                for s in SEEDS[:seeds]]
        runs = over_seeds(ring_updates, arms[::-1])  # the longest first
        FINDINGS['ring_updates'] = {'by_run': runs}
        for r in runs:
            self.assertGreaterEqual(r['due'], 0.9 * 4 * r['members'])
            if r['store'] == 'consul':
                self.assertGreaterEqual(r['cas_calls'], r['stored'])
            else:
                self.assertEqual((r['cas_calls'], r['store_s']['max']), (0, 0.0))

    def test_the_rate_is_divided_by_a_count_that_lags_the_distributors(self):
        """Source: `-distributor.ingestion-rate-limit` is divided by the healthy distributors, counted at each one's
        own heartbeat. Model adds: what a tenant that offers twice its rate is admitted while the count is wrong."""
        runs = over_seeds(divided_limit, [(s, 1) for s in SEEDS] + [(s, 10) for s in SEEDS[:5]])
        FINDINGS['divided_rate_limit'] = {'by_seed': runs, 'summary': {
            'x%d' % x: {k: stats([r[k] for r in runs if r['x'] == x]) for k in runs[0] if k not in ('seed', 'x')}
            for x in (1, 10)}}
        for r in runs:
            self.assertAlmostEqual(r['before'], 1.0, delta=0.1)
            self.assertAlmostEqual(r['four'], 1.0, delta=0.1)
            self.assertLess(r['lost_5_to_60s'], 0.80)  # three of four shares, until its heartbeat is a minute old
            self.assertLessEqual(r['whole_again_s'], TIMEOUT + BEAT + RECHECK + 5)

    def test_a_writer_that_keeps_its_connection_has_one_distributors_share(self):
        """Source: Mimir's distributor page requires writes to be spread evenly over the distributors. Model adds: what a
        tenant well inside its limit loses when they are not."""
        shares = (0.25, 0.5, 0.75)
        runs = over_seeds(kept_connection, [(s, share, idle) for share in shares for idle in (120.0, 0.0) for s in SEEDS[:10]])
        FINDINGS['kept_connection'] = {'%s_%s' % ('kept' if k else 'balanced', share): stats(
            [r['lost'] for r in runs if r['kept'] == k and r['share'] == share]) for k in (True, False) for share in shares}
        for r in runs:
            if r['kept'] and r['share'] > 1 / 3:
                self.assertAlmostEqual(r['lost'], 1 - 1 / 3 / r['share'], delta=0.1)
            else:
                self.assertLess(r['lost'], 0.02, r)

    def test_retries_spend_the_rate_and_turn_an_outage_into_refusals(self):
        """Source: the limiter is charged before the push is replicated; Prometheus retries a 5xx and drops a 429. Model
        adds: when retries of refused work exhaust the limit, and what the backlog meets when the outage ends."""
        arms = ((0.1, 1), (0.25, 1), (0.75, 1), (0.1, 100), (0.0075, 100))
        runs = over_seeds(retries_spend_the_rate, [(s, *arm) for arm in arms for s in SEEDS[:10]])
        FINDINGS['retries_spend_the_rate'] = {'by_run': runs, 'summary': {
            '%s_x%s' % arm: {k: stats([r[k] for r in runs if (r['part'], r['x']) == arm])
                             for k in ('lost_during', 'lost_after', 'retries')} for arm in arms}}
        for r in runs:
            if r['part'] == 0.75:  # 0.75 of the burst every 5 s is more than the rate
                self.assertGreater(r['lost_during'], 0, r)
            if r['part'] == 0.1:
                self.assertEqual(r['lost_during'], 0, r)
                self.assertEqual(r['lost_after'] > 0, r['x'] == 1, r)  # the backlog arrives at once, above the burst
            if r['x'] == 100:
                self.assertEqual((r['lost_during'], r['lost_after']), (0, 0), r)

    def test_a_growing_ring_shrinks_the_limit_below_what_its_first_members_hold(self):
        """Source: an ingester's share of `-ingester.max-global-series-per-user` is the limit times 3 over the ring.
        Model adds: the share moves with the ring at once, the series only when their head is compacted."""
        uses = (0.3, 0.45, 0.7)
        runs = over_seeds(ring_growth, [(s, 0.7, True, 10) for s in SEEDS[:3]] +
                          [(s, u, g, 1) for u in uses for g in (True, False) for s in SEEDS[:10]])
        FINDINGS['ring_growth'] = {'by_run': runs}
        for r in runs:
            if r['grown'] and r['use'] == 0.7:
                self.assertGreater(r['held'], r['allowed'])
                self.assertGreater(r['missing_of_active'], 0, r)
            if not r['grown']:
                self.assertEqual((r['missing_of_active'], r['refused_after']), (0, 0), r)

    def test_a_query_of_death_spreads_past_the_shard_unless_dead_queriers_are_remembered(self):
        """Source: Mimir's shuffle-sharding page: a query of death reaches only its tenant's queriers, with a querier
        forget delay so that a crashed one is not replaced in the shard. Model adds: the kubelet's backoff against the
        rate of the queries, and what the other tenants see."""
        arms = [(shard, delay, every) for every in (30, 10) for shard, delay in ((0, 0.0), (10, 0.0), (10, 60.0))] + [(10, 0.0, 0)]
        runs = over_seeds(query_of_death, [(s, *arm) for arm in arms for s in SEEDS[:10]])
        FINDINGS['query_of_death'] = {'by_run': runs, 'summary': {'shard%d_delay%d_every%d' % arm: {
            k: stats([r[k] for r in runs if (r['shard'], r['delay'], r['every']) == arm])
            for k in ('crashes', 'queriers_crashed', 'first_minute', 'least_up', 'others_failed', 'others_over_1s')} for arm in arms}}
        for r in runs:
            if r['every'] == 0:
                self.assertEqual((r['crashes'], r['others_failed']), (0, 0.0))
            if r['delay']:
                self.assertLessEqual(r['first_minute'], r['shard'])

    def test_a_shard_bounds_who_a_heavy_writer_slows(self):
        """Source: shuffle sharding keeps a tenant's load on its own instances. Model adds: the load that overloads them, and
        which of the other tenants wait. One sample stands for 1,000 in the CPU cost too."""
        arms = [(shard, rate) for rate in (10.0, 80.0, 160.0) for shard in (3, 6, 12)]
        runs = over_seeds(write_load, [(s, *arm) for arm in arms[::-1] for s in SEEDS[:5]])
        FINDINGS['write_load'] = {'by_run': runs, 'summary': {'shard%d_rate%d' % arm: {
            k: stats([r[k] for r in runs if (r['shard'], r['rate']) == arm])
            for k in ('others_hit', 'p99_median_s', 'noisy_p99_s', 'sharing_two_or_more')} for arm in arms}}

        def hit(shard, rate):
            return sum(r['others_hit'] for r in runs if (r['shard'], r['rate']) == (shard, rate))
        self.assertEqual([hit(shard, 10.0) for shard in (3, 6, 12)], [0, 0, 0])
        self.assertLess(hit(3, 160.0), hit(12, 160.0))

    def test_a_smaller_shard_hides_acknowledged_samples_until_the_store_answers_for_them(self):
        """Source: Mimir's page gives four steps for a smaller shard, with a 13 h wait, because queriers cannot know the
        previous size. Model adds: how much is missing, and for how long, when the size alone is changed."""
        runs = over_seeds(shard_change, [(s, arm) for arm in CHANGES for s in SEEDS[:3]])
        FINDINGS['shard_change'] = {'by_run': runs}
        for r in runs:
            self.assertEqual((r['missing_before'], r['unseen'], r['dropped']), (0, 0, 0), r)
            self.assertEqual(r['queries_short'] > 0, r['arm'] == 'down', r)

    def test_the_documented_migration_step_by_step(self):
        """Source: Mimir's page "Migrate from Consul to memberlist KV store for hash rings without downtime". Model adds: how
        long the processes disagree about the primary store at each step, and what the tenants see."""
        runs = over_seeds(migration, [(s,) for s in SEEDS[:10]])
        FINDINGS['migration'] = {'by_seed': runs, 'summary': {'step%d' % (k + 1): {
            x: stats([r['steps'][k][x] for r in runs]) for x in runs[0]['steps'][k] if x != 'step'} for k in range(6)}}
        for r in runs:
            self.assertEqual([x['dropped'] for x in r['steps']], [0] * 6)
            self.assertEqual([x['mirror_writes'] > 0 for x in r['steps']], [False, True, True, True, False, False])
            self.assertGreater(r['steps'][2]['primaries_differ_s'], 0)

    def test_a_distributor_grants_the_whole_rate_until_it_has_counted_the_ring(self):
        """Source: with a count of 0 the limit is not divided; the count is first taken at the first heartbeat. Model adds:
        whether the readiness probe's delay covers that time."""
        runs = over_seeds(before_the_count, [(s,) for s in SEEDS])
        FINDINGS['before_the_count'] = {k: stats([r[k] for r in runs]) for k in runs[0] if k != 'seed'}
        for r in runs:
            self.assertAlmostEqual(r['distributor_whole_rate_s'], BEAT, delta=1.0)
            self.assertGreater(r['distributor_serves_uncounted_s'], 0)  # the probe's 15 s began earlier than the heartbeat's

    @classmethod
    def tearDownClass(cls):
        if FINDINGS:
            print('\nFINDINGS ' + json.dumps(FINDINGS, sort_keys=True))


if __name__ == '__main__':
    unittest.main()
