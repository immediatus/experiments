"""The ingester as a consumer of its partition, as Mimir 3.2.7 runs it under ingest storage.

Read from Mimir's `pkg/storage/ingest/reader.go` (the startup lag loop, the partition committer, the strong-read
wait), `partition_offset_reader.go` (the last produced offset poll), `pkg/ingester/ingester.go` (`starting`),
`ingester_tsdb.go` (`NotifyPreCommit`), `ingester_query.go` (`enforceReadConsistency`), `limiter.go` (the partition
strategy), `user_tsdb.go` (`blocksToDelete`) and the jsonnet's `ingest-storage.libsonnet`:
- an ingester reads its partition from the last committed offset; it is not ready (queries answer 503) until it
  consumed up to a last produced offset fetched no more than the maximum lag (15 s) earlier, then it tries for
  the target lag (2 s) for at most twice the maximum;
- before each offset commit every tenant's WAL is fsynced, so a commit never passes records a host crash can take;
- a tenant's local series limit is its global limit over the active partitions of its write shard;
- a strong read waits until the partition is consumed up to the offset the request carries, or without one up to
  the last produced offset of the next poll, for at most 20 s, then fails;
- with three zones the jsonnet turns shipping off in zone c; a non-shipping ingester deletes a block once its
  creation is 13 h old;
- an ingester that consumes refuses pushes (the push method is disabled).

Run: python3 -m unittest discover -s tests -p test_ingester_ingest.py
"""
import unittest
from unittest import mock

import model_path  # noqa: F401
from tally.components.ingester import Ingester
from tally.media.kv import ConsensusClient, ConsensusServer
from tally.media.log import Consumer, LogBroker, Producer
from tally.media.overrides import Overrides
from tally.media.partition_ring import ACTIVE, PENDING, PartitionRing, spread_minimizing_tokens
from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable
from tally.rt.sim import World
from tally.series import HttpError, http_status
from test_ingester import Env as PushEnv
from test_ingester import H

BROKERS = ('b0', 'b1', 'b2')
ASSIGNMENT = {p: ['b0', 'b1', 'b2'] for p in range(4)}
LEADERS = {p: 'b0' for p in range(4)}
NAME = 'ingester-zone-a-0'
LIMITS = {'max_global_series_per_user': 300, 'ingestion_tenant_shard_size': 0,
          'ingestion_partitions_tenant_shard_size': 0, 'ingestion_partitions_tenant_write_shard_size': 0}


def entry(i, n=1, t=0):
    return {'labels': [['__name__', 'm'], ['instance', 'i%d' % i], ['job', 'tally']], 'n': n, 't': t}


def ring_of(states):
    return PartitionRing({'partitions': {str(p): {'id': p, 'tokens': spread_minimizing_tokens(p), 'state': s,
                                                  'state_timestamp': 0} for p, s in states.items()},
                          'owners': {}})


class Fixed:
    def __init__(self, ring):
        self._ring = ring

    def ring(self):
        return self._ring


class Env:
    def __init__(self, seed=1, cores=None, commit_interval=5.0, limits=None, ring=None, **params):
        self.w = World(seed=seed)
        self.w.writeback(phase=0.0)  # Linux and ext4 defaults: names reach the journal within 5 s, data 30 s later
        self.w.net.latency(lambda rng, src, dst: 0.001)
        self.brokers = {b: LogBroker(self.w.node(b), ASSIGNMENT) for b in BROKERS}
        self.writer = self.w.node('writer')
        self.producer = Producer(self.writer, LEADERS)
        self.client = self.w.node('client')
        if cores is not None:
            self.w.configure_cpu(NAME, cores)
        self.commit_interval = commit_interval
        self.limits, self.ring, self.params = limits, ring, params
        self.ing = None
        self.offsets = []
        self.answers = []

    def start(self):
        self.w.node(NAME).spawn(self._main(self.w.nodes[NAME]), 'main')

    async def _main(self, rt):
        consumer = Consumer(rt, LEADERS, NAME, 0, commit_interval=self.commit_interval)
        extra = {}
        if self.limits is not None:
            extra = {'overrides': Overrides(None, self.limits), 'partitions': Fixed(self.ring)}
        self.ing = Ingester(rt, consumer=consumer, **extra, **self.params)

    def restart(self):
        self.w.restart(NAME, self._main)
        self.w.run(until=self.w.now() + 0.001)

    def produce(self, values, at):
        async def one(v):
            self.offsets.append(await self.producer.produce(0, v))

        async def run():
            await self.writer.sleep(max(0.0, at - self.writer.monotonic()))
            for task in [self.writer.spawn(one(v), 'produce') for v in values]:
                await task
        self.writer.spawn(run(), 'producer')

    def query(self, at, tenant='t1', timeout=60.0, **extra):
        async def run():
            await self.client.sleep(max(0.0, at - self.client.monotonic()))
            req = dict({'tenant': tenant, 'start': 0, 'end': 10 ** 15, 'matchers': {}}, **extra)
            try:
                out = await self.client.rpc(NAME, 'ingester_query', req, timeout)
                self.answers.append((self.client.monotonic(), 200, len(out['series'])))
            except RpcError as e:
                self.answers.append((self.client.monotonic(), http_status(e), 0))
            except (RpcTimeout, RpcUnavailable):
                self.answers.append((self.client.monotonic(), 'down', 0))
        self.client.spawn(run(), 'query')

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def series(self, tenant='t1'):
        head = self.ing.head(tenant)
        return 0 if head is None else head['series']


def records(first, count, n=1, t=1000):
    return [{'tenant': 't1', 'series': [entry(i, n=n, t=t)]} for i in range(first, first + count)]


class Readiness(unittest.TestCase):
    def test_an_ingester_is_not_ready_until_its_lag_is_under_the_maximum(self):
        # 3,000 records of 200 samples: 30 s of one core at 50 microseconds a sample, while 10 more arrive a second
        e = Env(cores=1)
        e.produce(records(0, 3000, n=200), at=12.0)
        for k in range(60):
            e.produce(records(3000 + 10 * k, 10, n=200), at=14.0 + k)
        e.run(15.0)
        e.start()
        ready = []

        async def watch():
            while e.ing is None or e.ing.state != 'running':
                await e.client.sleep(0.05)
            ready.append(e.client.monotonic())
        e.client.spawn(watch(), 'watch')
        e.query(at=30.0)
        e.run(80.0)
        # the first pass ends near 45 s with a lag of 30 s; the second fetches the last produced offset then and
        # ends 3 s later, under the maximum; the target pass takes a fraction of a second
        self.assertEqual(len(ready), 1)
        self.assertGreater(ready[0], 47.0)
        self.assertLess(ready[0], 52.0)
        self.assertEqual(e.answers[0][1], 503)
        self.assertLessEqual(e.ing.startup_lag, 2.0)   # the target pass ended under the target


class Concurrency(unittest.TestCase):
    """Mimir's parallel pusher (-ingest-storage.kafka.ingestion-concurrency-*): every tenant of a fetch is ingested
    on shards of its own, max(1, min(samples / batch size / target flushes per shard, max)) of them, each series
    hashed to one shard."""

    def consumed_after(self, recs, **params):
        e = Env(cores=4, **params)
        e.produce(recs, at=12.0)
        e.run(12.5)
        e.start()
        done = []

        async def watch():
            while e.ing is None or e.ing.consumed_offset is None or e.ing.consumed_offset < max(e.offsets):
                await e.client.sleep(0.01)
            done.append(e.client.monotonic())
        e.client.spawn(watch(), 'watch')
        e.run(60.0)
        self.last = e
        shards = [m[4] for m in e.w.recorder.metrics if m[2] == 'cortex_ingest_storage_reader_shards_per_push']
        return done[0], shards

    def test_the_tenants_of_a_fetch_are_ingested_side_by_side(self):
        # two tenants of 6,000 samples (stripes of 300 series, one sample each; 0.3 s of a core each): one shard each,
        # on cores of their own
        two = [{'tenant': t, 'series': [entry(i, n=300, t=1000)]} for i in range(20) for t in ('t1', 't2')]
        serial, _ = self.consumed_after(two, ingestion_concurrency_max=0)
        parallel, shards = self.consumed_after(two)
        self.assertAlmostEqual(serial - parallel, 0.3, delta=0.02)
        self.assertEqual(shards, [2])

    def test_a_large_fetch_of_one_tenant_is_spread_over_shards(self):
        # 48,000 samples (2.4 s of a core): 48,000 / 150 / 40 = 8 shards, on four cores
        big = [{'tenant': 't1', 'series': [entry(i, n=300, t=1000)]} for i in range(160)]
        serial, _ = self.consumed_after(big, ingestion_concurrency_max=0)
        parallel, shards = self.consumed_after(big)
        self.assertEqual(shards, [8])
        self.assertGreater(serial - parallel, 2.4 - 0.75)  # at most a quarter of 2.4 s, plus the shards' imbalance
        self.assertEqual(self.consumed_after(big + big)[1], [8])  # 96,000 samples: still the maximum
        # under 12,000 samples a tenant gets one shard, as without concurrency
        small = big[:39]
        self.assertAlmostEqual(self.consumed_after(small, ingestion_concurrency_max=0)[0], self.consumed_after(small)[0],
                               delta=0.001)


    def test_a_server_error_in_one_shard_fails_the_whole_fetch(self):
        two = [{'tenant': t, 'series': [entry(i, n=300, t=1000)]} for i in range(20) for t in ('t1', 't2')]
        original, failed = Ingester._append, []

        async def flaky(ing, db, entries):
            if db.tenant == 't2' and not failed:
                failed.append(ing.rt.monotonic())
                raise HttpError(500, 'injected')
            return await original(ing, db, entries)
        with mock.patch.object(Ingester, '_append', flaky):
            done, _ = self.consumed_after(two)
        server = [m for m in self.last.w.recorder.metrics
                  if m[2] == 'cortex_ingest_storage_reader_requests_failed_total' and m[3].get('cause') == 'server']
        self.assertEqual(len(server), 1)  # t1's shard succeeded, and the fetch failed anyway
        self.assertGreater(done, failed[0] + 0.25)  # consumed only after the retry's backoff
        heads = [self.last.ing.head(t) for t in ('t1', 't2')]
        self.assertEqual([(h['series'], h['samples']) for h in heads], [(6000, 6000)] * 2)  # the retry added none twice


class Commits(unittest.TestCase):
    def test_offsets_are_committed_only_after_the_wal_is_synced(self):
        e = Env()
        e.produce(records(0, 10), at=12.0)
        e.run(12.5)
        e.start()
        e.run(19.0)   # consumed at once, committed at 17.5 after the fsync
        self.assertEqual(e.ing.consumer.committed, 9)
        e.w.crash(NAME, host=True)
        e.restart()
        e.run(30.0)
        self.assertEqual(e.series(), 10)   # the consumer starts at offset 10: nothing is read again
        self.assertEqual(e.ing.state, 'running')   # and with nothing new it is caught up at once

    def test_a_crash_before_the_wal_sync_replays_from_the_committed_offset(self):
        e = Env()
        e.produce(records(0, 10), at=12.0)
        e.run(12.5)
        e.start()
        e.produce(records(10, 5), at=19.0)
        e.run(20.0)   # offsets 10 to 14 consumed and in the page cache, not yet committed (next commit 22.5)
        self.assertEqual((e.ing.consumer.committed, e.series()), (9, 15))
        e.w.crash(NAME, host=True)
        e.restart()
        e.run(30.0)
        self.assertEqual(e.series(), 15)
        self.assertEqual(e.ing.discarded('t1'), {})


class Limits(unittest.TestCase):
    def test_the_series_limit_is_divided_by_the_active_partitions_of_the_shard(self):
        ring = ring_of({0: ACTIVE, 1: ACTIVE, 2: ACTIVE, 3: PENDING})
        e = Env(limits=LIMITS, ring=ring)
        e.start()
        e.produce([{'tenant': 't1', 'series': [entry(i) for i in range(150)]}], at=12.0)
        e.run(15.0)
        self.assertEqual(e.ing.series_limit('t1'), 100)   # 300 over the three active partitions
        self.assertEqual(e.series(), 100)
        self.assertEqual(e.ing.discarded('t1'), {'per_user_series_limit': 50})
        e2 = Env(limits=dict(LIMITS, ingestion_partitions_tenant_shard_size=2), ring=ring)
        e2.start()
        e2.run(13.0)
        self.assertEqual(e2.ing.series_limit('t1'), 150)
        e3 = Env(limits=dict(LIMITS, ingestion_partitions_tenant_shard_size=3,
                             ingestion_partitions_tenant_write_shard_size=1), ring=ring)
        e3.start()
        e3.run(13.0)
        self.assertEqual(e3.ing.series_limit('t1'), 300)   # the write shard, which the distributor writes to


class StrongReads(unittest.TestCase):
    def test_a_strong_read_waits_for_its_offset(self):
        # a record of 40,000 samples takes 2 s of one core to consume
        e = Env(cores=1)
        e.start()
        e.produce(records(0, 1, n=40_000), at=13.0)
        e.query(at=13.1, consistency='strong', offsets={0: 0})
        e.query(at=13.1, consistency='eventual')
        e.run(20.0)
        (t_eventual, s1, n1), (t_strong, s2, n2) = sorted(e.answers)
        self.assertEqual((s1, n1, s2, n2), (200, 0, 200, 1))
        self.assertLess(t_eventual, 13.2)
        self.assertGreater(t_strong, 15.0)

    def test_a_strong_read_never_answers_short_of_its_offset(self):
        e = Env()
        e.start()
        e.produce(records(0, 1), at=13.0)
        e.query(at=14.0, consistency='strong', offsets={0: 5})
        e.run(40.0)
        [(t, status, _)] = e.answers
        self.assertEqual(status, 500)
        self.assertAlmostEqual(t, 34.0, delta=0.01)

    def test_without_offsets_a_strong_read_waits_for_the_last_produced_offset(self):
        e = Env(cores=1)
        e.start()
        e.run(13.0)
        e.produce(records(0, 1, n=40_000), at=13.0)
        e.query(at=13.05, consistency='strong')
        e.run(20.0)
        [(t, status, n)] = e.answers
        self.assertEqual((status, n), (200, 1))
        self.assertGreater(t, 15.0)
        self.assertLess(t, 15.6)

    def test_a_strong_read_for_another_partition_waits_for_the_last_produced_offset(self):
        e = Env(cores=1)
        e.start()
        e.run(13.0)
        e.produce(records(0, 1, n=40_000), at=13.0)
        e.query(at=13.05, consistency='strong', offsets={1: 7})
        e.run(20.0)
        [(t, status, n)] = e.answers
        self.assertEqual((status, n), (200, 1))


class PartitionLifecycle(unittest.TestCase):
    def test_the_partition_is_created_only_after_catch_up_and_the_instance_ring(self):
        # Mimir's starting: the partition reader catches up, the instance ring entry turns ACTIVE, and only then the
        # partition lifecycler starts and creates the partition PENDING; it turns ACTIVE after 10 s of an owner
        e = Env(cores=1, kv='consul', partition_kv='consul', partition_key='ingester-partitions')
        ConsensusServer(e.w.node('consul'))
        e.produce(records(0, 3000, n=200), at=12.0)
        e.run(15.0)
        e.start()
        viewer = e.w.node('viewer')
        kv = ConsensusClient(viewer, 'consul')
        seen, ready = {}, []

        async def watch():
            while True:
                if not ready and e.ing is not None and e.ing.state == 'running':
                    ready.append(viewer.monotonic())
                desc = await kv.get('ingester-partitions')
                part = ((desc or {}).get('partitions') or {}).get('0')
                if part is not None:
                    seen.setdefault(part['state'], viewer.monotonic())
                    seen.setdefault('owners', sorted((desc.get('owners') or {})))
                await viewer.sleep(0.25)
        viewer.spawn(watch(), 'watch')
        e.run(90.0)
        self.assertGreater(ready[0], 45.0)
        self.assertGreater(seen['PENDING'], ready[0])
        self.assertGreaterEqual(seen['ACTIVE'] - seen['PENDING'], 10.0)
        self.assertEqual(seen['owners'], [NAME])


    def test_the_partition_lifecycler_takes_the_delete_delay_of_the_ingester(self):
        # -ingester.partition-ring.delete-inactive-partition-after, which the jsonnet copies from the queriers'
        # -querier.query-ingesters-within (test_media_partition_lifecycle has the deletion itself)
        for given, want in (({}, 13 * 3600.0), ({'delete_inactive_partition_after': 600.0}, 600.0)):
            e = Env(kv='consul', partition_kv='consul', partition_key='ingester-partitions', **given)
            ConsensusServer(e.w.node('consul'))
            e.run(13.0)
            e.start()
            e.run(90.0)
            self.assertEqual(e.ing.partition_lifecycler.delete_inactive_after, want)

    def test_the_partition_waits_for_the_instance_ring(self):
        # the instance ring's store comes up at 40 s (and elects itself 12 s later): no partition before that
        e = Env(kv='consul', partition_kv='consul-p', partition_key='ingester-partitions')
        ConsensusServer(e.w.node('consul-p'))
        e.run(13.0)
        e.start()
        e.run(40.0)
        ConsensusServer(e.w.node('consul'))
        viewer = e.w.node('viewer')
        kv = ConsensusClient(viewer, 'consul-p')
        seen = []

        async def watch():
            while not seen:
                if '0' in (((await kv.get('ingester-partitions')) or {}).get('partitions') or {}):
                    seen.append(viewer.monotonic())
                await viewer.sleep(0.25)
        viewer.spawn(watch(), 'watch')
        e.run(120.0)
        self.assertEqual(e.ing.state, 'running')   # caught up long before
        self.assertGreater(seen[0], 52.0)

    def test_a_shutdown_stops_the_partition_lifecycler(self):
        e = Env(partition_kv='consul-p', partition_key='ingester-partitions')
        ConsensusServer(e.w.node('consul-p'))
        e.run(13.0)
        e.start()
        e.run(30.0)
        e.w.nodes[NAME].spawn(e.ing.shutdown(), 'shutdown')
        e.run(31.0)
        reconciles = [r[0] for r in e.w.recorder.metrics
                      if r[1] == NAME and r[2] == 'partition_ring_lifecycler_reconciles_total']
        e.run(60.0)
        later = [r[0] for r in e.w.recorder.metrics
                 if r[1] == NAME and r[2] == 'partition_ring_lifecycler_reconciles_total']
        self.assertTrue(reconciles)
        self.assertEqual(later, reconciles)


    def test_a_prepared_shutdown_removes_the_owner_and_commits_what_was_consumed(self):
        # Mimir's setPrepareShutdown on a partition ingester: no partition created at the next start, the owner
        # removed at shutdown; the partition reader stops first and commits its last offset
        e = Env(partition_kv='consul-p', partition_key='ingester-partitions')
        ConsensusServer(e.w.node('consul-p'))
        e.produce(records(0, 10), at=12.0)
        e.run(13.0)
        e.start()
        e.run(40.0)
        e.produce(records(10, 3), at=43.2)   # just after the commit tick of 43.1
        out = []

        async def prepare():
            await e.client.sleep(43.4 - e.client.monotonic())
            out.append(await e.client.rpc(NAME, 'ingester_prepare_shutdown', {}, 5.0))
        e.client.spawn(prepare(), 'prepare')
        e.run(43.6)
        e.w.nodes[NAME].spawn(e.ing.shutdown(), 'shutdown')
        e.run(45.0)
        kv = ConsensusClient(e.w.node('viewer'), 'consul-p')
        seen = []

        async def look():
            seen.append(await kv.get('ingester-partitions'))
        e.w.nodes['viewer'].spawn(look(), 'look')
        e.run(46.0)
        self.assertEqual(out, [{}])
        self.assertEqual(seen[0]['owners'], {})
        self.assertEqual(seen[0]['partitions']['0']['state'], ACTIVE)  # still active: ownerless is not inactive
        self.assertEqual(e.ing.consumer.committed, 12)   # before the next commit tick, at 48.1


class Polls(unittest.TestCase):
    def test_the_last_produced_offset_is_polled_on_a_fixed_grid(self):
        # dskit's timer service: a ticker, so a fetch's round trip does not push the next poll later
        e = Env()
        e.start()
        e.run(20.0)
        times = [r[0] for r in e.w.recorder.metrics
                 if r[1] == NAME and r[2] == 'cortex_ingest_storage_reader_last_produced_offset_requests_total']
        gaps = {round(b - a, 9) for a, b in zip(times[-10:], times[-9:])}
        self.assertEqual(gaps, {0.5})


class Push(unittest.TestCase):
    def test_a_consuming_ingester_refuses_pushes(self):
        e = Env()
        e.start()
        e.run(13.0)
        out = []

        async def push():
            try:
                await e.client.rpc(NAME, 'ingester_push', {'tenant': 't1', 'series': [entry(0)]}, 5.0)
                out.append(200)
            except RpcError as err:
                out.append(http_status(err))
        e.client.spawn(push(), 'push')
        e.run(14.0)
        self.assertEqual(out, [501])


class ZoneC(unittest.TestCase):
    def test_zone_c_does_not_ship_blocks(self):
        e = PushEnv(bucket=True, ship=False)
        start = 1000 * 2 * H
        for k in range(16 * 4):  # 16 h of samples, one per 15 min, pushed fast
            e.push('t1', [entry(0, t=start + k * 15 * 60 * 1000)], at=1 + 0.1 * k)
        for k in range(1, 85):  # then one every 10 minutes, so the tenant is never idle
            e.push('t1', [entry(0, t=start + 16 * H + k * 10 * 60 * 1000)], at=10 + 600 * k)
        e.run(300)
        blocks = e.ing.tsdbs['t1'].blocks
        first = sorted(blocks)
        self.assertGreaterEqual(len(first), 6)
        e.run(400)
        self.assertEqual(e.s3._index, {})
        created = {u: blocks[u]['created'] for u in first}
        oldest = min(first, key=lambda u: blocks[u]['min_t'])
        e.run(created[oldest] / 1000 + 13 * 3600 - 70)
        self.assertIn(oldest, e.ing.tsdbs['t1'].blocks)   # not 13 h since its creation yet
        e.run(created[oldest] / 1000 + 13 * 3600 + 70)
        self.assertNotIn(oldest, e.ing.tsdbs['t1'].blocks)
        self.assertEqual(e.s3._index, {})


    def test_zone_c_closes_an_idle_tenant_without_shipping_its_blocks(self):
        # without a shipper "unshipped" does not apply (getOldestUnshippedBlockTime returns 0)
        e = PushEnv(bucket=True, ship=False)
        start = 1000 * 2 * H
        for k in range(4 * 4):  # 4 h of samples, pushed fast; the idle head is cut whole after an hour
            e.push('t1', [entry(0, t=start + k * 15 * 60 * 1000)], at=1 + 0.1 * k)
        e.run(2 * 3600)
        self.assertTrue(e.ing.tsdbs['t1'].blocks)
        e.run(13 * 3600 + 400)
        self.assertNotIn('t1', e.ing.tsdbs)
        self.assertEqual(e.s3._index, {})

if __name__ == '__main__':
    unittest.main()
