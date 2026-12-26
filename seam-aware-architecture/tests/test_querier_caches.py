"""The querier's metadata cache (v4): Mimir 3.2.7's `newBlocksStoreQueryableFinder` wraps the querier's
bucket client in a caching bucket with the metadata configs only, under the same empty bucket ID the
store-gateways use, so both read and write the same bucket-index entry. The compactor writes the bucket
index and deletes blocks without a cache, so its writes invalidate nothing: a cached index lives out its
5 minutes.

Run: python3 -m unittest discover -s tests -p test_querier_caches.py
"""
import json
import unittest
import zlib

import model_path  # noqa: F401
from tally.media.bucketcache import CachingBucket
from tally.media.cache import CacheServer
from tally.rt.api import RpcError
from test_querier_v2 import H, QEnv
from test_store_gateway import LAB, ulid

MiB = 1024 * 1024
INDEX = 't1/bucket-index.json.gz'


class CEnv(QEnv):
    def __init__(self, sg_cache=True, **qparams):
        super().__init__(n=3, metadata_cache=['mc-meta'], **qparams)
        self.mc = CacheServer(self.w.node('mc-meta'), memory=64 * MiB)
        if sg_cache:
            self.params = {'metadata_cache': ['mc-meta'], 'chunks_cache': ['mc-meta'], 'index_cache': ['mc-meta']}

    def index_gets(self):
        return sum(1 for _, k in self.gets if k == INDEX)


class SharedEntries(unittest.TestCase):
    def test_the_querier_uses_a_caching_bucket_with_the_store_gateways_id(self):
        e = CEnv()
        e.start_all()
        for name in sorted(e.w.nodes):  # the World never runs: stopping each node closes coroutines that never started
            self.addCleanup(e.w.crash, name)
        self.assertIsInstance(e.q.bucket, CachingBucket)
        self.assertEqual(e.q.bucket.bucket_id, '')
        self.assertEqual([c.name for c in e.q.bucket.cfg.ops['get_range']], [])  # metadata only

    def test_the_querier_and_the_store_gateway_share_bucket_index_entries(self):
        e = CEnv()
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(e.w.now() + 60)  # the store-gateways have synced and cached the index
        before = e.index_gets()
        self.assertGreaterEqual(before, 1)
        out = e.query(end=-20 * H)
        self.assertEqual(out['series'], [[LAB, 1, [-24 * H]]])
        self.assertEqual(e.index_gets(), before)  # the querier's read was a hit on their entry


class CompactorWrites(unittest.TestCase):
    def test_the_compactors_index_write_leaves_the_cached_index_until_its_ttl(self):
        e = CEnv()
        a = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [a])
        t = e.w.now()
        e.start_all()
        e.run(t + 30)
        b = e.block('t1', ulid(2), -22 * H, -20 * H, [[LAB, 1, [-22 * H]]])
        e.index('t1', [a, b])  # the compactor writes the bucket index with no cache in front of it
        seen = []

        async def read():
            data, _ = await e.q.bucket.get(INDEX)
            seen.append(sorted(x['block_id'] for x in json.loads(zlib.decompress(data))['blocks']))
        for at in (t + 200, t + 330):
            e.run(at)
            e.w.nodes['q'].spawn(read(), 'read')
            e.run(at + 1)
        self.assertEqual(seen, [[ulid(1)], [ulid(1), ulid(2)]])  # stale until the 5-minute TTL from the sync


class DeletedBlocks(unittest.TestCase):
    """Review Focus 1: a block deleted while store-gateways still hold it, and while caches still describe
    it, fails the query or is served whole from the caches; it never returns partial data."""

    def setUp(self):
        self.e = CEnv()
        e = self.e
        self.series = [[LAB, 1, [-24 * H, -22 * H + 1]]]
        a = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        b = e.block('t1', ulid(2), -22 * H, -20 * H, [[LAB, 1, [-22 * H + 1]]])
        for entry in (a, b):  # uploaded hours ago: past the querier's 45-minute grace for new blocks
            entry['uploaded_at'] -= 7200
        e.index('t1', [a, b])
        e.start_all()
        e.run(e.w.now() + 60)

    def delete_block(self, uid):
        e = self.e

        async def go():
            for name in ('chunks/000001', 'index', 'meta.json'):
                await e.bucket.delete('t1/%s/%s' % (uid, name))
        e.client.spawn(go(), 'delete')
        e.run(e.w.now() + 1)

    def test_a_block_deleted_under_a_cached_listing_fails_or_retries_never_returns_partial_data(self):
        e = self.e
        self.delete_block(ulid(2))  # no query has cached its series or chunks yet
        out = e.query(end=-20 * H)
        self.assertIsInstance(out, RpcError)
        self.assertIn('consistency check', str(out))

    def test_a_block_whose_index_and_chunks_are_cached_is_served_whole_after_deletion(self):
        e = self.e
        first = e.query(end=-20 * H)
        self.assertEqual(first['series'], self.series)
        self.delete_block(ulid(2))
        out = e.query(end=-20 * H)
        self.assertEqual(out['series'], self.series)  # postings, series and chunks all cached: served whole


if __name__ == '__main__':
    unittest.main()
