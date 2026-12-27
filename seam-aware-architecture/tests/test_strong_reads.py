"""Strong reads through the query-frontend, and partitions in the querier, as Mimir 3.2.7 runs them.

Read from Mimir's `pkg/frontend/querymiddleware/read_consistency.go` and `roundtrip.go`, `pkg/mimir/modules.go`
(`initQueryFrontendTopicOffsetsReaders`), `pkg/storage/ingest/partition_offset_reader_single_cluster.go`,
`pkg/distributor/query.go` (`getIngesterReplicationSetsForQuery`), `distributor.go`
(`queryQuorumConfigForReplicationSets`, `queryIngesterPartitionsRingZoneSorter`) and dskit's
`ring/partition_instance_ring.go` and `replication_set.go`:
- a strong query waits, once and before it is split, for the next poll of the last produced offsets of every
  partition in the frontend's partition ring (all states), and carries them to the ingesters; an eventual query
  carries none and does not wait;
- the querier asks one replication set per partition of the tenant's shard with lookback: the partition's owners
  that are healthy in the ingester ring, one zone at a time (preferred zones first), and needs one zone to answer;
- a partition with no healthy owner fails the query of every tenant whose shard holds it, and no other;
- a frontend outside the gossip cluster sees an empty partition ring and sends no offsets; each ingester then
  waits for its own last produced offset, and the read is still strong.

Run: python3 -m unittest discover -s tests -p test_strong_reads.py
"""
import unittest

import model_path  # noqa: F401
from cairn.components.frontend import Frontend, OffsetsReader
from cairn.components.ingester import Ingester
from cairn.components.querier import Querier
from cairn.components.scheduler import Scheduler
from cairn.media.bucket import BucketServer
from cairn.media.kv import ConsensusClient, ConsensusServer
from cairn.media.log import Consumer, LogBroker, Producer
from cairn.media.overrides import Overrides
from cairn.media.partition_ring import ACTIVE, PENDING, PartitionRing, spread_minimizing_tokens
from cairn.media.ring import ClassicLifecycler
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import World
from cairn.series import http_status

BROKERS = ('b0', 'b1', 'b2')
ASSIGNMENT = {p: ['b0', 'b1', 'b2'] for p in range(4)}
LEADERS = {p: 'b0' for p in range(4)}


def ring_of(states, owners=None):
    # states changed a day before the run began, outside the querier's 13 h lookback
    return PartitionRing({'partitions': {str(p): {'id': p, 'tokens': spread_minimizing_tokens(p), 'state': s,
                                                  'state_timestamp': -86400} for p, s in states.items()},
                          'owners': {o: {'partition': p, 'state': 'OwnerActive', 'updated_timestamp': 0}
                                     for o, p in (owners or {}).items()}})


class Fixed:
    def __init__(self, ring):
        self._ring = ring

    def ring(self):
        return self._ring


def keyed(offsets):
    return {int(p): o for p, o in offsets.items()}


class FrontendEnv:
    """A frontend with an offsets reader, one scheduler and a fake querier that records each job."""

    def __init__(self, ring, leaders=None):
        self.w = World(seed=1)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        self.brokers = {b: LogBroker(self.w.node(b), ASSIGNMENT) for b in BROKERS}
        self.writer = self.w.node('writer')
        self.producer = Producer(self.writer, LEADERS)
        Scheduler(self.w.node('qs1'))
        rt = self.w.node('qf1')
        self.f = Frontend(rt, ['qs1'], offsets=OffsetsReader(rt, leaders or LEADERS, Fixed(ring), poll=0.5))
        self.jobs = []
        self.q = self.w.node('q1')
        self.q.serve('process', self._process)
        for k in range(4):
            self.q.spawn(self._stream(k), 'fake-querier.stream')
        self.c = self.w.node('client')
        self.answers = []

    async def _stream(self, k):
        while True:
            try:
                await self.q.rpc('qs1', 'querier_loop', {'querier': 'q1', 'stream': 'q1/qs1/%d' % k}, 10 ** 9)
            except (RpcError, RpcTimeout, RpcUnavailable):
                await self.q.sleep(0.25)

    async def _process(self, caller, p):
        job = p['job']
        self.jobs.append((self.q.monotonic(), job['request']))
        out = {'query_id': job['query_id'], 'code': 200, 'result': {'series': []}}
        await self.q.rpc(job['frontend'], 'query_result', out, 5.0)
        return {}

    def produce(self, partition, count, at):
        async def run():
            await self.writer.sleep(max(0.0, at - self.writer.monotonic()))
            for _ in range(count):
                await self.producer.produce(partition, {'tenant': 't1', 'series': []}, unlinger=True)
        self.writer.spawn(run(), 'producer')

    def query(self, at, **extra):
        async def go():
            await self.c.sleep(max(0.0, at - self.c.monotonic()))
            req = dict({'tenant': 't1', 'matchers': {}, 'start': 0, 'end': 1000}, **extra)
            try:
                await self.c.rpc('qf1', 'query', req, 60.0)
                self.answers.append((self.c.monotonic(), 200))
            except RpcError as e:
                self.answers.append((self.c.monotonic(), http_status(e)))
        self.c.spawn(go(), 'client.query')

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors


class Frontends(unittest.TestCase):
    def test_a_strong_query_carries_the_offsets_of_the_next_poll(self):
        e = FrontendEnv(ring_of({0: ACTIVE, 1: ACTIVE, 2: PENDING}))
        e.produce(0, 3, at=3.0)
        e.produce(1, 1, at=3.0)
        e.produce(0, 1, at=5.02)   # after the poll that started at 5.0
        e.query(at=5.1, consistency='strong')
        e.run(10.0)
        [(t, request)] = e.jobs
        self.assertEqual(request['consistency'], 'strong')
        self.assertEqual(keyed(request['offsets']), {0: 3, 1: 0, 2: -1})   # every partition of the ring, any state
        self.assertGreater(t, 5.5)
        self.assertLess(t, 5.6)

    def test_an_eventual_query_carries_no_offsets(self):
        e = FrontendEnv(ring_of({0: ACTIVE}))
        e.query(at=5.1)
        e.query(at=5.1, consistency='eventual')
        e.run(10.0)
        self.assertEqual(len(e.jobs), 2)
        for t, request in e.jobs:
            self.assertNotIn('offsets', request)
            self.assertLess(t, 5.15)


    def test_a_poll_missing_one_partition_fails_the_strong_query(self):
        # the offset client fails the whole fetch on any partition's error: no partial offsets
        e = FrontendEnv(ring_of({0: ACTIVE, 1: ACTIVE}), leaders={0: 'b0', 1: 'b9'})   # b9 is not running
        e.query(at=5.1, consistency='strong')
        e.query(at=5.1, consistency='eventual')
        e.run(10.0)
        self.assertEqual(sorted(status for _, status in e.answers), [200, 500])
        self.assertEqual([r.get('consistency') for _, r in e.jobs], ['eventual'])


class FakeIngester:
    """An ingester that registers in the ring under a zone and answers with one series naming itself."""

    def __init__(self, w, name, zone, delay=0.0):
        self.name, self.calls, self.delay = name, [], delay
        rt = w.node(name)
        self.rt = rt
        rt.serve('ingester_query', self.query)
        self.lifecycler = ClassicLifecycler(rt, ConsensusClient(rt, 'consul'), 'collectors/ring', name, zone=zone)

    async def query(self, caller, req):
        self.calls.append(req)
        if self.delay:
            await self.rt.sleep(self.delay)
        return {'series': [[[['__name__', 'm'], ['from', self.name]], 1, [1000]]], 'chunks': 1}


class QuerierEnv:
    def __init__(self, owners, states, shard_size=0, prefer_zones=(), delays=None):
        self.w = World(seed=1)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        BucketServer(self.w.node('s3'))
        self.w.run(until=12.0)
        self.ings = {name: FakeIngester(self.w, name, zone, (delays or {}).get(name, 0.0))
                     for name, (zone, _) in owners.items()}
        self.ring = ring_of(states, {name: p for name, (_, p) in owners.items()})
        limits = {'ingestion_tenant_shard_size': 0, 'ingestion_partitions_tenant_shard_size': shard_size}
        self.q = Querier(self.w.node('q'), kv='consul', bucket='s3', overrides=Overrides(None, limits),
                         partitions=Fixed(self.ring), prefer_zones=prefer_zones)
        self.c = self.w.node('client')
        self.answers = {}
        self.times = {}
        self.run(40.0)

    def query(self, name, tenant='t1', at=None, **extra):
        async def go():
            if at is not None:
                await self.c.sleep(max(0.0, at - self.c.monotonic()))
            req = dict({'tenant': tenant, 'matchers': {}, 'start': 0, 'end': 10 ** 9}, **extra)
            try:
                out = await self.c.rpc('q', 'query', req, 60.0)
                self.answers[name] = sorted(dict(labels)['from'] for labels, _, _ in out['series'])
                self.times[name] = self.c.monotonic()
            except RpcError as e:
                self.answers[name] = (http_status(e), str(e))
        self.c.spawn(go(), 'client.query')

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors


OWNERS = {'ingester-zone-a-0': ('zone-a', 0), 'ingester-zone-b-0': ('zone-b', 0),
          'ingester-zone-a-1': ('zone-a', 1), 'ingester-zone-b-1': ('zone-b', 1)}


class Queriers(unittest.TestCase):
    def test_the_querier_asks_one_owner_per_partition_and_prefers_its_zone(self):
        e = QuerierEnv(OWNERS, {0: ACTIVE, 1: ACTIVE}, prefer_zones=('zone-b',))
        for k in range(5):
            e.query('q%d' % k, at=41.0 + k, consistency='strong', offsets={'0': 7, '1': 9})
        e.run(50.0)
        for k in range(5):
            self.assertEqual(e.answers['q%d' % k], ['ingester-zone-b-0', 'ingester-zone-b-1'])
        self.assertEqual([len(e.ings[n].calls) for n in sorted(e.ings)], [0, 0, 5, 5])
        call = e.ings['ingester-zone-b-0'].calls[0]
        self.assertEqual((call['consistency'], keyed(call['offsets'])), ('strong', {0: 7, 1: 9}))

    def test_without_a_preferred_zone_the_zones_share_the_queries(self):
        e = QuerierEnv(OWNERS, {0: ACTIVE, 1: ACTIVE})
        for k in range(40):
            e.query('q%d' % k, at=41.0 + 0.1 * k)
        e.run(50.0)
        calls = {n: len(e.ings[n].calls) for n in e.ings}
        self.assertEqual(calls['ingester-zone-a-0'] + calls['ingester-zone-b-0'], 40)
        self.assertGreater(min(calls.values()), 8)

    def test_a_partition_without_a_healthy_owner_fails_only_its_tenants(self):
        # partition 0 has an owner in zone a only; zone a rolls out and its pod for partition 0 is gone
        owners = {'ingester-zone-a-0': ('zone-a', 0), 'ingester-zone-a-1': ('zone-a', 1),
                  'ingester-zone-b-1': ('zone-b', 1)}
        e = QuerierEnv(owners, {0: ACTIVE, 1: ACTIVE}, shard_size=1)
        tenants = ['t%d' % i for i in range(40)]
        on = {p: [t for t in tenants if e.ring.shuffle_shard(t, 1).partition_ids() == [p]] for p in (0, 1)}
        e.w.crash('ingester-zone-a-0')
        e.w.crash('ingester-zone-a-1')
        e.query('early0', tenant=on[0][0], at=41.0)    # its entry is still healthy: the request fails
        e.query('early1', tenant=on[1][0], at=41.0)
        e.query('late0', tenant=on[0][0], at=110.0)    # past the 60 s heartbeat timeout: no healthy owner
        e.query('late1', tenant=on[1][0], at=110.0)
        e.run(120.0)
        self.assertEqual(e.answers['early0'][0], 500)
        self.assertEqual(e.answers['late0'][0], 500)
        self.assertIn('partition 0', e.answers['late0'][1])
        self.assertEqual(e.answers['early1'], ['ingester-zone-b-1'])
        self.assertEqual(e.answers['late1'], ['ingester-zone-b-1'])

    def test_a_failed_zone_hands_the_partition_to_the_next_zone(self):
        e = QuerierEnv(OWNERS, {0: ACTIVE, 1: ACTIVE}, prefer_zones=('zone-a',))
        e.w.crash('ingester-zone-a-0')
        e.query('q', at=41.0)
        e.run(45.0)
        self.assertEqual(e.answers['q'], ['ingester-zone-a-1', 'ingester-zone-b-0'])

    def test_a_zone_answers_only_when_all_its_owners_answer(self):
        # two owners of partition 0 in zone a (dskit assumes one per zone and asks every owner of the zone)
        owners = dict(OWNERS, **{'ingester-zone-a-9': ('zone-a', 0)})
        e = QuerierEnv(owners, {0: ACTIVE, 1: ACTIVE}, prefer_zones=('zone-a',), delays={'ingester-zone-a-9': 2.0})
        e.query('q', at=41.0)
        e.run(46.0)
        self.assertEqual(e.answers['q'], ['ingester-zone-a-0', 'ingester-zone-a-1', 'ingester-zone-a-9'])
        self.assertGreater(e.times['q'], 43.0)

    def test_a_partition_outside_the_tenants_shard_is_not_asked(self):
        e = QuerierEnv(OWNERS, {0: ACTIVE, 1: ACTIVE}, shard_size=1)
        tenant = next(t for t in ('t%d' % i for i in range(40)) if e.ring.shuffle_shard(t, 1).partition_ids() == [1])
        e.query('q', tenant=tenant, at=41.0)
        e.run(45.0)
        self.assertEqual(len(e.answers['q']), 1)
        self.assertTrue(e.answers['q'][0].endswith('-1'))


class Stack:
    """A frontend, a scheduler, a querier and one consuming ingester over the log."""

    def __init__(self, frontend_ring):
        self.w = World(seed=1)
        self.w.writeback(phase=0.0)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        BucketServer(self.w.node('s3'))
        self.brokers = {b: LogBroker(self.w.node(b), ASSIGNMENT) for b in BROKERS}
        self.w.run(until=12.0)
        name = 'ingester-zone-a-0'
        self.w.configure_cpu(name, 1)
        rt = self.w.node(name)
        self.ing = Ingester(rt, kv='consul', zone='zone-a',
                            consumer=Consumer(rt, LEADERS, name, 0, commit_interval=5.0))
        partitions = Fixed(ring_of({0: ACTIVE}, {name: 0}))
        Scheduler(self.w.node('qs1'))
        rt = self.w.node('qf1')
        Frontend(rt, ['qs1'], offsets=OffsetsReader(rt, LEADERS, Fixed(frontend_ring), poll=0.5))
        Querier(self.w.node('q'), kv='consul', bucket='s3', schedulers=['qs1'], partitions=partitions)
        self.c = self.w.node('client')
        self.producer = Producer(self.c, LEADERS)
        self.answers = []
        self.w.run(until=40.0)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def write_then_read(self, at):
        # 40,000 samples: 2 s of the ingester's one core to consume
        async def go():
            await self.c.sleep(max(0.0, at - self.c.monotonic()))
            series = [{'labels': [['__name__', 'm'], ['job', 'tally']], 'n': 40_000, 't': 1000}]
            await self.producer.produce(0, {'tenant': 't1', 'series': series}, unlinger=True)
            req = {'tenant': 't1', 'matchers': {}, 'start': 0, 'end': 10 ** 6, 'consistency': 'strong'}  # one day: one split
            try:
                out = await self.c.rpc('qf1', 'query', req, 60.0)
                self.answers.append((self.c.monotonic(), len(out['series'])))
            except RpcError as e:
                self.answers.append((self.c.monotonic(), http_status(e)))
        self.c.spawn(go(), 'client')

    def strong_requests(self, with_offset):
        return [r for r in self.w.recorder.metrics if r[1] == 'ingester-zone-a-0'
                and r[2] == 'cortex_ingest_storage_strong_consistency_requests_total'
                and r[3].get('with_offset') == with_offset]


class OutsideGossip(unittest.TestCase):
    def test_a_frontend_outside_the_gossip_cluster_sends_no_offsets_and_ingesters_fall_back(self):
        outside = Stack(PartitionRing(None))   # R21: no -memberlist.join, so its partition ring stays empty
        outside.write_then_read(at=41.0)
        outside.run(60.0)
        inside = Stack(ring_of({0: ACTIVE}, {'ingester-zone-a-0': 0}))
        inside.write_then_read(at=41.0)
        inside.run(60.0)
        for s in (outside, inside):
            [(t, found)] = s.answers
            self.assertEqual(found, 1)   # strong either way: the written series is read back
            self.assertGreater(t, 43.0)
        self.assertEqual((len(outside.strong_requests(False)), len(outside.strong_requests(True))), (1, 0))
        self.assertEqual((len(inside.strong_requests(False)), len(inside.strong_requests(True))), (0, 1))


if __name__ == '__main__':
    unittest.main()
