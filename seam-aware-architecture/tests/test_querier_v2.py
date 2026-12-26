"""The querier's v2 store path (Mimir 3.2.7 pkg/querier: blocks_store_queryable.go, blocks_finder_bucket_index.go,
blocks_consistency_checker.go, blocks_store_replicated_set.go; pkg/storage/tsdb/bucketindex/loader.go).

- blocks come from the tenant's bucket index, read on first use and kept in memory: checked every minute
  (+-20%, drawn once), re-read once 15 minutes old, after 1 minute if the read failed, dropped after an
  hour without queries; a missing index is no blocks; an index last written over an hour ago fails the
  query (bucket-index-too-old);
- blocks overlapping the range are queried, except those marked for deletion over 50 minutes ago;
- each attempt asks, for every block still missing, one random store-gateway among its ACTIVE owners not
  yet asked (BlocksRead); a store-gateway that fails counts as not having answered; after RF = 3 attempts,
  blocks still missing fail the consistency check, except blocks uploaded within 3 x 15 minutes, which are
  asked once and never retried;
- start refuses a while-querying delay at or above the store-gateway's (1 h), or at or below 3 x sync.

Run: python3 -m unittest discover -s tests -p test_querier_v2.py
"""
import json
import unittest

import model_path  # noqa: F401
from fixed_limits import FixedLimits
from tally.components.querier import Querier
from tally.rt.api import RpcError
from test_store_gateway import LAB, Env, ulid

H = 3600 * 1000


class QEnv(Env):
    def __init__(self, n=3, gateway=(), **params):
        gateway = dict(gateway)
        super().__init__(n=n, start=False, **gateway)
        self.q = None
        self.qparams = params
        self.asked = []  # (store-gateway, blocks)

    def start_all(self):
        super().start_all()
        for name in self.names:
            handler = self.w.nodes[name].handler('store_series')

            async def watch(caller, p, name=name, handler=handler):
                self.asked.append((name, sorted(p['blocks'])))
                return await handler(caller, p)
            self.w.nodes[name].serve('store_series', watch)
        self.q = Querier(self.w.node('q'), 'consul', 's3', store_gateways=True, **self.qparams)

    def query(self, start=-48 * H, end=-13 * H - 1, matchers=None):
        out = []

        async def go():
            try:
                out.append(await self.client.rpc('q', 'query', {'tenant': 't1', 'matchers': matchers or {},
                                                                'start': start, 'end': end}, timeout=300.0))
            except RpcError as e:
                out.append(e)
        self.client.spawn(go(), 'query')
        self.run(self.w.now() + 10.0)  # and no task failed on the way
        return out[0]

    def entry(self, uid, min_t, max_t, uploaded_at):
        return {'block_id': uid, 'min_time': min_t, 'max_time': max_t, 'uploaded_at': uploaded_at,
                'compaction_level': 1}


def block_ids(asked):
    return sorted({u for _, blocks in asked for u in blocks})


class QuerierV2Test(unittest.TestCase):
    def test_v2_queries_store_gateways_for_the_index_blocks_in_range(self):
        e = QEnv()
        a = e.block('t1', ulid(1), -48 * H, -46 * H, [[LAB, 1, [-48 * H]]])
        b = e.block('t1', ulid(2), -46 * H, -44 * H, [[LAB, 1, [-46 * H]]])
        c = e.block('t1', ulid(3), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [a, b, c])
        e.start_all()
        e.run(e.w.now() + 60)
        out = e.query(end=-30 * H)
        self.assertEqual(out['series'], [[LAB, 1, [-48 * H, -46 * H]]])
        self.assertEqual(block_ids(e.asked), [ulid(1), ulid(2)])
        self.assertEqual(len(e.asked), len({n for n, _ in e.asked}))  # one request per store-gateway per attempt

    def test_a_stale_bucket_index_fails_store_queries(self):
        e = QEnv()
        a = e.block('t1', ulid(1), -48 * H, -46 * H, [[LAB, 1, [-48 * H]]])
        e.index('t1', [a])
        e.start_all()
        e.run(e.w.now() + 60)
        self.assertIn('series', e.query())
        e.run(e.w.now() + 3600)  # nobody rewrote the index: it is now over an hour old
        out = e.query()
        self.assertIsInstance(out, RpcError)
        self.assertIn('bucket index is too old', str(out))

    def test_a_missing_bucket_index_means_no_blocks_not_an_error(self):
        e = QEnv()
        e.start_all()
        e.run(e.w.now() + 60)
        self.assertEqual(e.query(), {'series': []})
        self.assertEqual(e.asked, [])

    def test_blocks_marked_longer_than_fifty_minutes_ago_are_not_requested(self):
        e = QEnv()
        a = e.block('t1', ulid(1), -48 * H, -46 * H, [[LAB, 1, [-48 * H]]])
        b = e.block('t1', ulid(2), -46 * H, -44 * H, [[LAB, 1, [-46 * H]]])
        e.run(e.w.now() + 3600)
        now = int(e.w.now())
        e.index('t1', [a, b], [{'block_id': ulid(1), 'deletion_time': now - 3001},
                               {'block_id': ulid(2), 'deletion_time': now - 2990}])
        e.start_all()
        e.run(e.w.now() + 5)
        e.query()
        self.assertEqual(block_ids(e.asked), [ulid(2)])

    def test_a_block_no_store_gateway_has_is_retried_on_another_owner_then_fails_the_consistency_check(self):
        e = QEnv()
        e.run(e.w.now() + 3000)
        ghost = e.entry(ulid(9), -48 * H, -46 * H, uploaded_at=int(e.w.now()) - 2701)  # no objects: no one loads it
        e.index('t1', [ghost])
        e.start_all()
        e.run(e.w.now() + 60)
        out = e.query()
        self.assertIsInstance(out, RpcError)
        self.assertIn('consistency check failed', str(out))
        self.assertEqual(sorted(n for n, _ in e.asked), ['sg1', 'sg2', 'sg3'])  # three attempts, three owners

    def test_a_block_uploaded_less_than_forty_five_minutes_ago_is_asked_once_and_not_checked(self):
        e = QEnv()
        e.run(e.w.now() + 3000)
        e.start_all()
        e.run(e.w.now() + 60)
        ghost = e.entry(ulid(9), -48 * H, -46 * H, uploaded_at=int(e.w.now()) - 2690)
        e.index('t1', [ghost])  # read on the first query, a second later: uploaded 2691 s ago, within 2700 s
        self.assertEqual(e.query(), {'series': []})
        self.assertEqual(len(e.asked), 1)

    def test_a_failing_store_gateway_counts_as_missing_and_another_owner_is_asked(self):
        # shouldRetry: a store-gateway error is logged, not returned; its blocks are retried elsewhere
        e = QEnv()
        a = e.block('t1', ulid(1), -48 * H, -46 * H, [[LAB, 1, [-48 * H]]])
        e.run(e.w.now() + 3000)
        e.index('t1', [a])
        e.start_all()
        e.run(e.w.now() + 60)

        for name in ('sg1', 'sg2'):
            async def broken(caller, p, name=name):
                e.asked.append((name, sorted(p['blocks'])))
                raise RuntimeError('store-gateway %s is broken' % name)
            e.w.nodes[name].serve('store_series', broken)
        everyone = []
        for _ in range(10):
            e.asked.clear()
            self.assertEqual(e.query()['series'], [[LAB, 1, [-48 * H]]])
            self.assertEqual(e.asked[-1][0], 'sg3')  # the last attempt is the working owner
            everyone.extend(n for n, _ in e.asked)
        self.assertGreater(everyone.count('sg1') + everyone.count('sg2'), 0)  # broken owners were asked, and survived

    def test_the_bucket_index_is_reread_every_fifteen_minutes_and_dropped_after_an_hour_idle(self):
        e = QEnv()
        a = e.block('t1', ulid(1), -48 * H, -46 * H, [[LAB, 1, [-48 * H]]])
        e.index('t1', [a])
        e.start_all()
        e.run(e.w.now() + 60)
        reads = lambda: [t for t, k in e.gets if k == 't1/bucket-index.json.gz' and e.w.nodes['q']]  # noqa: E731
        q_reads = lambda: e.q.stats['index_reads']  # noqa: E731
        e.query()
        self.assertEqual(q_reads(), 1)
        e.query()
        self.assertEqual(q_reads(), 1)  # cached: the second query reads nothing
        e.run(e.w.now() + 900 + 72 + 1)  # 15 min old, then the next check (1 min +20% at most)
        self.assertEqual(q_reads(), 2)
        e.run(e.w.now() + 3600 + 72)  # an hour without a query: dropped, and no longer re-read
        n = q_reads()
        e.run(e.w.now() + 1800)
        self.assertEqual(q_reads(), n)
        e.query()
        self.assertEqual(q_reads(), n + 1)
        self.assertTrue(reads())

    def test_an_index_reread_longer_than_the_check_interval_delays_the_next_check(self):
        e = QEnv(bucket_index_check_interval=1.0, sync_interval=1.0, ignore_deletion_marks_while_querying_delay=3.5,
                 ignore_deletion_marks_delay=3600.0)
        a = e.block('t1', ulid(1), -48 * H, -46 * H, [[LAB, 1, [-48 * H]]])
        e.index('t1', [a])
        e.start_all()
        e.run(e.w.now() + 30)
        e.query()
        e.server.service_time = lambda rng, op, size: 3.0 if op == 'get' else 0.0  # every re-read takes 3 s
        e.run(e.w.now() + 60)
        self.assertGreater(e.q.stats['index_reads'], 5)

    def test_startup_rejects_deletion_mark_delays_that_break_the_handover(self):
        e = QEnv()
        rt = e.w.node('q2')
        with self.assertRaisesRegex(ValueError, 'must be less than'):
            Querier(rt, 'consul', 's3', store_gateways=True, ignore_deletion_marks_while_querying_delay=3600.0)
        with self.assertRaisesRegex(ValueError, 'must be greater than'):
            Querier(rt, 'consul', 's3', store_gateways=True, ignore_deletion_marks_while_querying_delay=2700.0)
        Querier(rt, 'consul', 's3', store_gateways=True, ignore_deletion_marks_while_querying_delay=2701.0)
        e.run(e.w.now() + 1)
        json.dumps(e.asked)



class TenantShardTest(unittest.TestCase):
    def test_querier_and_gateway_agree_on_the_shard(self):
        limits = FixedLimits({'store_gateway_tenant_shard_size': 3, 'ingestion_tenant_shard_size': 0})
        e = QEnv(n=6, gateway={'overrides': limits}, overrides=limits)
        ids = [ulid(k) for k in range(1, 13)]
        e.index('t1', [e.block('t1', u, -48 * H, -46 * H, [[LAB, 1, [-48 * H]]]) for u in ids])
        e.start_all()
        e.run(e.w.now() + 60)
        for _ in range(5):
            self.assertEqual(len(e.query()['series']), 1)
        self.assertEqual(block_ids(e.asked), sorted(ids))
        shard = e.observer.ring.shuffle_shard('t1', 3).names()
        self.assertEqual(sorted({n for n, _ in e.asked}), shard)
        self.assertEqual(sum(len(b) for _, b in e.asked), 5 * 12)  # no block had to be asked for twice


if __name__ == '__main__':
    unittest.main()
