"""Cairn v4's acceptance scenarios: each states what its source says and what the model adds.

The numbers these runs produce are findings for the design note, not gates: the assertions pin the
mechanism, and `FINDINGS` collects the measured values (stop rule: a scenario that runs is done).
The scenarios run the v3 and v4 deployments themselves, with the small workload of v3's scenarios
(40 series a tenant), except the deletion-delay arm, which runs v2's read-path harness with v4's caches.

Bucket requests are counted at the bucket by caller and kind: `get`, `head`, `list`, and range reads of
an index or a chunks object (each admitted as a GET, as S3 meters them).

Run: python3 -m unittest discover -s tests -p test_v4_scenarios.py
"""
import base64
import hashlib
import json
import os
import random
import unittest
from concurrent.futures import ProcessPoolExecutor

import model_path  # noqa: F401
from cairn.components.ruler import rule_group_key
from cairn.media.bucket import BucketClient
from cairn.media.cache import CacheServer
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import World
from cairn.versions import v3, v4
from test_v2_scenarios import Path, replicas
from test_v3_scenarios import pct

FINDINGS: dict[str, dict] = {}
H = 3600 * 1000
PANELS = [{'instance': 'i%d' % k} for k in range(8)]
INDEX = 'tenant-0001/bucket-index.json.gz'
KINDS = ('get', 'head', 'list', 'range:index', 'range:chunks')  # the reads
SEEDS = range(1, 31)  # 30 seeds for every published figure
POLL, JITTER, EVAL, TICK = 600.0, 1.1, 60.0, 10.0  # ruler poll and its jitter, evaluation interval, sync queue tick
NEW_RECORD = 'tenant:tally_series:count2'


def event_at(seed, base, what):
    """When an outside event happens (a person edits a rule, a network cut starts): `base` plus a draw,
    uniform over one poll interval, so its phase against the rulers' tickers and slots varies by seed."""
    return base + random.Random('%s-%d' % (what, seed)).uniform(0.0, POLL)


class Watch:
    """Requests as the buckets see them: (time, caller, kind, key)."""

    def __init__(self, w, cfg, buckets=('s3',)):
        self.w, self.cfg, self.calls = w, cfg, []
        for bucket in buckets:
            rt = w.nodes[bucket]
            for op in ('get', 'head', 'list', 'put', 'delete', 'get_range'):
                handler = rt.handler(op)

                async def watched(caller, p, op=op, handler=handler):
                    key = p.get('key', p.get('prefix', ''))
                    kind = op
                    if op == 'get_range':
                        kind = 'range:chunks' if '/chunks/' in key else 'range:index'
                    self.calls.append((self.w.now(), caller, kind, key))
                    return await handler(caller, p)
                rt.serve(op, watched)

    def role(self, caller):
        node = self.cfg['nodes'].get(caller)
        return node['role'] if node else caller

    def count(self, since, until=None, kinds=None, by='kind'):
        out = {}
        for t, caller, kind, _ in self.calls:
            if t < since or (until is not None and t >= until) or (kinds and kind not in kinds):
                continue
            k = kind if by == 'kind' else self.role(caller)
            out[k] = out.get(k, 0) + 1
        return dict(sorted(out.items()))


def deployment(module, seed=1, panels=(), edit=None):
    """v3 scenarios' deployment (40 series a tenant, writers recording acks, the configured readers
    replaced by dashboard panels), with `edit` applied to the configuration before it deploys."""
    cfg = module.load()
    for t in cfg['tenants'].values():
        t['active_series'], t['churn_per_h'] = 40, 0.0
    for node in cfg['nodes'].values():
        if node['role'] == 'writer':
            node['params'] = dict(node.get('params', {}), record_acks=True)
    for name in [n for n, node in cfg['nodes'].items() if node['role'] == 'reader']:
        del cfg['nodes'][name]
    for k, matchers in enumerate(panels):
        cfg['nodes']['panel%d' % (k + 1)] = {'role': 'reader', 'tenant': 'tenant-0001',
                                             'params': {'interval': 30.0, 'range_s': 24 * 3600.0, 'matchers': matchers}}
    if edit is not None:
        edit(cfg)
    w = World(seed=seed)
    return w, cfg, module.deploy_sim(w, cfg)


class Misses:
    """The queries the results cache misses, sent where a miss goes: a querier. Every `every` seconds, one
    of eight panel selectors (so they repeat, as a dashboard's do) over the 11 hours before the
    ingesters' 13-hour window, so only the store path answers. Queriers alternate."""

    def __init__(self, w, cfg, start, every=30.0, until=None):
        self.w, self.out = w, []  # (start time, seconds, outcome)
        rt = w.node('misses')
        qs = sorted(n for n, node in cfg['nodes'].items() if node['role'] == 'querier')

        async def one(k):
            t0 = rt.monotonic()
            now = int(rt.wall() * 1000)
            req = {'tenant': 'tenant-0001', 'matchers': PANELS[k % len(PANELS)], 'start': now - 24 * H,
                   'end': now - 13 * H - 1}
            try:
                await rt.rpc(qs[k % len(qs)], 'query', req, 300.0)
                self.out.append((t0, rt.monotonic() - t0, 'ok'))
            except (RpcError, RpcTimeout, RpcUnavailable) as e:
                self.out.append((t0, rt.monotonic() - t0, type(e).__name__))

        async def loop():
            await rt.sleep(start - rt.monotonic())
            k = 0
            while until is None or rt.monotonic() < until:
                rt.spawn(one(k), 'misses.query')
                k += 1
                await rt.sleep(every)
        rt.spawn(loop(), 'misses')

    def since(self, t):
        return [x for x in self.out if x[0] >= t]


def live_items(server):
    """Items a get would return now. A pure check: unlinking expired items, as a get does, would change
    the server's memory accounting and so the run being measured."""
    now = server._clock()
    return sum(1 for item in server.items.values() if not server._expired(item, now))


def adhoc(cfg):
    cfg['nodes']['adhoc'] = {'role': 'reader', 'tenant': 'tenant-0001',
                             'params': {'interval': 300.0, 'range_s': 7 * 24 * 3600.0}}


def no_rule_cache(cfg):
    for node in cfg['nodes'].values():
        if node['role'] == 'ruler':
            node['params'] = {k: v for k, v in node['params'].items() if k != 'rule_storage_cache'}


def ask(w, frm, target, req, out, tag=None):
    async def go():
        try:
            out.append((tag, await w.nodes[frm].rpc(target, 'query', req, 300.0)))
        except (RpcError, RpcTimeout, RpcUnavailable) as e:
            out.append((tag, type(e).__name__))
    w.nodes[frm].spawn(go(), 'ask')


def over_seeds(fn, args):
    """`fn` over each argument tuple, in worker processes: each run is a whole seeded world, so the
    results do not depend on how the runs are spread."""
    with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        return list(pool.map(fn, args))


def stats(xs):
    xs = sorted(xs)
    return {'min': xs[0], 'median': xs[len(xs) // 2], 'max': xs[-1]}


def rule_change(args):
    """Seconds from a changed rule group (written to the bucket, or set through ruler1's API) to its new
    rule's first evaluation on either ruler."""
    seed, path, cache = args
    w, cfg, nodes = deployment(v4, seed=seed, edit=None if cache else no_rule_cache)
    w.run(until=event_at(seed, 3600.0, 'rule-change'))
    changed = w.now()
    group = dict(cfg['rules']['tenant-0001'][0])
    group['rules'] = group['rules'] + [{'record': NEW_RECORD, 'matchers': {'__name__': 'tally_series'}}]

    async def put():
        if path == 'bucket':
            await BucketClient(w.nodes['writer2'], cfg['rules_bucket'], 30.0).put(
                rule_group_key('tenant-0001', 'tally', 'tally'), json.dumps(group, sort_keys=True).encode())
        else:
            await w.nodes['writer2'].rpc('ruler1', 'set_rule_group', {'tenant': 'tenant-0001', 'group': group}, 30.0)
    w.nodes['writer2'].spawn(put(), 'put')
    w.run(until=changed + 2 * JITTER * POLL + 300)
    firsts = [t for n in ('ruler1', 'ruler2') for t, rec in nodes[n].rule_evaluations if rec == NEW_RECORD]
    w.end()
    return round(min(firsts) - changed, 1)


def first_group(seed):
    """A new tenant's first rule group, set through ruler1's API after 3600 s: its first evaluation, the
    pauses in its evaluations, and the API and periodic syncs of the ruler that runs it."""
    w, cfg, nodes = deployment(v4, seed=seed)
    w.run(until=event_at(seed, 3600.0, 'first-group'))
    changed = w.now()
    group = {'name': 'first', 'namespace': 'tally', 'interval': 0,
             'rules': [{'record': 'new:first', 'matchers': {'__name__': 'tally_series'}}]}

    async def put():
        await w.nodes['writer2'].rpc('ruler1', 'set_rule_group', {'tenant': 'tenant-new', 'group': group}, 30.0)
    w.nodes['writer2'].spawn(put(), 'put')
    w.run(until=changed + 2 * JITTER * POLL + 300)
    runs = sorted((t, n) for n in ('ruler1', 'ruler2') for t, rec in nodes[n].rule_evaluations if rec == 'new:first')
    owner = runs[0][1]
    pauses = [(round(a - changed, 1), round(b - a, 1)) for (a, _), (b, _) in zip(runs, runs[1:]) if b - a > EVAL + 1]
    syncs = {reason: [(round(t - changed, 1), any(k[0] == 'tenant-new' for k in g))
                      for t, why, g in nodes[owner].syncs if why == reason and t > changed]
             for reason in ('api-change', 'periodic')}
    first = round(runs[0][0] - changed, 1)
    dropped = [t for t, has in syncs['periodic'] if not has]
    # the time the stale listing keeps the group from running: a pause after it ran, or, when the drop
    # came before its first slot, the wait for that slot
    stopped = [length for _, length in pauses] or ([first] if dropped and dropped[0] < first else [])
    w.end()
    return {'seed': seed, 'first_s': first, 'pauses': pauses, 'stopped_s': stopped,
            'owner_api': syncs['api-change'], 'owner_periodic': syncs['periodic']}


def late_samples(args):
    """A writer cut off from every distributor for `minutes` after 2 h: the evaluation slots in the window
    whose recorded count falls short of what the rule counts once every late sample has landed."""
    seed, minutes = args
    w, cfg, nodes = deployment(v4, seed=seed)
    w.run(until=event_at(seed, 2 * 3600.0, 'cut'))
    cut = w.now()
    dists = sorted(n for n, node in cfg['nodes'].items() if node['role'] == 'distributor')
    for d in dists:
        w.net.block('writer1', d)
    w.run(until=cut + minutes * 60)
    for d in dists:
        w.net.unblock('writer1', d)
    w.run(until=cut + 40 * 60)
    recorded = {t: c for r in ('ruler1', 'ruler2') for tn, _, t, c in nodes[r].recorded if tn == 'tenant-0001'}
    slots = sorted({ts for r in ('ruler1', 'ruler2') for tn, _, _, ts in nodes[r].evaluations
                    if tn == 'tenant-0001' and cut - 600 <= ts <= cut + 30 * 60})
    answers = []  # what each slot's rule would count now, with every late sample delivered
    for slot in slots:
        t_ms = int(round((slot - 60.0) * 1000))
        ask(w, 'writer2', 'q1', {'tenant': 'tenant-0001', 'matchers': {'__name__': 'tally_series'},
                                 'start': t_ms - 300000 + 1, 'end': t_ms}, answers, tag=t_ms)
    w.run(until=w.now() + 120)
    now = {tag: sum(n for _, n, _ in a['series']) for tag, a in answers if isinstance(a, dict)}
    short = sorted(t for t in now if now[t] and recorded.get(t, 0) < now[t])
    w.end()
    return {'seed': seed, 'slots': len(slots), 'slots_short': len(short), 'counted_now': sorted(set(now.values())),
            'short_s_after_cut': [round(t / 1000 + 60.0 - cut, 1) for t in short]}


class ScenarioTest(unittest.TestCase):
    def test_bucket_requests_and_store_latency_v3_against_v4(self):
        """Source: Mimir's production tips name the caches as what keeps object-storage requests and query
        latency in check, and the bucket-store reads postings, series and chunks by range. Model
        adds, for seeds 1 to 3: an hour's bucket reads by kind and by party, the store-gateways' range
        reads per store-path query (block loads included), and the query's latency; for v4, a selector no
        panel asks for, cold and then warm. The dashboards (8 panels over 24 hours, every 30 s) and an
        ad-hoc 7-day query every 5 minutes run throughout; the results cache answers nearly all of them,
        so the store-path queries are the misses, sent to the queriers directly."""
        out = {}
        for name, module in (('v3', v3), ('v4', v4)):
            rows = []
            for seed in (1, 2, 3):
                w, cfg, _ = deployment(module, seed=seed, panels=PANELS, edit=adhoc)
                watch = Watch(w, cfg)
                misses = Misses(w, cfg, start=19 * 3600, until=21 * 3600)  # an hour to warm, an hour measured
                w.run(until=20 * 3600)
                start = w.now()
                end = 21 * 3600 + 300
                w.run(until=end)  # the client sends nothing after 21 h; its last queries finish
                sent = misses.since(start)
                ok = [d for _, d, o in sent if o == 'ok']
                by_party = watch.count(start, end, KINDS, by='role')
                sg_ranges = sum(1 for t, caller, kind, _ in watch.calls if start <= t < end and kind.startswith('range:')
                                and watch.role(caller) == 'store-gateway')
                rows.append({'seed': seed, 'store_queries': len(sent), 'failed': len(sent) - len(ok),
                             'bucket_reads_by_kind': watch.count(start, end, KINDS),
                             'bucket_reads_by_party': by_party,
                             'store_gateway_ranges_per_query': round(sg_ranges / max(1, len(ok)), 2),
                             'latency_p50_s': pct(ok, 0.5), 'latency_p99_s': pct(ok, 0.99)})
                self.assertGreater(len(sent), 100)
                self.assertEqual(len(sent), len(ok))
                if name == 'v4' and seed == 1:
                    # the mechanism: a selector no panel asks for (one of the 40 series), twice. The first
                    # query reads index ranges; the second reads none of those objects again.
                    rt = w.nodes['writer2']
                    now = int(rt.wall() * 1000)
                    req = {'tenant': 'tenant-0001', 'matchers': {'instance': 'i21'}, 'start': now - 24 * H,
                           'end': now - 13 * H - 1}
                    answers = []  # (seconds, answer)

                    async def once():
                        t0 = rt.monotonic()
                        r = await rt.rpc('q1', 'query', req, 300.0)
                        answers.append((rt.monotonic() - t0, r))

                    def ranges(t):
                        return {c[3] for c in watch.calls if t <= c[0] < t + 60 and c[2].startswith('range:')
                                and watch.role(c[1]) == 'store-gateway'}
                    first = w.now()
                    rt.spawn(once(), 'cold')
                    w.run(until=first + 60)
                    second = w.now()
                    rt.spawn(once(), 'warm')
                    w.run(until=second + 60)
                    self.assertEqual(len(answers), 2)
                    self.assertEqual(answers[0][1], answers[1][1])
                    self.assertTrue(answers[0][1]['series'])
                    cold = ranges(first)
                    self.assertTrue(cold)
                    self.assertEqual(ranges(second) & cold, set())
                    rows[-1]['cold_then_warm'] = {'objects_read_by_range': [len(cold), len(ranges(second) & cold)],
                                                  'latency_s': [round(answers[0][0], 3), round(answers[1][0], 3)]}
                w.end()
                self.assertEqual(w.errors, [])
            out[name] = rows
        FINDINGS['bucket_requests_v3_v4'] = out

    def test_a_writer_without_a_cache_leaves_readers_on_cached_indexes(self):
        """Source: the caching bucket invalidates only what is written through it; Mimir's compactor writes
        the bucket index with no cache, and the bucket index is cached for 5 minutes. Model adds,
        v3 against v4: how far behind the bucket each index read is, and how long each reader acts on a
        superseded index, from each write until that reader first holds it or a newer one. Readers keep
        the index they read until their next refresh, so a stale read lasts that long. And the v2 short
        deletion delay with and without the caches."""
        out = {}
        for name, module in (('v3', v3), ('v4', v4)):
            w, cfg, nodes = deployment(module, seed=1, panels=PANELS)
            Misses(w, cfg, start=2 * 3600)  # store-path queries: the queriers load and re-read the index
            written = []   # (time, digest) of every bucket-index write
            read = []      # (start, node, role, digest) of every bucket-index read by a querier or store-gateway
            rt = w.nodes['s3']
            put = rt.handler('put')

            async def watched_put(caller, p, put=put):
                r = await put(caller, p)
                if p['key'] == INDEX:
                    written.append((w.now(), hashlib.sha256(base64.b64decode(p['data'])).hexdigest()))
                return r
            rt.serve('put', watched_put)
            for n, node in cfg['nodes'].items():
                if node['role'] in ('querier', 'store-gateway'):
                    obj = nodes[n]
                    inner = obj.bucket.get

                    async def get(key, *a, inner=inner, n=n, role=node['role'], **kw):
                        t0 = w.now()
                        data, attrs = await inner(key, *a, **kw)
                        if key == INDEX:
                            read.append((t0, n, role, hashlib.sha256(data).hexdigest()))
                        return data, attrs
                    obj.bucket.get = get
            w.run(until=15 * 3600)
            version = {d: i for i, (_, d) in enumerate(written)}  # each digest's last write
            self.assertTrue(all(d in version for _, _, _, d in read))  # every read returns a watched write
            stale, lag = {}, {}
            for t0, _, role, digest in read:
                # behind by how long before the read began a newer version had been written; a version
                # written while the read was in flight does not count against it
                newer = [wt for wt, _ in written[version[digest] + 1:] if wt <= t0]
                stale.setdefault(role, []).append(t0 - newer[0] if newer else 0.0)
            for n in sorted({r[1] for r in read}):
                mine = [(t0, version[d]) for t0, m, _, d in read if m == n]
                for j, (wt, _) in enumerate(written):
                    caught = [t0 for t0, v in mine if t0 >= wt and v >= j]
                    if wt >= mine[0][0] and caught:  # writes after the reader's first read it caught up with
                        lag.setdefault(cfg['nodes'][n]['role'], []).append(caught[0] - wt)
            out[name] = {role: {'reads': len(ages), 'stale_reads': sum(1 for a in ages if a > 0),
                                'max_behind_at_read_s': round(max(ages), 1),
                                'writes_followed': len(lag[role]), 'p50_acts_on_superseded_s': pct(lag[role], 0.5),
                                'max_acts_on_superseded_s': round(max(lag[role]), 1)}
                         for role, ages in sorted(stale.items())}
            out[name]['index_writes'] = len(written)
        for role in ('querier', 'store-gateway'):
            self.assertEqual(out['v3'][role]['stale_reads'], 0)
            self.assertGreater(out['v4'][role]['stale_reads'], 0)
            self.assertLessEqual(out['v4'][role]['max_behind_at_read_s'], 300.0 + 2.0)  # the 5-minute TTL bounds it
        # the v2 short deletion delay (30 min), on v2's read path, with and without v4's caches
        short = {}
        for arm in ('no cache', 'caches'):
            failed = []
            for seed in range(1, 7):
                sg = None
                if arm == 'caches':
                    sg = {'index_cache': ['mc-index'], 'metadata_cache': ['mc-meta'], 'chunks_cache': ['mc-chunks']}
                e = Path(seed=seed, compactor={'deletion_delay': 1800.0}, sg=sg,
                         querier={'metadata_cache': ['mc-meta']} if sg else None)
                if sg:
                    for n in ('mc-index', 'mc-meta', 'mc-chunks'):
                        CacheServer(e.w.node(n), memory=256 * 1024 * 1024, item_size_max=5 * 1024 * 1024)
                expected = replicas(e)
                e.probe(3600, 60.0, 4 * 3600)
                e.run(4 * 3600 + 120)
                marked = min(e.metric_times('cortex_compactor_blocks_marked_for_deletion_total', 'compactor1'))
                bad = [t - marked for t, o, _ in e.answers if o != 'ok']
                failed.append({'seed': seed, 'failed': len(bad),
                               'window_s': [round(min(bad)), round(max(bad))] if bad else None})
                self.assertTrue(all(o == 'ok' or 'consistency check failed' in o for _, o, _ in e.answers))
                # a store-gateway may answer for a deleted block from its caches; every answer is still whole
                self.assertTrue(all(series == expected for _, o, series in e.answers if o == 'ok'))
            short[arm] = failed
        out['short_deletion_delay'] = short
        FINDINGS['writer_without_a_cache'] = out

    def test_a_restarted_metadata_memcached_sends_its_misses_to_the_bucket(self):
        """Source: a memcached restart returns an empty server; the client keeps its place in the hash ring,
        so its keys miss. Model adds: the bucket requests that follow, by party, against the same run with
        no restart, and whether the bucket answers SlowDown. The misses client sends store-path queries from
        13 h; the restart is at 14 h."""
        out = []
        for seed in (1, 2, 3):
            arms = {}
            for arm in ('control', 'restart'):
                w, cfg, nodes = deployment(v4, seed=seed, panels=PANELS)
                watch = Watch(w, cfg, buckets=(cfg['bucket'], cfg['rules_bucket']))  # the rulers read the rules bucket
                Misses(w, cfg, start=13 * 3600)
                w.run(until=14 * 3600)
                t = w.now()
                held = live_items(nodes['metadata-cache1'])
                if arm == 'restart':
                    w.crash('metadata-cache1')  # the kubelet starts it again, empty
                w.run(until=t + 15)
                arms[arm + '_items_held_then_after_15s'] = (held, live_items(nodes['metadata-cache1']))
                w.run(until=t + 15 * 60)
                arms[arm] = watch.count(t, kinds=KINDS, by='role')
                arms[arm + '_slowdown'] = sum(m[4] for m in w.recorder.metrics
                                              if m[2] == 'bucket_requests' and m[3].get('code') == '503' and m[0] >= t)
                w.end()
                self.assertEqual(w.errors, [])
            extra = {r: arms['restart'].get(r, 0) - arms['control'].get(r, 0) for r in sorted(set(arms['restart']) | set(arms['control']))}
            out.append({'seed': seed, 'reads_15min': arms, 'extra_reads_by_role': extra})
            held, after = arms['restart_items_held_then_after_15s']
            self.assertGreater(held, 0)
            self.assertLess(after, held)  # back, and empty of what it held
        FINDINGS['metadata_memcached_restart'] = out

    def test_a_changed_rule_group_reaches_its_ruler_within_two_poll_intervals(self):
        """Source: Mimir caches rule storage for one poll interval, accepting stale rules "for about a
        polling interval (2 intervals in the worst case scenario due to the jitter applied)"; a change made
        through the ruler's config API is queued and sent to every ruler on a 10 s ticker, and each ruler
        syncs that tenant on its own 10 s ticker. Model adds: the delay from the change to its
        first evaluation, written straight to the bucket or set through the API, with and without the
        cache, over 30 seeds (the poll interval's jitter is drawn once per ruler)."""
        arms = [(path, cache) for path in ('bucket', 'api') for cache in (False, True)]
        runs = over_seeds(rule_change, [(seed, path, cache) for path, cache in arms for seed in SEEDS])
        out = {}
        for k, (path, cache) in enumerate(arms):
            out['%s, %s' % (path, 'cache' if cache else 'no cache')] = runs[k * len(SEEDS):(k + 1) * len(SEEDS)]
        FINDINGS['rule_group_change_delay_s'] = {'by_seed': out, 'summary': {a: stats(d) for a, d in out.items()}}
        self.assertTrue(all(d <= JITTER * POLL + EVAL + 5 for d in out['bucket, no cache']))
        self.assertTrue(all(d <= 2 * JITTER * POLL + EVAL + 5 for d in out['bucket, cache']))
        self.assertGreater(max(out['bucket, cache']), JITTER * POLL + EVAL + 5)  # the cache's second interval
        for arm in ('api, no cache', 'api, cache'):  # two ticks, then the next slot: the cache plays no part
            self.assertTrue(all(d <= 2 * TICK + EVAL + 5 for d in out[arm]))
        self.assertEqual(out['api, no cache'], out['api, cache'])

    def test_a_tenants_first_group_set_through_the_api_stops_when_the_next_sync_reads_a_stale_listing(self):
        """Source: #17592 (observed on 3.2.1): the tenants listing is cached, so the periodic sync after a
        new tenant's first group drops it ("~567 s against a 600 s TTL"); the API sync lists the tenant past
        the cache. Model adds, in the v4 deployment over 30 seeds: how often
        the next periodic sync of the ruler that runs the group drops it, and for how long."""
        runs = over_seeds(first_group, SEEDS)
        stopped = [r for r in runs if r['stopped_s']]
        FINDINGS['first_group_through_the_api'] = {
            'by_seed': runs, 'seeds_stopped': len(stopped),
            'first_evaluation_s_when_not_stopped': stats([r['first_s'] for r in runs if not r['stopped_s']]),
            'stopped_s': stats([x for r in stopped for x in r['stopped_s']]) if stopped else None}
        self.assertTrue(stopped and len(stopped) < len(runs))  # both outcomes occur
        for r in runs:
            # the API sync starts the group in every seed, within two queue ticks
            self.assertTrue(r['owner_api'] and r['owner_api'][0][1] and r['owner_api'][0][0] <= 2 * TICK + 1, r['seed'])
            dropped = [t for t, has in r['owner_periodic'] if not has]
            # the group stops exactly when a periodic sync of its ruler reads a listing without the tenant
            self.assertEqual(bool(r['stopped_s']), bool(dropped), r['seed'])
            if not dropped:
                self.assertLessEqual(r['first_s'], 2 * TICK + EVAL + 5, r['seed'])
            for start, _ in r['pauses']:  # a pause starts at that sync
                self.assertTrue(any(start <= t <= start + EVAL for t in dropped), r['seed'])
            for length in r['stopped_s']:  # and lasts until the ruler's next one, at most one jittered poll
                self.assertLessEqual(length, JITTER * POLL + EVAL, r['seed'])

    def test_samples_later_than_the_evaluation_delay_are_missing_from_recorded_series(self):
        """Source: `-ruler.evaluation-delay-duration` "to ensure the underlying metrics have been pushed".
        Model adds: a writer cut off from the distributors retries; samples landing after their slot's
        evaluation are missing from the recorded series for good. A 3-minute cut and an 8-minute one over 30
        seeds: the 5-minute lookback keeps every series in the window through the first."""
        runs = over_seeds(late_samples, [(seed, minutes) for minutes in (3, 8) for seed in SEEDS])
        out = {'3_min': runs[:len(SEEDS)], '8_min': runs[len(SEEDS):]}
        FINDINGS['late_samples_and_the_evaluation_delay'] = {
            'by_seed': out, 'summary': {k: {'seeds_short': sum(1 for r in v if r['slots_short']),
                                            'slots_short': stats([r['slots_short'] for r in v])}
                                        for k, v in out.items()}}
        for r in out['3_min']:
            self.assertEqual(r['slots_short'], 0, r['seed'])
        for r in out['8_min']:
            self.assertGreater(r['slots_short'], 0, r['seed'])
            self.assertEqual(r['counted_now'], [40], r['seed'])

    @classmethod
    def tearDownClass(cls):
        if FINDINGS:
            print('\nFINDINGS ' + json.dumps(FINDINGS, sort_keys=True))


if __name__ == '__main__':
    unittest.main()
