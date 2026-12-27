"""The ruler (v4), read from Mimir 3.2.7 `pkg/ruler` (ruler.go, ruler_ring.go, storage.go, compat.go,
rulestore/bucketclient) and the vendored Prometheus `rules/group.go`:
- rule groups live in the rules bucket at `rules/<tenant>/<b64url namespace>/<b64url group>`; the rule
  store's caching bucket (ID "ruler") caches listings and group contents for the poll interval, with no
  invalidation of the listing;
- each group is owned by the first instance of the ruler ring (RF 1) at FNV-32a of
  `tenant/namespace/group`; JOINING and ACTIVE rulers count for the initial sync, ACTIVE ones after;
  a group whose owner is unhealthy is owned by no one; forgetting the owner (2 heartbeat timeouts)
  changes no healthy member, so the groups move at the next periodic sync;
- the ruler syncs on start, every poll interval (10 min, +-10% drawn once), and on a change in the
  ring's healthy ACTIVE members (checked every 5 s, +-20%);
- a group is evaluated every interval (1 min) on its own grid, offset by the hash of its name and file;
  a group whose evaluation outlasts its interval counts the iterations it missed, and the tick Go's
  ticker held runs the next evaluation at once, stamped with the latest slot passed;
- a recording rule here counts the series one selector matches with a sample in the 5-minute lookback
  ending at the evaluation time minus the evaluation delay (1 min), queried through an embedded
  querier, and writes one sample at that time through an embedded distributor.

Run: python3 -m unittest discover -s tests -p test_ruler.py
"""
import base64
import json
import unittest

import model_path  # noqa: F401
from cairn.components import ruler as rulermod
from cairn.components.ruler import Ruler
from cairn.media.bucket import BucketClient, BucketServer
from cairn.media.cache import CacheServer
from cairn.media.kv import ConsensusClient
from cairn.media.ring import JOINING, Lifecycler
from cairn.rt.api import RpcTimeout
from cairn.series import HttpError
from fixed_limits import FixedLimits
from test_querier import Env

MiB = 1024 * 1024


def b64(s):
    return base64.urlsafe_b64encode(s.encode()).decode()


def group(name, rules, namespace='ns', interval=0):
    return {'name': name, 'namespace': namespace, 'interval': interval,
            'rules': [{'record': r, 'matchers': m} for r, m in rules]}


class REnv(Env):
    def __init__(self, rulers=('r1',), cache=False, seed=1, **rparams):
        super().__init__(seed=seed, start_querier=False)
        self.rules = BucketServer(self.w.node('s3-rules'))
        self.mc = None
        if cache:
            self.mc = CacheServer(self.w.node('mc-meta'), memory=64 * MiB)
            rparams['rule_storage_cache'] = ['mc-meta']
        self.rparams = rparams
        self.rulers = {}
        self.names = list(rulers)
        self.w.run(until=31.0)

    def put_group(self, tenant, g):
        async def go():
            key = 'rules/%s/%s/%s' % (tenant, b64(g['namespace']), b64(g['name']))
            await BucketClient(self.client, 's3-rules', 30.0).put(key, json.dumps(g).encode())
        self.client.spawn(go(), 'put-group')

    def start_rulers(self):
        for name in self.names:
            self.rulers[name] = Ruler(self.w.node(name), 'consul', 's3-rules', 's3', **self.rparams)

    def evaluations(self, name=None):
        return [e for n, r in sorted(self.rulers.items()) if name in (None, n) for e in r.evaluations]

    def metric_total(self, metric, **labels):
        return sum(v for _, _, m, lb, v in self.w.recorder.metrics
                   if m == metric and all(lb.get(k) == x for k, x in labels.items()))


class Sharding(unittest.TestCase):
    def test_groups_are_sharded_over_rulers_by_the_ring(self):
        e = REnv(rulers=('r1', 'r2'))
        for i in range(20):
            e.put_group('t1', group('g%02d' % i, [('rec:%d' % i, {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(400)
        owned = {n: {(t, ns, g) for t, ns, g, _ in e.evaluations(n)} for n in e.names}
        self.assertEqual(owned['r1'] | owned['r2'], {('t1', 'ns', 'g%02d' % i) for i in range(20)})
        self.assertEqual(owned['r1'] & owned['r2'], set())
        self.assertTrue(owned['r1'] and owned['r2'])
        ring = e.rulers['r1'].ring.ring
        for t, ns, g in owned['r1'] | owned['r2']:
            token = rulermod.token_for_group(t, ns, g)
            want = ring.get(token, rulermod.RULE_EVAL).instances[0]['addr']
            self.assertIn((t, ns, g), owned[want])

    def test_the_group_token_is_fnv32a_of_tenant_namespace_and_group(self):
        h = 0x811c9dc5
        for c in b't1/ns/g':
            h = ((h ^ c) * 0x01000193) & 0xFFFFFFFF
        self.assertEqual(rulermod.token_for_group('t1', 'ns', 'g'), h)


class Evaluation(unittest.TestCase):
    def test_a_group_is_evaluated_every_minute_on_its_offset_grid(self):
        e = REnv()
        e.put_group('t1', group('g', [('rec', {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(600)
        ts = [t for _, _, _, t in e.evaluations()]
        self.assertGreaterEqual(len(ts), 8)
        self.assertEqual({round(b - a, 6) for a, b in zip(ts, ts[1:])}, {60.0})
        offset = rulermod.group_offset('t1', 'ns', 'g', 60.0)
        self.assertTrue(0 <= offset < 60)
        for t in ts:
            r = (t - offset) % 60.0
            self.assertAlmostEqual(min(r, 60.0 - r), 0.0, places=6)

    def test_a_group_with_its_own_interval_runs_on_that_interval(self):
        e = REnv()
        e.put_group('t1', group('g', [('rec', {'__name__': 'm'})], interval=120))
        e.run(40)
        e.start_rulers()
        e.run(1000)
        ts = [t for _, _, _, t in e.evaluations()]
        self.assertEqual({round(b - a, 6) for a, b in zip(ts, ts[1:])}, {120.0})

    def test_a_recording_rule_counts_series_at_t_minus_the_evaluation_delay_and_writes_one_sample(self):
        e = REnv()
        e.put_group('t1', group('g', [('rec:m', {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(100)
        r = e.rulers['r1']
        pushed = e.w.now()
        e.push_all([e.now_ms()], n=3)       # three series, a sample each
        slot = r.next_evaluation('t1', 'ns', 'g')
        while slot - 60.0 < pushed + 1.0:   # the first slot whose window holds them
            slot += 60.0
        e.run(slot - 30)
        e.push_all([e.now_ms()], n=2, labels=[['__name__', 'm'], ['pod', 'late']])  # after t - 1 min
        e.run(slot + 30)
        t_ms = int(round((slot - 60.0) * 1000))
        self.assertEqual(r.recorded[-1], ('t1', 'rec:m', t_ms, 3))  # written by the evaluation at the slot
        first = slot
        e.start_querier()
        e.run(first + 60)
        out = e.query(t_ms - 1, t_ms + 1, matchers={'__name__': 'rec:m'})
        e.run(first + 70)
        self.assertEqual(out[0]['series'], [[[['__name__', 'rec:m']], 1, [t_ms]]])
        self.assertEqual(e.metric_total('cortex_prometheus_rule_evaluations_total'), len(r.rule_evaluations))

    def test_a_slow_group_misses_iterations_and_counts_them(self):
        e = REnv()
        e.put_group('t1', group('g', [('rec', {'__name__': 'm'})]))
        e.w.configure_cpu('r1', cores=1.0)
        e.run(40)
        e.push_all([e.now_ms()], n=1)  # in the window of the first slots
        e.start_rulers()
        e.run(100)
        r = e.rulers['r1']
        first = r.next_evaluation('t1', 'ns', 'g')
        e.run(first - 1)
        r.querier.p['query_cpu_per_sample'] = 150.0  # this evaluation's one sample takes 150 s
        e.run(first + 1)
        r.querier.p['query_cpu_per_sample'] = 0.0
        e.run(first + 400)
        ts = [t for _, _, _, t in e.evaluations() if t >= first]
        # the 60 s slot is missed; Go's ticker holds one tick, so the 120 s slot runs at once, at 150 s,
        # stamped with its slot; the grid holds from there
        self.assertEqual(ts[:4], [first, first + 120.0, first + 180.0, first + 240.0])
        starts = [t for t, _, m, _, _ in e.w.recorder.metrics
                  if m == 'cortex_prometheus_rule_evaluations_total' and t >= first]
        self.assertAlmostEqual(starts[1], first + 150.0, delta=0.5)
        self.assertEqual(e.metric_total('cortex_prometheus_rule_group_iterations_missed_total'), 1)
        durations = [v for _, _, m, _, v in e.w.recorder.metrics
                     if m == 'cortex_prometheus_rule_group_last_duration_seconds']
        self.assertGreaterEqual(max(durations), 150.0)


class Failures(unittest.TestCase):
    def test_a_failed_query_counts_an_operator_failure_and_writes_nothing(self):
        e = REnv()
        e.put_group('t1', group('g', [('rec', {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(100)
        r = e.rulers['r1']
        for name in list(e.ings):
            e.w.crash(name)
        first = r.next_evaluation('t1', 'ns', 'g')
        before = len(r.recorded)
        e.run(first + 30)
        self.assertEqual(len(r.recorded), before)
        self.assertGreaterEqual(e.metric_total('cortex_prometheus_rule_evaluation_failures_total', reason='operator'), 1)


    def test_failures_are_the_operators_unless_a_4xx_other_than_429(self):
        self.assertTrue(rulermod.operator_controllable(HttpError(503)))
        self.assertTrue(rulermod.operator_controllable(HttpError(429)))
        self.assertTrue(rulermod.operator_controllable(RpcTimeout('slow')))
        self.assertFalse(rulermod.operator_controllable(HttpError(400)))
        self.assertFalse(rulermod.operator_controllable(HttpError(422)))


class Sync(unittest.TestCase):
    def test_the_initial_sync_takes_groups_while_the_ruler_is_joining(self):
        e = REnv()
        e.put_group('t1', group('g', [('rec', {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(100)
        t, reason, groups = e.rulers['r1'].syncs[0]
        self.assertEqual((reason, groups), ('initial', {('t1', 'ns', 'g'): ['rec']}))

    def changed_group_first_seen(self, cache):
        e = REnv(cache=cache)
        e.put_group('t1', group('g', [('old', {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(120)
        changed = e.w.now()
        e.put_group('t1', group('g', [('old', {'__name__': 'm'}), ('new', {'__name__': 'm'})]))
        e.run(changed + 2 * 1.1 * 600 + 120)
        r = e.rulers['r1']
        seen = [t for t, record in r.rule_evaluations if record == 'new']
        polls = [rules for t, reason, rules in r.syncs if reason == 'periodic' and t > changed]
        return changed, seen, 'new' in polls[0][('t1', 'ns', 'g')]

    def test_a_changed_rule_group_is_picked_up_at_the_first_poll_without_a_cache(self):
        changed, seen, first_poll_saw_it = self.changed_group_first_seen(cache=False)
        self.assertTrue(seen)
        self.assertLessEqual(seen[0] - changed, 1.1 * 600 + 60)
        self.assertTrue(first_poll_saw_it)

    def test_a_changed_rule_group_is_picked_up_within_two_poll_intervals(self):
        changed, seen, first_poll_saw_it = self.changed_group_first_seen(cache=True)
        self.assertTrue(seen)
        self.assertLessEqual(seen[0] - changed, 2 * 1.1 * 600 + 60)
        # the first poll read the group from the cache, stored at the initial sync for one poll interval
        self.assertFalse(first_poll_saw_it)

    def test_the_rule_store_uses_the_ruler_bucket_id_and_caches_the_tenants_listing(self):
        e = REnv(cache=True)
        e.put_group('t1', group('g', [('rec', {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(100)
        keys = sorted(e.mc.items)
        self.assertIn('ruler:iter:rules/', keys)  # isNotTenantsDir sees 'rules/', not ''
        self.assertIn('ruler:iter:rules/t1/:recursive', keys)
        self.assertIn('ruler:content:rules/t1/%s/%s' % (b64('ns'), b64('g')), keys)


class ApiSync(unittest.TestCase):
    """The ruler config API (api.go): a write through the rule store, then NotifySyncRulesAsync. The
    tenant waits in an outbound set drained every 10 s into SyncRules on every JOINING or ACTIVE ruler,
    whose inbound set is drained every 10 s into a sync of those tenants alone, listed past the cache
    (ruler.go run, syncRules with reason api-change; ruler_sync_queue.go)."""

    def api(self, e, name, tenant, g):
        out = []

        async def go():
            out.append(await e.client.rpc(name, 'set_rule_group', {'tenant': tenant, 'group': g}, 30.0))
        e.client.spawn(go(), 'api')
        return out

    def started(self, rulers=('r1', 'r2'), cache=True, **kw):
        e = REnv(rulers=rulers, cache=cache, **kw)
        e.put_group('t1', group('g', [('old', {'__name__': 'm'})]))
        e.put_group('t2', group('h', [('other', {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(200)
        return e

    def test_a_group_set_through_the_api_reaches_every_ruler_within_two_queue_ticks(self):
        e = self.started()
        changed = e.w.now()
        self.assertEqual(self.api(e, 'r1', 't1', group('g2', [('new', {'__name__': 'm'})])), [])
        e.run(changed + 100)
        for name in e.names:
            api = [t for t, reason, _ in e.rulers[name].syncs if reason == 'api-change']
            self.assertTrue(api, name)
            self.assertLessEqual(api[0] - changed, 2 * 10.0 + 1.0)
        seen = [t for n in e.names for t, rec in e.rulers[n].rule_evaluations if rec == 'new']
        self.assertTrue(seen)
        self.assertLessEqual(min(seen) - changed, 2 * 10.0 + 60.0 + 2.0)

    def test_an_api_change_to_an_existing_group_is_read_past_the_cache(self):
        e = self.started()
        changed = e.w.now()
        self.api(e, 'r1', 't1', group('g', [('old', {'__name__': 'm'}), ('new', {'__name__': 'm'})]))
        e.run(changed + 100)
        seen = [t for n in e.names for t, rec in e.rulers[n].rule_evaluations if rec == 'new']
        self.assertTrue(seen)
        self.assertLessEqual(min(seen) - changed, 2 * 10.0 + 60.0 + 2.0)

    def test_an_api_sync_leaves_other_tenants_groups_running(self):
        e = self.started(rulers=('r1',))
        before = e.rulers['r1'].groups[('t2', 'ns', 'h')]
        changed = e.w.now()
        self.api(e, 'r1', 't1', group('g', [('old', {'__name__': 'm'}), ('new', {'__name__': 'm'})]))
        e.run(changed + 60)
        r = e.rulers['r1']
        self.assertIs(r.groups[('t2', 'ns', 'h')], before)
        _, _, groups = [s for s in r.syncs if s[1] == 'api-change'][0]
        self.assertEqual(set(groups), {('t1', 'ns', 'g')})

    def test_with_sync_on_changes_off_an_api_change_waits_for_the_poll(self):
        e = self.started(rulers=('r1',), cache=False, sync_rules_on_changes=False)
        changed = e.w.now()
        self.api(e, 'r1', 't1', group('g2', [('new', {'__name__': 'm'})]))
        e.run(changed + 100)
        r = e.rulers['r1']
        self.assertEqual([s for s in r.syncs if s[1] == 'api-change'], [])
        self.assertFalse([t for t, rec in r.rule_evaluations if rec == 'new'])


    def test_a_tenants_first_group_set_through_the_api_drops_out_while_the_tenants_listing_is_cached(self):
        """#17592 (observed on 3.2.1): the tenants listing is cached, so the periodic sync after a new
        tenant's first group drops it ("~567 s against a 600 s TTL"). The API sync lists that tenant past
        the cache and starts the group; the next periodic sync drops it exactly when its tenants listing
        was stored before the change, which with one jittered poll per ruler means a poll shorter than
        the TTL. Seeds within 5 s of the boundary are skipped."""
        checked = {True: 0, False: 0}
        for seed in range(1, 9):
            e = REnv(rulers=('r1',), cache=True, seed=seed)
            e.put_group('t1', group('g', [('old', {'__name__': 'm'})]))
            e.run(40)
            e.start_rulers()
            e.run(100)
            r = e.rulers['r1']
            listed = r.syncs[0][0]
            changed = e.w.now()
            self.api(e, 'r1', 't3', group('first', [('new', {'__name__': 'm'})]))
            e.run(changed + 60)
            self.assertIn(('t3', 'ns', 'first'), r.groups, seed)
            e.run(listed + 1300)
            periodic = [groups for t, reason, groups in r.syncs if reason == 'periodic' and t > changed]
            stale = r.poll + (r.run_started - listed) < 600.0
            if abs(r.poll + (r.run_started - listed) - 600.0) < 5.0:
                continue
            checked[stale] += 1
            self.assertEqual(('t3', 'ns', 'first') not in periodic[0], stale, seed)
        self.assertTrue(checked[True] and checked[False], checked)


class Handover(unittest.TestCase):
    def test_a_new_ruler_takes_its_groups_from_the_running_one(self):
        e = REnv(rulers=('r1',))
        for i in range(12):
            e.put_group('t1', group('g%02d' % i, [('rec:%d' % i, {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(200)
        self.assertEqual(len({k[:3] for k in e.evaluations('r1')}), 12)
        e.names.append('r2')
        e.rulers['r2'] = Ruler(e.w.node('r2'), 'consul', 's3-rules', 's3')
        e.run(400)
        late = {n: {k[:3] for k in e.rulers[n].evaluations if k[3] > 330} for n in ('r1', 'r2')}
        self.assertTrue(late['r2'])
        self.assertEqual(late['r1'] & late['r2'], set())
        self.assertEqual(len(late['r1'] | late['r2']), 12)

    def test_a_joining_ruler_takes_no_groups_from_a_running_one(self):
        e = REnv(rulers=('r1',))
        for i in range(12):
            e.put_group('t1', group('g%02d' % i, [('rec:%d' % i, {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(100)
        rj = e.w.node('rj')  # a ruler stuck in its initial sync: JOINING, heartbeating
        Lifecycler(rj, ConsensusClient(rj, 'consul'), 'ruler', 'rj', num_tokens=128, register_state=JOINING,
                   auto_forget_periods=2)
        e.run(100 + 1.1 * 600 + 60)
        r1 = e.rulers['r1']
        self.assertEqual(r1.ring.ring.desc['ingesters']['rj']['state'], JOINING)
        periodic = [groups for _, reason, groups in r1.syncs if reason == 'periodic']
        self.assertTrue(periodic)
        self.assertEqual(len(periodic[-1]), 12)  # RuleEvalRingOp walks past JOINING instances
    def test_a_lost_rulers_groups_run_nowhere_until_a_periodic_sync_after_it_is_forgotten(self):
        e = REnv(rulers=('r1', 'r2'))
        for i in range(12):
            e.put_group('t1', group('g%02d' % i, [('rec:%d' % i, {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        e.run(300)
        r2_groups = {(t, ns, g) for t, ns, g, _ in e.evaluations('r2')}
        self.assertTrue(r2_groups)
        crashed = e.w.now()
        e.w.crash('r2')
        e.run(crashed + 2 * 60 + 1.1 * 600 + 60)
        r1 = e.rulers['r1']
        took = [ts for tn, ns, g, ts in r1.evaluations if (tn, ns, g) in r2_groups]
        self.assertTrue(took)
        # r2 turns unhealthy 60 s after its last heartbeat: r1 syncs on the ring change, but the lookups
        # for r2's groups find only r2 and fail; forgetting r2 (2 x 60 s) changes no healthy member, so
        # the groups wait for r1's next periodic sync
        forgotten = crashed + 2 * 60 - 15
        handover = [(t, reason) for t, reason, groups in r1.syncs if r2_groups & set(groups)]
        self.assertEqual(handover[0][1], 'periodic')
        self.assertGreaterEqual(handover[0][0], forgotten)
        self.assertTrue(any(reason == 'ring-change' and t < handover[0][0] for t, reason, _ in r1.syncs))
        self.assertLessEqual(min(took) - handover[0][0], 60.0)
        self.assertGreater(e.metric_total('cortex_ruler_ring_check_errors_total'), 0)


class Parameters(unittest.TestCase):
    def test_unknown_parameters_are_refused(self):
        e = REnv()
        with self.assertRaises(TypeError):
            Ruler(e.w.node('r9'), 'consul', 's3-rules', 's3', poll=1)

    def test_defaults_are_mimirs(self):
        d = rulermod.DEFAULTS
        self.assertEqual((d['evaluation_interval'], d['poll_interval'], d['evaluation_delay']), (60.0, 600.0, 60.0))
        self.assertEqual((d['num_tokens'], d['heartbeat_period'], d['heartbeat_timeout'], d['auto_forget_periods']),
                         (128, 15.0, 60.0, 2))
        self.assertEqual(d['rule_storage_cache_client']['timeout'], 0.5)



class TenantShardTest(unittest.TestCase):
    def test_a_group_is_evaluated_once_within_the_tenants_ruler_shard(self):
        limits = FixedLimits({'ruler_tenant_shard_size': 0, 'ingestion_tenant_shard_size': 0, 'ingestion_rate': 1,
                              'ingestion_burst_size': 1, 'store_gateway_tenant_shard_size': 0},
                             t1={'ruler_tenant_shard_size': 2, 'ingestion_tenant_shard_size': 3})
        e = REnv(rulers=('r1', 'r2', 'r3', 'r4'), overrides=limits, querier={'ingesters_lookback': 10.0})
        read = set()
        for name in e.ings:
            handler = e.w.nodes[name].handler('ingester_query')

            async def watch(caller, p, name=name, handler=handler):
                read.add((p['tenant'], name))
                return await handler(caller, p)
            e.w.nodes[name].serve('ingester_query', watch)
        e.push_all([e.now_ms()])
        for i in range(20):
            for tenant in ('t1', 't2'):
                e.put_group(tenant, group('g%02d' % i, [('rec:%d' % i, {'__name__': 'm'})]))
        e.run(40)
        e.start_rulers()
        listed = set()
        for name, r in e.rulers.items():
            async def list_all(prefix, name=name, inner=r.store.list_all):
                listed.add((name, prefix))
                return await inner(prefix)
            r.store.list_all = list_all
        e.run(400)
        by = {n: {g for t, _, g, _ in e.evaluations(n) if t == 't1'} for n in e.names}
        shard = e.rulers['r1'].ring.ring.shuffle_shard('t1', 2).names()
        self.assertEqual(sorted(n for n in by if by[n]), shard)
        self.assertEqual(sorted(g for gs in by.values() for g in gs), ['g%02d' % i for i in range(20)])
        self.assertEqual(len({n for n in e.names for t, *_ in e.evaluations(n) if t == 't2'}), 4)
        # the ruler writes as a distributor with no rate limit, and to the tenant's shard of the ingesters
        self.assertEqual(sum(sum(r.distributor.discarded('t1').values()) for r in e.rulers.values()), 0)
        written = [n for n, i in sorted(e.ings.items()) if 't1' in i.tsdbs
                   and any('rec:' in k for k in i.tsdbs['t1'].series)]
        ingesters = e.viewer.ring.shuffle_shard('t1', 3).names()
        self.assertEqual(written, ingesters)
        self.assertEqual(sorted(n for t, n in read if t == 't1'), ingesters)  # and reads from it
        self.assertEqual(sorted(n for n, prefix in listed if prefix == 'rules/t1/'), shard)  # the others do not list them


if __name__ == '__main__':
    unittest.main()
