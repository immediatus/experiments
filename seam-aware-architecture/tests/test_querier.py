"""The querier in v1: recent data from the ingesters, older data from the bucket, merged.

Read from Mimir 3.2.7 (`pkg/querier/querier.go` getQueriers, ShouldQueryIngesters, ShouldQueryBlockStore,
ValidateLimits; `blocks_store_queryable.go` clampMaxTime; `pkg/distributor/query.go` readNoExtend and the
quorum config; dskit `GetReplicationSetForOperation`, `DoUntilQuorum` and its default result tracker;
`pkg/storegateway/metadata_fetcher_filters.go` minTimeMetaFilter) and Cortex 1.0, whose blocks-storage
querier synced the bucket itself (no store-gateway in v1):
- startup refuses `query-store-after` at or above `query-ingesters-within` (both non-zero);
- a query reaches the ingesters only if it ends after now - 13 h, and the bucket only if it starts
  before now - 12 h, with the bucket's end clamped to now - 12 h;
- the ingesters are read as one replication set over the whole ring (ACTIVE or PENDING, within the
  heartbeat timeout), of which max(total, RF) - RF/2 must answer; with minimisation (on by default, no
  hedging) only that many are asked first, in random order, and one more for each failure;
- the bucket is listed at start and every 15 minutes; a block is known from its meta.json, and one whose
  minimum time is within 10 h of now is ignored; its chunks are fetched from the bucket at query time;
- samples from every source are merged per series, each timestamp once.

Run: python3 -m unittest discover -s tests -p test_querier.py
"""
import json
import unittest

import model_path  # noqa: F401
from cairn import blockfmt
from cairn.components.ingester import Ingester
from cairn.components.querier import Querier, Reader
from cairn.media.bucket import BucketClient, BucketServer
from cairn.media.kv import ConsensusClient, ConsensusServer
from cairn.media.ring import RingClient
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import World
from cairn.series import http_status
from fixed_limits import FixedLimits

H = 3600 * 1000
INGESTERS = ['ing%d' % i for i in range(1, 7)]
LABELS = [['__name__', 'm'], ['instance', 'i0'], ['pod', 'tally-bcdfg']]


class Env:
    def __init__(self, seed=1, start_querier=True, **params):
        self.w = World(seed=seed)
        self.w.writeback(phase=0.0)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        self.s3 = BucketServer(self.w.node('s3'))
        self.w.run(until=12.0)
        self.ings = {n: Ingester(self.w.node(n), kv='consul') for n in INGESTERS}
        self.client = self.w.node('client')
        self.viewer_rt = self.w.node('viewer')
        self.viewer = RingClient(self.viewer_rt, ConsensusClient(self.viewer_rt, 'consul'), 'collectors/ring')
        self.params = params
        self.q = None
        if start_querier:
            self.start_querier()
        self.w.run(until=30.0)

    def start_querier(self):
        self.q = Querier(self.w.node('q'), kv='consul', bucket='s3', **self.params)

    def now_ms(self):
        return int(self.client.wall() * 1000)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def push_all(self, ts, labels=LABELS, n=1, names=INGESTERS):
        """Write the same samples to the named ingesters, as replication would."""
        async def go():
            for t in ts:
                for name in names:
                    await self.client.rpc(name, 'ingester_push', {'tenant': 't1', 'series': [{'labels': labels, 'n': n, 't': t}]}, 30.0)
        self.client.spawn(go(), 'push')

    def put_block(self, ulid, min_t, max_t, ts, labels=LABELS, n=1, meta=True):
        async def go():
            index, body = blockfmt.write([[labels, n, ts]])
            await self.client_bucket().put('t1/%s/chunks/000001' % ulid, body)
            await self.client_bucket().put('t1/%s/index' % ulid, index)
            if meta:
                m = {'ulid': ulid, 'tenant': 't1', 'min_t': min_t, 'max_t': max_t, 'series': n,
                     'samples': n * len(ts), 'bytes': 0, 'level': 1, 'created': 0}
                await self.client_bucket().put('t1/%s/meta.json' % ulid, json.dumps(m).encode())
        self.client.spawn(go(), 'put')

    def client_bucket(self):
        return BucketClient(self.client, 's3', 30.0)

    def query(self, start, end, matchers=None):
        out = []

        async def go():
            try:
                r = await self.client.rpc('q', 'query', {'tenant': 't1', 'matchers': matchers or {}, 'start': start, 'end': end}, 300.0)
                out.append(r)
            except RpcError as e:
                out.append(http_status(e))
            except (RpcTimeout, RpcUnavailable):
                out.append('down')
        self.client.spawn(go(), 'query')
        return out

    def timestamps(self, result):
        return {json.dumps(lab): ts for lab, _, ts in result['series']}


class QuerierTest(unittest.TestCase):
    def test_startup_rejects_query_store_after_not_below_query_ingesters_within(self):
        e = Env(start_querier=False)
        for qsa in (13 * 3600.0, 14 * 3600.0):
            with self.assertRaisesRegex(ValueError, 'query-ingesters-within setting must be greater than'):
                Querier(e.w.node('q%d' % qsa), kv='consul', bucket='s3', query_store_after=qsa)
        Querier(e.w.node('q2'), kv='consul', bucket='s3', query_store_after=0.0)  # 0 disables the check
        Querier(e.w.node('q3'), kv='consul', bucket='s3', query_ingesters_within=0.0, query_store_after=20 * 3600.0)
        e.run(e.w.now() + 1)

    def test_recent_ranges_read_ingesters_and_old_ranges_read_the_bucket(self):
        e = Env(start_querier=False)
        now = e.now_ms()
        e.push_all([now - 60_000, now - 30_000])
        e.put_block('B1', now - 20 * H, now - 18 * H, [now - 19 * H])
        e.run(31)
        e.start_querier()  # its first sync lists the bucket
        e.run(33)
        recent = e.query(now - H, now)
        old = e.query(now - 20 * H, now - 15 * H)
        e.run(35)
        self.assertEqual(e.timestamps(recent[0]), {json.dumps(LABELS): [now - 60_000, now - 30_000]})
        self.assertEqual(e.timestamps(old[0]), {json.dumps(LABELS): [now - 19 * H]})
        self.assertEqual(e.q.stats['store_queries'], 1)
        self.assertEqual(e.q.stats['ingester_queries'], 1)

    def test_a_range_across_both_reads_both_and_deduplicates(self):
        e = Env(start_querier=False)
        now = e.now_ms()
        shared = now - 12 * H - 30 * 60_000
        e.push_all([shared, now - 60_000])
        # in the bucket: one sample the ingesters also hold, one older, and one past the store's clamp
        e.put_block('B1', now - 14 * H, now - 12 * H + 60_000, [now - 13 * H, shared, now - 12 * H + 30_000])
        e.run(31)
        e.start_querier()  # its first sync lists the bucket
        e.run(33)
        r = e.query(now - 14 * H, now)
        e.run(35)
        self.assertEqual(e.timestamps(r[0]), {json.dumps(LABELS): [now - 13 * H, shared, now - 60_000]})

    def test_reads_tolerate_one_unhealthy_ingester(self):
        e = Env()
        now = e.now_ms()
        e.push_all([now - 60_000])
        e.run(31)
        e.w.crash('ing6')
        e.run(31 + 90)  # past the heartbeat timeout
        r = e.query(now - H, now)
        e.run(125)
        self.assertEqual(e.timestamps(r[0]), {json.dumps(LABELS): [now - 60_000]})

    def test_a_crashed_ingester_still_healthy_in_the_ring_costs_one_more_request(self):
        found = False
        for seed in range(8):
            e = Env(seed=seed)
            now = e.now_ms()
            e.push_all([now - 60_000])
            e.run(31)
            e.w.crash('ing6')
            r = e.query(now - H, now)
            e.run(33)
            self.assertEqual(e.timestamps(r[0]), {json.dumps(LABELS): [now - 60_000]})
            self.assertIn(e.q.stats['ingester_requests'], (5, 6))
            found = found or e.q.stats['ingester_requests'] == 6
        self.assertTrue(found)  # in some seeds ing6 was among the first five asked

    def test_two_unhealthy_ingesters_in_six_fail_every_read(self):
        e = Env(start_querier=False)
        now = e.now_ms()
        e.put_block('B1', now - 20 * H, now - 18 * H, [now - 19 * H])
        e.run(31)
        e.start_querier()  # its first sync lists the bucket
        e.w.crash('ing5')
        e.w.crash('ing6')
        e.run(31 + 90)
        recent = e.query(now - H, now)
        old = e.query(now - 20 * H, now - 15 * H)  # a range only the bucket serves needs no ingester
        e.run(125)
        self.assertEqual(recent, [500])
        self.assertEqual(e.timestamps(old[0]), {json.dumps(LABELS): [now - 19 * H]})

    def test_minimisation_asks_only_the_quorum_first(self):
        e = Env()
        now = e.now_ms()
        e.push_all([now - 60_000])
        e.run(31)
        r = e.query(now - H, now)
        e.run(33)
        self.assertEqual(len(r), 1)
        self.assertEqual(e.q.stats['ingester_requests'], 5)

    def test_ingester_replicas_each_count_toward_the_chunk_limit(self):
        """Source: the distributor adds each ingester's ChunkCount per series as its stream arrives
        (pkg/distributor/query.go receiveResponse), before deduplicating replicas. Five ingesters
        answer (quorum of six), each with one chunk for a stripe of 10 series: 50 chunks."""
        for limit, want in ((49, 422), (50, 'ok')):
            e = Env(max_fetched_chunks_per_query=limit)
            now = e.now_ms()
            e.push_all([now - 60_000], n=10)
            e.run(31)
            r = e.query(now - H, now)
            e.run(33)
            self.assertEqual(r[0] if want == 422 else 'ok', want)

    def test_store_chunks_count_toward_the_chunk_limit(self):
        for limit, want in ((1, 422), (2, 'ok')):
            e = Env(start_querier=False, max_fetched_chunks_per_query=limit)
            now = e.now_ms()
            ts = [now - 20 * H + 15_000 * k for k in range(240)]
            e.put_block('B1', now - 20 * H, now - 18 * H, ts)
            e.run(31)
            e.start_querier()
            e.run(33)
            r = e.query(now - 20 * H, now - 15 * H)
            e.run(35)
            self.assertEqual(r[0] if want == 422 else 'ok', want)

    def test_without_minimisation_every_healthy_ingester_is_asked(self):
        e = Env(minimize_ingester_requests=False)
        now = e.now_ms()
        e.push_all([now - 60_000])
        e.run(31)
        e.query(now - H, now)
        e.run(33)
        self.assertEqual(e.q.stats['ingester_requests'], 6)

    def test_the_querier_sees_a_new_block_only_after_its_next_bucket_sync(self):
        e = Env()
        now = e.now_ms()
        e.run(60)  # the initial sync ran at start
        e.put_block('B1', now - 20 * H, now - 18 * H, [now - 19 * H])
        e.run(70)
        before = e.query(now - 20 * H, now - 15 * H)
        e.run(80)
        self.assertEqual(before[0]['series'], [])
        e.run(30 + 900 + 5)
        after = e.query(now - 20 * H, now - 15 * H)
        e.run(30 + 900 + 10)
        self.assertEqual(e.timestamps(after[0]), {json.dumps(LABELS): [now - 19 * H]})

    def test_a_block_without_meta_json_is_never_loaded(self):
        e = Env(start_querier=False)
        now = e.now_ms()
        e.put_block('B1', now - 20 * H, now - 18 * H, [now - 19 * H], meta=False)
        e.run(31)
        e.start_querier()  # its first sync lists the bucket
        e.run(33)
        r = e.query(now - 20 * H, now - 15 * H)
        e.run(35)
        self.assertEqual(r[0]['series'], [])

    def test_a_block_younger_than_ten_hours_is_ignored(self):
        e = Env(start_querier=False, query_store_after=0.0)  # every query reaches the store
        now = e.now_ms()
        e.put_block('B1', now - 9 * H, now - 7 * H, [now - 8 * H])
        e.put_block('B2', now - 11 * H, now - 9 * H, [now - 10 * H - 60_000])
        e.run(31)
        e.start_querier()  # its first sync lists the bucket
        e.run(33)
        r = e.query(now - 12 * H, now - 6 * H)
        e.run(35)
        self.assertEqual(e.timestamps(r[0]), {json.dumps(LABELS): [now - 10 * H - 60_000]})

    def test_queries_are_refused_until_the_first_bucket_sync(self):
        e = Env(start_querier=False)
        e.start_querier()
        r = e.query(0, 1)  # sent at once; the sync takes the bucket round trips first
        e.run(31)
        self.assertEqual(r, [503])

    def test_a_query_costs_querier_cpu_per_sample_merged(self):
        e = Env(query_cpu_per_sample=1e-3)
        e.w.configure_cpu('q', 1)
        now = e.now_ms()
        e.push_all([now - 60_000], n=1000)
        e.run(31)
        r = e.query(now - H, now)
        e.run(31.9)
        self.assertEqual(r, [])  # 1,000 samples at a millisecond each
        e.run(32.2)
        self.assertEqual(len(r), 1)


    def test_two_killed_ingesters_still_healthy_in_the_ring_fail_the_read_at_once(self):
        # a killed process: its host's kernel refuses the connection, so each request fails one round trip later
        e = Env()
        now = e.now_ms()
        e.push_all([now - 60_000])
        e.run(31)
        e.w.crash('ing5')
        e.w.crash('ing6')
        r = e.query(now - H, now)
        e.run(32)
        self.assertEqual(r, [500])

    def test_two_lost_hosts_still_healthy_in_the_ring_fail_the_read_at_its_deadline(self):
        # a lost host answers nothing: a request to it waits out the 2 minute query deadline
        found = False
        for seed in range(6):
            e = Env(seed=seed)
            now = e.now_ms()
            e.push_all([now - 60_000])
            e.run(31)
            e.w.crash('ing5', host=True)
            e.w.crash('ing6', host=True)
            r = e.query(now - H, now)
            e.run(31 + 50)  # both heartbeats are within the minute: the ring calls them healthy
            if r == []:  # at least one lost host was among the first five asked
                found = True
                e.run(31 + 125)
                self.assertEqual(r, [500])
        self.assertTrue(found)

    def test_the_bucket_side_applies_the_matchers(self):
        e = Env(start_querier=False)
        now = e.now_ms()
        other = [['__name__', 'm'], ['instance', 'i1'], ['pod', 'tally-bcdfg']]

        async def go():
            _, body = blockfmt.write([[LABELS, 1, [now - 19 * H]], [other, 1, [now - 19 * H]]])
            b = e.client_bucket()
            await b.put('t1/B1/chunks/000001', body)
            m = {'ulid': 'B1', 'tenant': 't1', 'min_t': now - 20 * H, 'max_t': now - 18 * H, 'series': 2,
                 'samples': 2, 'bytes': 0, 'level': 1, 'created': 0}
            await b.put('t1/B1/meta.json', json.dumps(m).encode())
        e.client.spawn(go(), 'put')
        e.run(31)
        e.start_querier()
        e.run(33)
        r = e.query(now - 20 * H, now - 15 * H, matchers={'instance': 'i1'})
        e.run(35)
        self.assertEqual(e.timestamps(r[0]), {json.dumps(other): [now - 19 * H]})

    def test_the_first_sync_rides_out_a_bucket_that_comes_up_late(self):
        # the S3 client retries (minio-go, 10 attempts); past them the first sync fails and is tried again
        # after Kubernetes' crash-loop backoff, 10 s doubling, as the process would be restarted
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(w.node('consul'))
        s3 = w.node('s3')
        q = Querier(w.node('q'), kv='consul', bucket='s3')

        async def late():
            await s3.sleep(200.0)
            BucketServer(s3)
        s3.spawn(late(), 'late')
        w.run(until=199.0)
        self.assertFalse(q.synced)
        # attempts start near 0, 10, 30, 70 and 150 s (each failing within 7.4 s of minio-go's waits)
        self.assertEqual(q.stats['sync_failures'], 5)
        w.run(until=150 + 5 * 7.5 + 160 + 8)  # the sixth attempt follows a 160 s backoff
        self.assertTrue(q.synced)

    def test_the_s3_client_retries_as_mimirs_does(self):
        e = Env()
        self.assertEqual(e.q.bucket.attempts, 10)
        ing7 = Ingester(e.w.node('ing7'), bucket='s3')
        e.run(e.w.now() + 1)
        self.assertEqual(ing7.bucket.attempts, 10)

class ReaderTest(unittest.TestCase):
    def test_a_reader_queries_every_interval_and_records_answers(self):
        e = Env()
        now = e.now_ms()
        e.push_all([now - 60_000])
        reader = Reader(e.w.node('reader'), ['q'], 't1', interval=60.0, range_s=3600.0)
        e.run(30 + 600)
        self.assertGreaterEqual(reader.stats['ok'], 9)
        self.assertLessEqual(reader.stats['ok'], 10)
        self.assertEqual(reader.stats['failed'], {})
        self.assertEqual(reader.stats['samples'][-1], 1)

    def test_a_time_shifted_reader_queries_a_window_that_ends_in_the_past(self):
        e = Env()
        seen = []
        node = e.w.node('shifted')

        async def query(caller, req):
            seen.append((e.now_ms(), req['start'], req['end']))
            return {'series': []}
        node.serve('query', query)
        Reader(e.w.node('reader'), ['shifted'], 't1', interval=60.0, range_s=3600.0, end_offset_s=13 * 3600.0)
        e.run(e.w.now() + 130)
        self.assertGreaterEqual(len(seen), 2)
        for now, start, end in seen:
            self.assertGreaterEqual(now - end, 13 * 3600 * 1000)  # the handler sees the call after its delay
            self.assertLess(now - end, 13 * 3600 * 1000 + 1000)
            self.assertEqual(end - start, 3600 * 1000)



class IngesterShardTest(unittest.TestCase):
    """Reads of a sharded tenant (pkg/distributor/query.go): the tenant's shard, and every ingester that could have been in
    it within the lookback. Mimir sets the lookback to the ingesters' local retention, 13 h."""

    TENANTS = ['t%d' % i for i in range(30)]

    def asked(self, e, at):
        """The ingesters asked for each tenant, with every healthy one of the replication set asked."""
        seen = {t: set() for t in self.TENANTS}
        for name in list(e.ings):
            rt = e.w.nodes[name]
            handler = e.handlers.setdefault(name, rt.handler('ingester_query'))

            async def watch(caller, p, name=name, handler=handler):
                seen[p['tenant']].add(name)
                return await handler(caller, p)
            rt.serve('ingester_query', watch)

        async def go():
            await e.client.sleep(at - e.client.monotonic())
            now = e.now_ms()
            for t in self.TENANTS:
                await e.client.rpc('q', 'query', {'tenant': t, 'matchers': {}, 'start': now - 1000, 'end': now}, 60.0)
        e.client.spawn(go(), 'ask')
        e.run(at + 10)
        return seen

    def env(self, **params):
        e = Env(overrides=FixedLimits({'ingestion_tenant_shard_size': 3}), minimize_ingester_requests=False, **params)
        e.handlers = {}
        return e

    def test_ingester_queries_reach_the_shard_plus_recently_registered_ingesters(self):
        e = self.env(ingesters_lookback=60.0)
        before = self.asked(e, 120.0)  # everyone registered over a minute ago
        for t in self.TENANTS:
            self.assertEqual(sorted(before[t]), e.viewer.ring.shuffle_shard(t, 3).names())
        e.ings['ing7'] = Ingester(e.w.node('ing7'), kv='consul')
        after = self.asked(e, 160.0)
        moved = [t for t in self.TENANTS if 'ing7' in after[t]]
        self.assertTrue(moved)
        for t in self.TENANTS:  # a tenant the new one took a place from still reads the ingester that had it
            self.assertEqual(after[t], before[t] | ({'ing7'} if t in moved else set()))
        later = self.asked(e, 240.0)
        for t in moved:
            self.assertEqual((len(later[t]), 'ing7' in later[t]), (3, True))

    def test_within_the_default_lookback_of_the_ring_every_ingester_is_asked(self):
        e = self.env()
        self.assertEqual(e.q.p['ingesters_lookback'], 13 * 3600.0)
        self.assertEqual({len(v) for v in self.asked(e, 120.0).values()}, {6})

    def test_with_the_read_shard_off_every_ingester_is_asked(self):
        e = self.env(ingesters_lookback=60.0, shuffle_sharding_ingesters_enabled=False)
        self.assertEqual({len(v) for v in self.asked(e, 120.0).values()}, {6})


if __name__ == '__main__':
    unittest.main()
