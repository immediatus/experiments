"""Cairn v6's acceptance scenarios: each states its source and what the model adds.

The numbers these runs produce are findings for the design note, not gates: the assertions pin the
mechanism, and `FINDINGS` collects the measured values (stop rule: a scenario that runs is done).
Each runs the v6 deployment with fewer tenants and stateless replicas (test_v6.small) and says what else it changed.

Run one scenario per process: python3 -m unittest test_v6_scenarios.ScenarioTest.<name>
"""
import collections
import json
import unittest
from unittest import mock

import model_path  # noqa: F401
from cairn.media.ring import READ_NO_EXTEND
from cairn.rt.sim import World
from cairn.versions import v5, v6
from incidence.decoupling import calls, cpu_cluster, cpus, heavy_queries, metrics
from incidence.lookback import ARMS, H, copied_13h, forget, until_done
from test_v4_scenarios import over_seeds, stats
from test_v6 import names, small
from test_v6_migration import PER_ZONE
from test_v6_migration import small as migration_cluster

FINDINGS: dict[str, dict] = {}
SEEDS = range(1, 11)
WARM = 300.0  # every ingester has caught up and every rule group has run by then


# -- 9. strong reads without offsets (Part 1's finding on the frontends' partition ring)

def strong_reads(args):
    """The ruler's dependent rules read strongly through the ruler query path. The jsonnet starts the query-frontends
    without -memberlist.join, so their partition ring is empty and they send no offsets; `joined` gives them the flag.
    Returns, after the warm-up: strong requests at the ingesters by whether they carried an offset, the waits at the
    ingesters and at the frontends, failures, the last produced offset lookups by caller, and the chained group's
    evaluation time."""
    seed, joined, until = args
    cfg = small(v6.load())
    dependent = sorted(cfg['tenants'])[1]
    cfg['rules'][dependent].append({'name': 'chain', 'namespace': 'tally', 'interval': 0, 'rules': [
        {'record': 'tally:a', 'matchers': {'__name__': 'tally_series'}},
        {'record': 'tally:b', 'matchers': {'__name__': 'tally:a'}}]})
    if joined:
        for n in names(cfg, 'ruler-query-frontend'):
            cfg['nodes'][n].setdefault('params', {})['join_gossip'] = True
    w = World(seed=seed)
    d = v6.deploy_sim(w, cfg)
    w.run(until=until)
    ingesters = set(names(cfg, 'ingester'))
    req = metrics(w, 'cortex_ingest_storage_strong_consistency_requests_total')
    waits = metrics(w, 'cortex_ingest_storage_strong_consistency_wait_duration_seconds')
    at_ing = [x for x in req if x[0] in ingesters]
    lookups = [x for x in metrics(w, 'cortex_ingest_storage_reader_last_produced_offset_requests_total') if x[0] in ingesters]
    group = [x[2] for x in metrics(w, 'cortex_prometheus_rule_group_last_duration_seconds')
             if x[1].get('user') == dependent and x[1].get('rule_group', '').endswith('chain')]
    out = {'seed': seed, 'joined': joined,
           'with_offset': sum(1 for x in at_ing if x[1].get('with_offset')),
           'without_offset': sum(1 for x in at_ing if not x[1].get('with_offset')),
           'at_frontends': sum(1 for x in req if x[1].get('component') == 'query-frontend'),
           'failures': len(metrics(w, 'cortex_ingest_storage_strong_consistency_failures_total')),
           'ingester_wait_s': stats([round(x[2], 4) for x in waits if x[0] in ingesters]),
           'frontend_wait_s': stats([round(x[2], 4) for x in waits if x[0] not in ingesters]),
           'lookups_per_ingester_s': round(len(lookups) / len(ingesters) / (until - WARM), 3),
           'log_offsets_calls': calls(w, 'log_offsets'),
           'chain_group_s': stats([round(x, 4) for x in group]),
           'frontend_ring': d[names(cfg, 'ruler-query-frontend')[0]].offsets.partitions.ring().partition_ids()}
    out['missing_ratio'] = round(out['without_offset'] / max(1, out['with_offset'] + out['without_offset']), 4)
    w.end()
    assert w.errors == [], w.errors[:2]
    return out


# -- 2. strong reads during catch-up

def catch_up(args):
    """One ingester is killed under write load and comes back after `outage` seconds (0: the kubelet's 10 s backoff);
    a probe reads its tenant strongly every 2 s. Returns the seconds from its restart to the end of its catch-up's first
    pass, to the end of its catch-up (running), and to the first query and the first strong read it serves; the
    querier's view of it in the instance ring; the lag its catch-up ended with, its strong-read waits and any
    failures."""
    seed, outage, after = args
    victim, at = 'ingester-zone-a-0', 600.0
    cfg = cpu_cluster(v6)
    cfg['nodes']['probe'] = {'role': 'reader', 'tenant': 'c01', 'params': {'interval': 2.0, 'range_s': 600.0}}
    w = World(seed=seed)
    d = v6.deploy_sim(w, cfg)
    cpus(w, cfg)
    w.run(until=at)
    old, policy = d[victim], w.hold_down(victim)
    w.run(until=at + (outage or policy['backoff']))
    back = w.now()
    w.bring_back(victim)
    caught, first_pass, seen = None, None, []
    client = d[names(cfg, 'querier')[0]].ring  # its snapshot is replaced at every change of the ring
    while w.now() < back + after:
        view = client.ring
        w.run(until=w.now() + 0.5)
        new = d.get(victim)
        if first_pass is None and new is not None and new is not old and new.startup_lag is not None:
            first_pass = w.now()  # set after every pass of the catch-up, the first included
        if caught is None and new is not None and new is not old and new.state == 'running':
            caught = w.now()
        inst = view.desc['ingesters'].get(victim)
        now = (inst['state'], view.healthy(inst, READ_NO_EXTEND)) if inst is not None else ('absent', False)
        if not seen or seen[-1][1:] != now:
            seen.append((round(w.now() - back, 1),) + now)
    asked = [c for c in w.recorder.calls if c[2] == victim and c[3] == 'ingester_query' and c[0] >= back]
    waits = [(m[0], m[4]) for m in w.recorder.metrics if m[1] == victim and m[0] >= back
             and m[2] == 'cortex_ingest_storage_strong_consistency_wait_duration_seconds']
    out = {'seed': seed, 'outage_s': outage, 'caught_up_after_s': round(caught - back, 1) if caught else None,
           'first_pass_after_s': round(first_pass - back, 1) if first_pass else None,
           'first_strong_after_s': round(waits[0][0] - back, 1) if waits else None,
           'querier_ring_view': seen,  # (seconds after the restart, state, healthy for reads) at each change
           'first_query_after_s': round(asked[0][0] - back, 1) if asked else None,
           'queries_before_catch_up': sum(1 for c in asked if caught is None or c[0] < caught),
           'startup_lag_s': round(d[victim].startup_lag, 4) if d[victim].startup_lag is not None else None,
           'strong_reads': len(waits),
           'waits_s': stats([round(x[1], 3) for x in waits]) if waits else None,
           'consumed_offset': d[victim].consumed_offset, 'peer_consumed_offset': d['ingester-zone-b-0'].consumed_offset,
           'state': d[victim].state,
           'failures': len(metrics(w, 'cortex_ingest_storage_strong_consistency_failures_total', since=at)),
           'probe_failed': d['probe'].stats['failed'], 'probe_ok': d['probe'].stats['ok']}
    w.end()
    assert w.errors == [], w.errors[:2]
    return out


# -- 4. a zone rolled while another is down

def zone_roll(args):
    """Zone b's ingesters are lost at 600 s; at 700 s zone a is rolled, all its pods at once (the jsonnet's
    rollout-max-unavailable 50 covers a whole zone of this size) or one at a time (each after the previous caught up and
    a 15 s readiness period). `zones` 2 drops zone c (the migration test's `ingest_storage_ingester_zones: 2`). A probe
    per tenant reads every 2 s. Returns each tenant's failed and answered probes, the read shard every tenant has with
    the 13 h lookback, and the roll's length."""
    seed, zones, batch = args
    cfg = small(v6.load())
    if zones == 2:
        for n in [n for n in cfg['nodes'] if n.startswith('ingester-zone-c')]:
            del cfg['nodes'][n]
    for t in cfg['tenants']:
        cfg['nodes']['probe-' + t] = {'role': 'reader', 'tenant': t, 'params': {'interval': 2.0, 'range_s': 600.0}}
    w = World(seed=seed)
    d = v6.deploy_sim(w, cfg)
    w.run(until=600.0)
    for n in names(cfg, 'ingester'):
        if n.startswith('ingester-zone-b'):
            w.hold_down(n)
    w.run(until=700.0)
    for n in [n for n in names(cfg, 'ingester') if n.startswith('ingester-zone-a')]:
        old = d[n]
        w.crash(n)
        while batch == 'one' and (d.get(n) is old or d.get(n) is None or d[n].startup_lag is None):
            w.run(until=w.now() + 1)
        if batch == 'one':
            w.run(until=w.now() + 15)
    rolled = w.now()
    w.run(until=max(1100.0, rolled + 120))
    q = d[names(cfg, 'querier')[0]]
    shard = {t: len(q._partition_sets(t)) for t in sorted(cfg['tenants'])}
    out = {'seed': seed, 'zones': zones, 'batch': batch, 'roll_s': round(rolled - 700.0, 1), 'read_shard': shard,
           'failed': {t: sum(d['probe-' + t].stats['failed'].values()) for t in sorted(cfg['tenants'])},
           'ok': {t: d['probe-' + t].stats['ok'] for t in sorted(cfg['tenants'])}}
    w.end()
    assert w.errors == [], w.errors[:2]
    return out


# -- 8. brokers lost

def spread(cfg):
    """Cairn's leaders are fixed, so a lost leader would take its partition down for good, where Kafka elects
    another in-sync replica. Here kafka-2 leads no partition that has an owner (0 to 3), which is the state after
    Kafka's election: the scenario loses a follower first, then a leader of half the partitions."""
    b = cfg['log']['brokers']
    return {p: ([b[p % 2], b[1 - p % 2], b[2]] if p < 4 else [b[2], b[0], b[1]]) for p in range(cfg['log']['partitions'])}


def brokers_lost(args):
    """kafka-2 is lost at 600 s, kafka-1 too at 900 s (in-sync replicas fall below min.insync.replicas 2), both come
    back at 1200 s. Returns the writers' sent, dropped, retried and pending samples at each mark (with the seconds from
    each loss to the writers' last retry), the distributors'
    discard reasons after the return, and the readers' failures."""
    seed, = args
    with mock.patch.object(v6, 'assignment', spread):
        cfg = small(v6.load())
        w = World(seed=seed)
        d = v6.deploy_sim(w, cfg)
        writers = names(cfg, 'writer')

        def snap():
            out = {k: sum(d[n].stats[k] for n in writers) for k in ('sent_samples', 'dropped_samples', 'retries')}
            out['pending'] = sum(d[n].pending_samples for n in writers)  # integer sum
            return out
        marks, held = {}, []
        w.run(until=600.0)
        marks['healthy'] = snap()
        for lost, until in (('kafka-2', 900.0), ('kafka-1', 1200.0)):
            w.hold_down(lost)
            held.append(lost)
            marks['lost %s' % lost] = snap()
            last_retry, retries = 0.0, marks['lost %s' % lost]['retries']
            while w.now() < until:
                w.run(until=w.now() + 1)
                if snap()['retries'] > retries:
                    retries, last_retry = snap()['retries'], round(w.now() - (until - 300.0))
            marks['%s +300 s' % lost] = dict(snap(), last_retry_after_s=last_retry)
        back = w.now()
        for n in held:
            w.bring_back(n)
        w.run(until=back + 300.0)
        marks['back +300 s'] = snap()
        reasons = collections.Counter()
        for m in w.recorder.metrics:
            if m[0] >= back and m[2] == 'cortex_discarded_samples_total':
                reasons[m[3]['reason']] += m[4]
        out = {'seed': seed, 'marks': marks, 'discarded_after_return': dict(reasons),
               'reader_failures': sum(sum(d[n].stats['failed'].values()) for n in names(cfg, 'reader'))}
        w.end()
        assert w.errors == [], w.errors[:2]
    return out


# -- 5. the migration's dual write

def dual_write(args):
    """Mimir's migration on a running cluster up to the querier switch (steps 1, 2 and 3), 600 s of dual write before
    it. `outage`: kafka-1 and kafka-2 are lost for 120 s from 120 s into the dual write, which leaves every partition
    below min.insync.replicas (in Kafka as here, whichever broker leads). `ignore`: the jsonnet's
    `ingest_storage_migration_ignore_ingest_storage_errors`. 60 s after the switch a querier is asked for each
    tenant's whole history. Returns the acknowledged samples a querier no longer returns, split by when they were
    written (before the dual write, during the outage, other; a sample's batch may leave up to 30 s after it was
    scraped, so the 30 s before each boundary is counted apart), with the writers' retries and drops."""
    seed, outage, ignore = args
    cfg = migration_cluster(v6.classic(v5.load(), per_zone=PER_ZONE))
    w = World(seed=seed)
    d = v6.deploy_sim(w, cfg)
    w.run(until=600.0)
    until_done(w, v6.migrate_ingest(d, '1'))
    d.cfg['ingest']['ignore_errors'] = ignore
    until_done(w, v6.migrate_ingest(d, '2'))
    writers = {node['tenant']: n for n, node in cfg['nodes'].items() if node['role'] == 'writer'}
    clock = w.nodes[writers[sorted(writers)[0]]]
    dual = clock.wall() * 1000
    window = (dual + 120_000, dual + 240_000)
    if outage:
        w.run(until=w.now() + 120.0)
        for n in ('kafka-1', 'kafka-2'):
            w.hold_down(n)
        w.run(until=w.now() + 120.0)
        for n in ('kafka-1', 'kafka-2'):
            w.bring_back(n)
    w.run(until=w.now() + 600.0 - (240.0 if outage else 0.0))
    until_done(w, v6.migrate_ingest(d, '3'))
    w.run(until=w.now() + 60.0)
    now = clock.wall() * 1000
    asker, answers = w.node('auditor'), {}
    querier = names(cfg, 'querier')[0]

    async def ask(t):
        answers[t] = await asker.rpc(querier, 'query', {'tenant': t, 'matchers': {}, 'start': 0, 'end': int(now)}, 60.0)
    for t in sorted(cfg['tenants']):
        asker.spawn(ask(t), 'ask')
    w.run(until=w.now() + 10.0)
    out = {'seed': seed, 'outage': outage, 'ignore': ignore, 'acked': 0,
           'missing': {'before_dual_write': 0, 'outage_window': 0, 'other': 0, 'near_a_boundary': 0},
           'retries': sum(d[n].stats['retries'] for n in writers.values()),
           'dropped': sum(d[n].stats['dropped_samples'] for n in writers.values())}
    for t, n in writers.items():
        got = collections.defaultdict(set)
        for labels, _, ts in answers[t]['series']:
            got[json.dumps(labels, separators=(',', ':'))].update(ts)
        for key, (_, tss) in d[n].acked.items():
            for ts in tss:
                if ts > now - 30_000:
                    continue
                out['acked'] += 1
                if ts not in got.get(key, ()):
                    part = ('before_dual_write' if ts < dual - 30_000 else 'near_a_boundary' if ts < dual else
                            'outage_window' if outage and window[0] <= ts <= window[1] else
                            'near_a_boundary' if outage and window[0] - 30_000 <= ts < window[0] else 'other')
                    out['missing'][part] += 1
    out['acked_before_dual_write'] = sum(1 for n in writers.values() for _, tss in d[n].acked.values()
                                         for ts in tss if ts < dual - 30_000)
    w.end()
    assert w.errors == [], w.errors[:2]
    return out


# -- 3. a partition added to a running tenant

def partition_growth(args):
    """One tenant on every partition (shard size 0) uses `use` of its series limit, one series per stripe; at 600 s a
    fifth partition is added (an ingester in each zone) or not; when it is ACTIVE, a fifth of the tenant's series are
    replaced, as a rollout of its pods does. Returns each ingester's limit (the global limit over the active partitions
    of the shard, no replication factor), the most series an ingester of an old partition holds, the samples the
    ingesters refused before and after the replacement, and the samples the writers were told were refused."""
    seed, use, grow = args
    cfg = small(v6.load(), tenants=1)
    t = sorted(cfg['tenants'])[0]
    active = cfg['tenants'][t]['active_series']
    limit = round(active / use)
    cfg['overrides'][t] = dict(cfg['overrides'].get(t, {}), max_global_series_per_user=limit,
                               ingestion_partitions_tenant_shard_size=0, ingestion_rate=100000.0,
                               ingestion_burst_size=1000000)
    for n in names(cfg, 'writer'):
        cfg['nodes'][n]['params'] = dict(cfg['nodes'][n].get('params', {}), stripes=active)
    w = World(seed=seed)
    d = v6.deploy_sim(w, cfg)
    w.run(until=600.0)
    old = names(cfg, 'ingester')
    if grow:
        new = ['ingester-zone-%s-4' % z for z in 'abc']
        for n in new:
            cfg['nodes'][n] = {'role': 'ingester', 'zone': 'zone-' + n[len('ingester-zone-')]}
            if n.endswith('c-4'):
                cfg['nodes'][n]['params'] = {'ship': False}
        until_done(w, d.sequence(d.add(new)))
        ring = d[names(cfg, 'distributor')[0]].partitions
        while 4 not in ring.ring().active_partition_ids():
            w.run(until=w.now() + 1)
    active_at = w.now()
    w.run(until=w.now() + 60.0)

    def refused():
        return sum(d[n].discarded(t).get('per_user_series_limit', 0) for n in names(cfg, 'ingester') if d[n].head(t))
    before = refused()
    out = {'seed': seed, 'use': use, 'grown': grow, 'limit': limit, 'allowed': d[old[0]].series_limit(t),
           'held': max(d[n].head(t)['series'] for n in old), 'refused_before_rollout': before,
           'partition_active_after_s': round(active_at - 600.0, 1)}
    for n in names(cfg, 'writer'):
        d[n].rollout(0.2)
    w.run(until=w.now() + 60.0)
    out['refused_after_rollout'] = refused() - before
    out['new_partition_series'] = max([(d[n].head(t) or {'series': 0})['series'] for n in names(cfg, 'ingester')
                                       if n.endswith('-4')] or [0])
    out['writer_dropped'] = sum(d[n].stats['dropped_samples'] for n in names(cfg, 'writer'))  # integer sum
    w.end()
    assert w.errors == [], w.errors[:2]
    return out


# -- 1. the requirement: heavy queries against v5 and v6

# -- 7. the copied 13 h

# -- 6. the published two-cluster migration: the compactor handover

def handover(args):
    """The published procedure moves the compactors from the old cluster to the new one on the shared bucket: old to
    0, new scaled out "ideally within 15 minutes". Here one cluster's compactor is gone for `gap` seconds from 4.5 h,
    the time between the two steps, while a probe per tenant asks every 30 s for the last hour. The queriers'
    query-store-after is 10 minutes, so that the store path, which reads the bucket index, is asked in a cluster
    younger than 12 h; the index's staleness check does not depend on it. Both clusters uploading to the bucket is not modelled. Returns the
    probes failed and the seconds from the compactor leaving to the first and last failure (10 s resolution)."""
    seed, gap = args
    cfg = small(v6.load(), tenants=2)
    for t in cfg['tenants']:
        cfg['nodes']['probe-' + t] = {'role': 'reader', 'tenant': t, 'params': {'interval': 30.0, 'range_s': 3600.0}}
    for n in names(cfg, 'querier'):  # a young cluster: the store path is asked only past query-store-after
        cfg['nodes'][n]['params'] = dict(cfg['nodes'][n].get('params', {}), query_store_after=600.0)
    w = World(seed=seed)
    d = v6.deploy_sim(w, cfg)
    for k in range(4):  # the head is compacted once it spans 1.5 block ranges (3 h); the index follows the upload
        w.run(until=(k + 1) * H)
        forget(w)
    w.run(until=4.5 * H)
    q = d[names(cfg, 'querier')[0]]
    ages = [round(q.rt.wall() - e['index']['updated_at']) for e in q.indexes.values() if e['index'] is not None]
    compactor = names(cfg, 'compactor')[0]
    w.hold_down(compactor)
    left = w.now()
    probes = ['probe-' + t for t in sorted(cfg['tenants'])]
    first_failure, last_failure, back = None, None, None

    def failed():
        return sum(sum(d[n].stats['failed'].values()) for n in probes)
    before = failed()
    while w.now() < left + gap + 1800.0:
        if back is None and w.now() >= left + gap:
            back = w.now()
            w.bring_back(compactor)
        count = failed()
        w.run(until=w.now() + 10.0)
        if int(w.now()) % 3600 < 10:
            forget(w)
        if failed() > count:
            first_failure = first_failure if first_failure is not None else round(w.now() - left)
            last_failure = round(w.now() - left)
    out = {'seed': seed, 'gap_s': gap, 'failed': failed() - before,
           'ok': {n: d[n].stats['ok'] for n in probes}, 'first_failure_after_s': first_failure,
           'last_failure_after_s': last_failure, 'index_ages_at_stop_s': ages}
    w.end()
    assert w.errors == [], w.errors[:2]
    return out


class ScenarioTest(unittest.TestCase):
    maxDiff = None

    def test_strong_reads_without_offsets_wait_for_the_next_lookup_at_every_ingester(self):
        runs = over_seeds(strong_reads, [(s, j, 900.0) for s in SEEDS for j in (False, True)])
        FINDINGS['strong_reads_without_offsets'] = {'by_run': runs, 'summary': {
            'joined' if j else 'unjoined': {k: stats([r[k] for r in runs if r['joined'] == j])
                                           for k in ('missing_ratio', 'failures', 'lookups_per_ingester_s')}
            for j in (False, True)}}
        for r in runs:
            self.assertGreater(r['with_offset'] + r['without_offset'], 0, r)
            if r['joined']:
                self.assertEqual((r['missing_ratio'], r['frontend_ring']), (0.0, [0, 1, 2, 3]), r)
            else:
                self.assertEqual((r['missing_ratio'], r['frontend_ring']), (1.0, []), r)
            # the ingesters' lookups run on their poll grid whether or not a query waits (constant load on Kafka)
            self.assertAlmostEqual(r['lookups_per_ingester_s'], 1 / v6.LOG_DEFAULTS['lpo_poll'], delta=0.1)

    def test_a_restarted_ingester_serves_strong_reads_only_after_its_catch_up(self):
        runs = over_seeds(catch_up, [(s, o, 1200.0) for s in SEEDS[:3] for o in (0.0, 300.0)])
        FINDINGS['catch_up'] = {'by_run': runs}
        run = {(r['seed'], r['outage_s']): r for r in runs}
        for r in runs:
            self.assertIsNotNone(r['caught_up_after_s'], r)
            self.assertIsNotNone(r['first_strong_after_s'], r)
            self.assertGreaterEqual(r['first_strong_after_s'], r['caught_up_after_s'], r)  # not running before
            self.assertLessEqual(r['startup_lag_s'], 15.0, r)  # -ingest-storage.kafka.max-consumer-lag-at-startup
            self.assertLess(r['waits_s']['max'], 20.0, r)       # -ingest-storage.kafka.wait-strong-read-consistency-timeout
            self.assertEqual((r['failures'], sum(r['probe_failed'].values())), (0, 0), r)
        for seed in SEEDS[:3]:  # the backlog grows with the outage, and so does the catch-up
            self.assertGreater(run[seed, 300.0]['caught_up_after_s'], run[seed, 0.0]['caught_up_after_s'])

    def test_a_zone_rolled_while_another_is_down_fails_reads_only_without_a_third_zone(self):
        arms = [(z, b) for z in (3, 2) for b in ('zone', 'one')]
        runs = over_seeds(zone_roll, [(s, z, b) for s in SEEDS for z, b in arms])
        FINDINGS['zone_roll'] = {'by_run': runs, 'summary': {'zones%d_%s' % arm: {
            'failed_per_tenant': stats([f for r in runs if (r['zones'], r['batch']) == arm for f in r['failed'].values()]),
            'roll_s': stats([r['roll_s'] for r in runs if (r['zones'], r['batch']) == arm])} for arm in arms}}
        for r in runs:
            self.assertEqual(set(r['read_shard'].values()), {4}, r)  # every partition turned ACTIVE within the lookback
            if r['zones'] == 3:
                self.assertEqual(set(r['failed'].values()), {0}, r)
            else:
                self.assertGreater(min(r['failed'].values()), 0, r)

    def test_a_lost_follower_stalls_writes_until_dropped_and_the_backlog_meets_the_rate_limit(self):
        runs = over_seeds(brokers_lost, [(s,) for s in SEEDS])
        FINDINGS['brokers_lost'] = {'by_run': runs, 'summary': {
            'one_down_last_retry_after_s': stats([r['marks']['kafka-2 +300 s']['last_retry_after_s'] for r in runs]),
            'two_down_pending': stats([r['marks']['kafka-1 +300 s']['pending'] for r in runs]),
            'dropped_after_return': stats([r['marks']['back +300 s']['dropped_samples']
                                           - r['marks']['kafka-1 +300 s']['dropped_samples'] for r in runs])}}
        for r in runs:
            m = r['marks']
            self.assertEqual(m['healthy']['dropped_samples'], 0, r)
            self.assertLess(m['kafka-2 +300 s']['last_retry_after_s'], 120, r)  # one follower: writes come back
            self.assertGreater(m['kafka-2 +300 s']['sent_samples'], m['lost kafka-2']['sent_samples'], r)
            self.assertEqual(m['kafka-1 +300 s']['sent_samples'], m['lost kafka-1']['sent_samples'], r)  # two: none
            self.assertEqual(m['kafka-1 +300 s']['dropped_samples'], m['healthy']['dropped_samples'], r)  # held, not lost
            self.assertLessEqual(set(r['discarded_after_return']), {'rate_limited'}, r)
            self.assertEqual(sum(r['discarded_after_return'].values()),
                             m['back +300 s']['dropped_samples'] - m['kafka-1 +300 s']['dropped_samples'], r)

    def test_the_querier_switch_hides_what_the_log_never_had(self):
        arms = [(False, False), (True, True), (True, False)]
        runs = over_seeds(dual_write, [(s, o, i) for s in SEEDS for o, i in arms])
        FINDINGS['dual_write'] = {'by_run': runs, 'summary': {'outage%s_ignore%s' % arm: {
            k: stats([r['missing'][k] for r in runs if (r['outage'], r['ignore']) == arm])
            for k in ('before_dual_write', 'outage_window', 'other')} for arm in arms}}
        for r in runs:
            # everything acknowledged before the dual write lives only in classic ingesters, which queriers no
            # longer ask, and the store is asked only for data older than 12 h
            self.assertEqual(r['missing']['before_dual_write'], r['acked_before_dual_write'], r)
            self.assertEqual(r['missing']['other'], 0, r)
            if r['outage'] and r['ignore']:
                self.assertGreater(r['missing']['outage_window'], 0, r)  # acknowledged by the classic ingesters only
            else:
                self.assertEqual(r['missing']['outage_window'], 0, r)

    def test_a_partition_added_divides_the_series_limit_before_any_series_moves(self):
        arms = [(u, g) for u in (0.7, 0.9) for g in (False, True)]
        runs = over_seeds(partition_growth, [(s, u, g) for s in SEEDS[:3] for u, g in arms])
        FINDINGS['partition_growth'] = {'by_run': runs}
        for r in runs:
            parts = 5 if r['grown'] else 4
            self.assertAlmostEqual(r['allowed'], r['limit'] / parts, delta=1, msg=r)
            if r['grown']:  # the share fell, and the series that moved to the new partition stay in the old heads
                self.assertGreater(r['refused_after_rollout'], 0, r)
            elif r['held'] < r['allowed']:
                self.assertEqual(r['refused_before_rollout'], 0, r)
            else:  # the tenant's series do not hash evenly: the fullest partition reached its share unaided
                self.assertGreater(r['refused_before_rollout'] + r['refused_after_rollout'], 0, r)
            self.assertEqual(r['writer_dropped'], 0, r)  # acknowledged when the log took it: no refusal reaches it

    def test_the_ingesters_keep_less_than_the_queriers_ask_them_for(self):
        runs = over_seeds(copied_13h, [(1, arm) for arm in ARMS])
        FINDINGS['copied_13h'] = {'by_run': runs}
        by = {r['arm']: r for r in runs}
        for r in runs:
            self.assertGreater(r['acked_in_hour'], 0, r)
            self.assertFalse(r['partition_3_left'], r)  # deleted once INACTIVE for its delay and without owners
        for arm in ('defaults', 'lookback_raised', 'all_raised'):
            self.assertEqual(set(by[arm]['missing_by_hour_after_downscale'].values()), {0}, by[arm])
        for arm in ('store_after_raised', 'copied', 'copied_and_retained', 'ingesters_raised',
                    'all_but_idle_timeout'):  # asked of ingesters until 24 h, then of the store
            missing = {int(h): n for h, n in by[arm]['missing_by_hour_after_downscale'].items()}
            self.assertEqual({missing[h] for h in missing if h < 13 or h >= 24}, {0}, by[arm])
            self.assertGreater(min(missing[h] for h in missing if 15 <= h <= 23), 0, by[arm])
        # with the ingesters keeping everything, only the partition that stopped receiving samples is missing: the
        # queriers stop asking it after their own retention (13 h), and without that its ingesters close its idle
        # TSDB after -blocks-storage.tsdb.close-idle-tsdb-timeout (13 h)
        for arm in ('copied_and_retained', 'ingesters_raised', 'all_but_idle_timeout'):
            missing = by[arm]['missing_by_hour_after_downscale'].values()
            self.assertLess(max(missing), by[arm]['acked_in_hour'], by[arm])

    def test_a_compactor_handover_over_the_stale_period_fails_store_reads(self):
        runs = over_seeds(handover, [(s, g) for s in SEEDS[:3] for g in (900.0, 4500.0)])
        FINDINGS['handover'] = {'by_run': runs}
        for r in runs:
            self.assertTrue(r['index_ages_at_stop_s'], r)  # an index to go stale
            if r['gap_s'] < 3600.0:
                self.assertEqual(r['failed'], 0, r)
            else:  # -blocks-storage.bucket-store.bucket-index.max-stale-period 1 h, plus the index's age at the stop
                self.assertGreater(r['failed'], 0, r)
                self.assertGreaterEqual(r['first_failure_after_s'], 3600 - max(r['index_ages_at_stop_s']), r)

    def test_heavy_queries_slow_writes_only_where_writes_and_queries_share_the_ingesters(self):
        runs = over_seeds(heavy_queries, [(seed, v, h) for seed in SEEDS[:5] for v in (5, 6) for h in (0, 32, 64)])
        FINDINGS['heavy_queries'] = {'by_run': runs}
        arm = collections.defaultdict(list)
        for r in runs:
            arm[r['version'], r['heavy']].append(r)
            self.assertEqual(r['probe_failed'], 0, r)
        for h in (0, 32, 64):  # a v6 write is acknowledged by the log: its latency does not see the ingesters
            self.assertLess(max(r['push_p99_s'] for r in arm[6, h]), 0.05, arm[6, h])
        run = {(r['seed'], r['version'], r['heavy']): r for r in runs}
        for seed in SEEDS[:5]:
            # v5: the same ingesters compute writes and queries, so queries slow the writes
            self.assertGreater(run[seed, 5, 64]['push_p99_s'], 2 * run[seed, 5, 0]['push_p99_s'])
            # v6: queries and consumption share them, so queries slow the consumption strong reads wait for
            self.assertGreater(run[seed, 6, 64]['strong_wait_p99_s'], run[seed, 6, 0]['strong_wait_p99_s'])

    @classmethod
    def tearDownClass(cls):
        if FINDINGS:
            print('\nFINDINGS ' + json.dumps(FINDINGS, sort_keys=True))


if __name__ == '__main__':
    unittest.main()
