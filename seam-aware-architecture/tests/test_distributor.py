"""The distributor's write path, Cortex 1.0's semantics (April 2020) at Mimir 3.2.7's defaults.

Read from Cortex v1.0.0 (`pkg/distributor/distributor.go` Push and validateSeries,
`pkg/util/validation/validate.go`, `limits.go`, `ingestion_rate_strategy.go`, `pkg/ring/batch.go`,
`replication_strategy.go`) and Mimir 3.2.7's configuration descriptor:
- each series is validated; an invalid one is dropped and its error kept, and the push answers that
  error (400) once the valid series are written; a sample more than the creation grace period (10 min)
  ahead of the distributor's clock is invalid;
- the tenant's samples are then rate limited by a token bucket local to this distributor (Cortex 1.0's
  default `local` strategy) at Mimir's defaults, 10,000 samples/s with a burst of 200,000; past it the
  whole push is refused with 429 and nothing is written;
- each series goes to the three ingesters owning its token in the ring; the ring drops unhealthy owners
  and refuses the whole push (500) when fewer than a quorum of two are left;
- the push returns once every series has two successes, or as soon as one series has more failures than
  its owners allow; every ingester write runs on with its own 2 s remote timeout, whatever the push has
  answered.

Run: python3 -m unittest discover -s tests -p test_distributor.py
"""
import json
import unittest

import model_path  # noqa: F401
from tally.components.distributor import DEFAULTS, Distributor
from tally.components.ingester import Ingester
from tally.media.kv import ConsensusClient, ConsensusServer
from tally.media.overrides import ConfigMap, Overrides, RuntimeConfig
from tally.media.ring import WRITE, RingClient
from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable
from tally.rt.sim import World
from tally.series import http_status, series_token

INGESTERS = ['ing1', 'ing2', 'ing3', 'ing4', 'ing5']


def entry(i, n=1, t=0):
    return {'labels': [['__name__', 'm'], ['instance', 'i%d' % i], ['pod', 'tally-bcdfg']], 'n': n, 't': t}


class Env:
    def __init__(self, seed=1, latency=None, ingester_cores=None, **params):
        self.w = World(seed=seed)
        self.w.writeback(phase=0.0)
        extra = latency or {}
        self.w.net.latency(lambda rng, src, dst: extra.get(dst, extra.get(src, 0.001)))
        ConsensusServer(self.w.node('consul'))
        self.w.run(until=12.0)
        self.ings = {}
        for name in INGESTERS:
            if ingester_cores and name in ingester_cores:
                self.w.configure_cpu(name, ingester_cores[name])
            self.ings[name] = Ingester(self.w.node(name), kv='consul')
        self.viewer_rt = self.w.node('viewer')
        self.viewer = RingClient(self.viewer_rt, ConsensusClient(self.viewer_rt, 'consul'), 'collectors/ring')
        self.dist = Distributor(self.w.node('dist'), kv='consul', **params)
        self.client = self.w.node('client')
        self.answers = []
        self.w.run(until=30.0)  # every ingester is ACTIVE, the distributor has seen the ring

    def push(self, series, tenant='t1', at=None):
        async def go():
            start = self.client.monotonic()
            try:
                await self.client.rpc('dist', 'push', {'tenant': tenant, 'series': series}, 30.0)
                status = 200
            except RpcError as e:
                status = http_status(e)
            except (RpcTimeout, RpcUnavailable):
                status = 'down'
            self.answers.append((status, self.client.monotonic() - start))
        if at is None:
            self.client.spawn(go(), 'push')
        else:
            async def later():
                await self.client.sleep(at - self.client.monotonic())
                await go()
            self.client.spawn(later(), 'push')

    def now_ms(self):
        return int(self.client.wall() * 1000)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def owners(self, e, tenant='t1'):
        token = series_token(tenant, e['labels'])
        return sorted(i['addr'] for i in self.viewer.ring._find(token, WRITE))

    def holders(self, e, tenant='t1'):
        key = json.dumps(e['labels'], separators=(',', ':'))
        return sorted(name for name, ing in self.ings.items()
                      if tenant in ing.tsdbs and key in ing.tsdbs[tenant].series)


class DistributorTest(unittest.TestCase):
    def test_defaults_are_mimirs(self):
        self.assertEqual(DEFAULTS['ingestion_rate'], 10_000)
        self.assertEqual(DEFAULTS['ingestion_burst_size'], 200_000)
        self.assertEqual(DEFAULTS['remote_timeout'], 2.0)
        self.assertEqual(DEFAULTS['creation_grace_period'], 600.0)

    def test_each_series_goes_to_its_three_ring_owners(self):
        e = Env()
        series = [entry(i, t=e.now_ms()) for i in range(40)]
        e.push(series)
        e.run(32)
        self.assertEqual(e.answers[0][0], 200)
        for s in series:
            self.assertEqual(len(e.owners(s)), 3)
            self.assertEqual(e.holders(s), e.owners(s))
        self.assertEqual(len({tuple(e.owners(s)) for s in series}) > 3, True)  # spread over the ring

    def test_a_push_succeeds_with_one_owner_down(self):
        e = Env()
        e.w.crash('ing2')
        series = [entry(i, t=e.now_ms()) for i in range(40)]
        e.push(series)
        e.run(35)
        self.assertEqual(e.answers[0][0], 200)
        for s in series:
            self.assertEqual(e.holders(s), [o for o in e.owners(s) if o != 'ing2'])

    def test_a_series_with_two_owners_down_fails_and_the_rest_succeed(self):
        e = Env()
        e.w.crash('ing2')
        e.w.crash('ing4')  # both still healthy in the ring: their heartbeats are under a minute old
        series = [entry(i, t=e.now_ms()) for i in range(40)]
        e.push(series)
        e.run(35)
        self.assertEqual(e.answers[0][0], 500)
        doomed = [s for s in series if {'ing2', 'ing4'} <= set(e.owners(s))]
        self.assertTrue(doomed)
        for s in series:
            self.assertEqual(e.holders(s), [o for o in e.owners(s) if o not in ('ing2', 'ing4')])

    def test_a_push_whose_series_lacks_a_quorum_of_healthy_owners_is_refused_before_any_write(self):
        e = Env()
        e.w.crash('ing2')
        e.w.crash('ing4')
        e.run(30 + 61 + 15)  # both past the heartbeat timeout in the distributor's view of the ring
        series = [entry(i, t=e.now_ms()) for i in range(40)]
        e.push(series)
        e.run(e.w.now() + 5)
        self.assertEqual(e.answers[0][0], 500)
        self.assertEqual([s for s in series if e.holders(s)], [])

    def test_the_request_returns_at_quorum_and_the_third_write_completes_after(self):
        e = Env(latency={'ing3': 0.5})  # each way: a write to ing3 takes a second
        series = [entry(i, t=e.now_ms()) for i in range(40)]
        e.push(series)
        e.run(30.2)
        self.assertEqual(e.answers[0][0], 200)
        self.assertLess(e.answers[0][1], 0.2)
        late = [s for s in series if 'ing3' in e.owners(s)]
        self.assertTrue(late)
        self.assertTrue(all('ing3' not in e.holders(s) for s in late))
        e.run(32)
        self.assertTrue(all('ing3' in e.holders(s) for s in late))

    def test_an_owner_slower_than_the_remote_timeout_counts_as_failed(self):
        e = Env(latency={'ing3': 1.5})  # three seconds a write, past the 2 s remote timeout
        e.w.crash('ing2')
        series = [entry(i, t=e.now_ms()) for i in range(40)]
        e.push(series)
        e.run(40)
        status, took = e.answers[0]
        self.assertEqual(status, 500)
        self.assertGreaterEqual(took, 2.0)
        self.assertLess(took, 2.1)

    def test_the_local_rate_limit_refuses_with_429_past_the_burst(self):
        e = Env(ingestion_rate=100, ingestion_burst_size=1000)
        t = e.now_ms()
        e.push([entry(0, n=1000, t=t)], at=30.0)
        e.push([entry(1, n=50, t=t)], at=30.01)  # one token back after 10 ms
        e.push([entry(2, n=50, t=t)], at=30.6)   # 59 tokens back
        e.push([entry(3, n=50, t=t)], tenant='t2', at=30.6)  # a tenant has its own bucket
        e.run(35)
        self.assertEqual([a[0] for a in e.answers], [200, 429, 200, 200])
        self.assertEqual(e.holders(entry(1)), [])
        self.assertEqual(e.dist.discarded('t1'), {'rate_limited': 50})

    def test_samples_too_far_in_the_future_are_rejected(self):
        e = Env()
        now = e.now_ms()
        good, ahead, too_new = entry(0, t=now), entry(1, t=now + 590_000), entry(2, t=now + 610_000)
        e.push([good, too_new, ahead])
        e.run(32)
        self.assertEqual(e.answers[0][0], 400)
        self.assertEqual(len(e.holders(good)), 3)
        self.assertEqual(len(e.holders(ahead)), 3)
        self.assertEqual(e.holders(too_new), [])
        self.assertEqual(e.dist.discarded('t1'), {'too_far_in_future': 1})

    def test_a_push_with_only_invalid_series_is_answered_400_without_using_the_rate_limit(self):
        e = Env(ingestion_rate=100, ingestion_burst_size=10)
        now = e.now_ms()
        e.push([entry(0, n=10, t=now + 3_600_000)], at=30.0)
        e.push([entry(1, n=10, t=now)], at=30.001)
        e.run(32)
        self.assertEqual([a[0] for a in e.answers], [400, 200])

    def test_the_distributor_charges_cpu_per_sample(self):
        e = Env(ingester_cores={name: 100 for name in INGESTERS})
        e.w.configure_cpu('dist', 1)
        e.push([entry(0, n=25_000, t=e.now_ms())])
        e.run(33)
        status, took = e.answers[0]
        self.assertEqual(status, 200)
        # Mimir's capacity planning: the distributor's 1 s (1 core per 25,000 samples/s), then the owners'
        # 1.25 s in parallel (1 core per 300,000 series at a 15 s scrape, 50 microseconds a sample)
        self.assertGreaterEqual(took, 2.25)
        self.assertLess(took, 2.3)


    def test_the_rate_limit_takes_only_the_valid_samples(self):
        e = Env(ingestion_rate=100, ingestion_burst_size=1000)
        now = e.now_ms()
        e.push([entry(0, n=600, t=now), entry(1, n=500, t=now + 3_600_000)])
        e.run(32)
        self.assertEqual(e.answers[0][0], 400)  # the valid 600 fit the burst; the invalid 500 are reported
        self.assertEqual(len(e.holders(entry(0))), 3)


class Cluster:
    """Five ingesters and some distributors that share every tenant's limits: the global strategy over their own ring,
    and the limits from one ConfigMap. A distributor starts at its own time, with its own timers."""

    LIMITS = {'ingestion_rate': 300, 'ingestion_burst_size': 100, 'ingestion_tenant_shard_size': 0}

    def __init__(self, starts, seed=1, strategy='global', tenants=None, **params):
        self.w = World(seed=seed)
        self.w.writeback(phase=0.0)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        self.cm = ConfigMap(self.w, 'overrides', {'overrides': tenants or {}})
        self.w.run(until=12.0)
        self.ings = {name: Ingester(self.w.node(name), kv='consul') for name in INGESTERS}
        self.dist, self.client = {}, self.w.node('client')
        self.accepted, self.answers = {}, []
        for i, at in enumerate(starts):
            self._start('d%d' % i, at, strategy, params)

    def _start(self, name, at, strategy, params):
        rt = self.w.node(name)
        self.cm.mount(name)

        async def main():
            await rt.sleep(at - rt.monotonic())
            config = RuntimeConfig(rt)
            await config.start()
            self.dist[name] = Distributor(rt, 'consul', overrides=Overrides(config, self.LIMITS),
                                          ingestion_rate_strategy=strategy, **params)
        rt.spawn(main(), 'main')

    async def send(self, dist, n, series=0, tenant='t1'):
        try:
            await self.client.rpc(dist, 'push', {'tenant': tenant, 'series': [
                entry(series, n=n, t=int(self.client.wall() * 1000))]}, 30.0)
            status = 200
        except RpcError as e:
            status = http_status(e)
        except (RpcTimeout, RpcUnavailable):
            status = 'down'
        self.answers.append((self.client.monotonic(), dist, status))
        if status == 200:
            self.accepted.setdefault(dist, []).append((self.client.monotonic(), n))

    def offer(self, dist, start, end, n=5, every=0.01, tenant='t1'):
        """`n` samples every `every` seconds, far above any limit here."""
        async def loop():
            await self.client.sleep(start - self.client.monotonic())
            while self.client.monotonic() < end:
                await self.send(dist, n, tenant=tenant)
                await self.client.sleep(every)
        self.client.spawn(loop(), 'offer')

    def rate(self, dist, start, end):
        return sum(n for t, n in self.accepted.get(dist, []) if start <= t < end) / (end - start)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors


class GlobalLimitTest(unittest.TestCase):
    """Mimir 3.2.7's newGlobalRateStrategyWithBurstFactor over dskit's RateLimiter: a tenant's rate divided by the
    ACTIVE distributors this one saw healthy at its last heartbeat, reread per tenant every 10 s."""

    def test_the_global_rate_is_divided_by_the_healthy_distributors(self):
        c = Cluster([20.0, 21.0, 22.0])
        for d in ('d0', 'd1', 'd2'):
            c.offer(d, 70.0, 100.0)
        c.run(100)
        for d in ('d0', 'd1', 'd2'):
            self.assertAlmostEqual(c.rate(d, 75, 100), 100, delta=3)

    def test_a_new_distributor_admits_the_whole_rate_until_it_has_counted_and_reread(self):
        # started at 80 beside two others; it counts at its first heartbeat, 15 s after it registers, and the
        # tenant's bucket, made at the first push, takes the count at its next reread, 10 s apart
        c = Cluster([20.0, 21.0, 80.0])
        c.offer('d2', 82.0, 130.0)
        c.run(130)
        self.assertAlmostEqual(c.rate('d2', 84, 95), 300, delta=6)
        self.assertAlmostEqual(c.rate('d2', 103, 130), 100, delta=3)
        self.assertEqual(c.dist['d2'].limit('t1'), 100)

    def test_the_rest_keep_the_old_share_while_a_crashed_distributor_still_counts(self):
        # its heartbeat stays healthy for a minute after its last beat, then the others count at theirs
        c = Cluster([20.0, 21.0, 22.0])
        c.offer('d0', 60.0, 200.0)

        async def crash():
            await c.client.sleep(100.0 - c.client.monotonic())
            c.w.crash('d2')
        c.client.spawn(crash(), 'crash')
        c.run(200)
        self.assertAlmostEqual(c.rate('d0', 100, 140), 100, delta=3)
        self.assertAlmostEqual(c.rate('d0', 188, 200), 150, delta=6)  # 60 + 15 + 10 s at the latest

    def test_a_distributor_that_stops_leaves_its_ring_and_the_rest_take_over_its_share_at_once(self):
        c = Cluster([20.0, 21.0, 22.0])
        c.offer('d0', 60.0, 160.0)
        c.w.run(until=100)
        c.dist['d2'].rt.spawn(c.dist['d2'].stop(), 'stop')
        c.run(160)
        self.assertAlmostEqual(c.rate('d0', 126, 160), 150, delta=5)  # a heartbeat (15 s) and a reread (10 s) later

    def test_burst_is_not_divided(self):
        c = Cluster([20.0, 21.0, 22.0])

        async def go():
            await c.client.sleep(70.0 - c.client.monotonic())
            for d in ('d0', 'd1', 'd2'):
                await c.send(d, 100)  # a whole burst at each: three times the tenant's burst in all
                await c.send(d, 101)
        c.client.spawn(go(), 'go')
        c.run(80)
        self.assertEqual([s for _, _, s in c.answers], [200, 429] * 3)

    def test_a_distributor_refuses_pushes_until_it_is_active_in_its_ring(self):
        c = Cluster([20.0], heartbeat_period=15.0)
        c.w.net.latency(lambda rng, src, dst: 0.3 if 'consul' in (src, dst) else 0.001)
        for at in (20.2, 25.0):
            async def go(at=at):
                await c.client.sleep(at - c.client.monotonic())
                await c.send('d0', 1)
            c.client.spawn(go(), 'go')
        c.run(30)
        self.assertEqual([s for _, _, s in c.answers], [503, 200])

    def test_a_distributor_inside_another_component_has_no_rate_limit_and_joins_no_ring(self):
        c = Cluster([20.0, 21.0], strategy='infinite')
        c.offer('d0', 70.0, 80.0, n=50)
        c.run(80)
        self.assertNotIn(429, {s for _, _, s in c.answers})
        self.assertGreater(c.rate('d0', 71, 80), 1000)
        self.assertIsNone(c.dist['d0'].lifecycler)

    def test_an_unknown_strategy_is_refused(self):
        with self.assertRaises(ValueError):
            Distributor(World(seed=1).node('d'), 'consul', ingestion_rate_strategy='golbal')


class OverridesTest(unittest.TestCase):
    def test_a_changed_rate_applies_at_the_tenants_reread_after_the_reload(self):
        c = Cluster([20.0], tenants={'t1': {'ingestion_rate': 100}})
        c.offer('d0', 64.0, 330.0, every=0.02)  # the bucket rereads at 64, 74, ...; the file is reread at 20, 30, ...

        async def change():
            await c.client.sleep(100.0 - c.client.monotonic())
            c.cm.publish({'overrides': {'t1': {'ingestion_rate': 200}}})
        c.client.spawn(change(), 'change')
        applied, reread = None, None
        for t in range(100, 330):
            c.w.run(until=t)
            if applied is None and c.dist['d0'].overrides.get('t1', 'ingestion_rate') == 200:
                applied = t
            if reread is None and c.dist['d0'].buckets['t1'].rate == 200:
                reread = t
        self.assertLessEqual(applied, 201)           # up to 90 s to the pod and 10 s to the reload
        self.assertIn(reread - applied, (3, 4, 5))   # and here 4 of at most 10 s to the tenant's bucket
        self.assertAlmostEqual(c.rate('d0', reread + 2, 320), 200, delta=5)

    def test_a_reread_keeps_what_the_bucket_earned_since_the_last_push(self):
        c = Cluster([20.0])

        async def go():
            for at in (60.0, 72.0):  # the second push finds the last reread 12 s old, and 12 s of refill
                await c.client.sleep(at - c.client.monotonic())
                await c.send('d0', 100)
        c.client.spawn(go(), 'go')
        c.run(80)
        self.assertEqual([s for _, _, s in c.answers], [200, 200])

    def test_a_raised_burst_adds_room_and_no_tokens(self):
        c = Cluster([20.0])
        d = {}

        async def go():
            await c.client.sleep(60.0 - c.client.monotonic())
            await c.send('d0', 100)
            b = d['b'] = c.dist['d0'].buckets['t1']
            b.set(c.dist['d0'].rt.monotonic(), 300, 1000)
        c.client.spawn(go(), 'go')
        c.run(61)
        self.assertLess(d['b'].tokens, 5)
        self.assertTrue(d['b'].allow(c.dist['d0'].rt.monotonic() + 4, 1000))

    def test_a_tenants_series_go_only_to_its_shard(self):
        c = Cluster([20.0], tenants={'t1': {'ingestion_tenant_shard_size': 3}})

        async def go():
            await c.client.sleep(60.0 - c.client.monotonic())
            for tenant in ('t1', 't2'):
                for i in range(40):
                    await c.send('d0', 1, series=i, tenant=tenant)
        c.client.spawn(go(), 'go')
        c.run(70)
        self.assertEqual({s for _, _, s in c.answers}, {200})
        holders = {t: sorted(n for n, i in c.ings.items() if t in i.tsdbs) for t in ('t1', 't2')}
        self.assertEqual(holders['t1'], c.dist['d0'].ring.ring.shuffle_shard('t1', 3).names())
        self.assertEqual(holders['t2'], INGESTERS)

    def test_two_distributors_write_one_tenant_to_different_shards_until_both_have_reloaded(self):
        c = Cluster([20.0, 24.0], tenants={'t1': {'ingestion_tenant_shard_size': 3}})
        c.w.run(until=60)
        c.cm.publish({'overrides': {'t1': {'ingestion_tenant_shard_size': 4}}})
        apart, sizes = 0, []
        for t in range(61, 170):
            c.w.run(until=t)
            now = [len(c.dist[d].shard('t1').names()) for d in ('d0', 'd1')]
            sizes.append(tuple(now))
            apart += now[0] != now[1]
        self.assertEqual((sizes[0], sizes[-1]), ((3, 3), (4, 4)))
        self.assertGreater(apart, 0)
        for d in ('d0', 'd1'):  # growing a shard keeps its members, so the wider shard holds the older one
            ring = c.dist[d].ring.ring
            self.assertLess(set(ring.shuffle_shard('t1', 3).names()), set(ring.shuffle_shard('t1', 4).names()))


if __name__ == '__main__':
    unittest.main()
