"""The store-gateway's three caches (v4), as Mimir 3.2.7 wires them (`bucket_stores.go:101-123`).

- **Index cache** (`indexcache/remote.go`). Postings per label pair and series per ref are kept for the
  block's span rounded up to the hour (`BlockTTL`), and expanded postings per matcher set for 7 days.
  A query looks up expanded postings, then the postings it lacks, then the series, and reads from the
  bucket only what the cache misses.
- **Chunks cache.** Through the caching bucket, in 16,000-byte subranges, with the chunks object's
  attributes in the metadata cache behind an in-process LRU.
- **Metadata cache.** Through the caching bucket: tenant listings, bucket index, block metadata.
Without caches, v2's read path is unchanged.

Run: python3 -m unittest discover -s tests -p test_store_gateway_caches.py
"""
import base64
import hashlib
import unittest

import model_path  # noqa: F401
from tally import blockfmt
from tally.components import indexcache
from tally.media.bucket import BucketClient
from tally.media.bucketcache import CachingBucket
from tally.media.cache import CacheServer
from test_store_gateway import LAB, Env, H, ulid

MiB = 1024 * 1024
STRIPES = [[LAB, 5, [-24 * H, -23 * H]], [[['__name__', 'm'], ['pod', 'q']], 5, [-24 * H]]]
CACHES = {'index_cache': ['mc-index'], 'metadata_cache': ['mc-meta'], 'chunks_cache': ['mc-chunks']}


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


class CachedEnv(Env):
    def __init__(self, caches=CACHES, **params):
        super().__init__(start=False, **dict(caches, **params))
        self.cache = {name: CacheServer(self.w.node(name), memory=64 * MiB) for name in ('mc-index', 'mc-meta', 'mc-chunks')}

    def keys(self, server):
        c = self.cache[server]
        return sorted(k for k in list(c.items) if c._live(k, c._clock()) is not None)


class Keys(unittest.TestCase):
    def test_keys_follow_mimirs_formats(self):
        self.assertEqual(indexcache.postings_key('t1', 'B', 'pod', 'p'), 'P2:t1:B:' + b64(b'pod:p'))
        long = ('instance', 'x' * 40)
        self.assertEqual(indexcache.postings_key('t1', 'B', *long),
                         'P2:t1:B:' + b64(hashlib.blake2b(b'instance:' + b'x' * 40, digest_size=32).digest()))
        exact = ('instance', 'x' * 23)  # 'instance:' + 23 = 32 bytes: kept
        self.assertEqual(indexcache.postings_key('t1', 'B', *exact), 'P2:t1:B:' + b64(b'instance:' + b'x' * 23))
        self.assertEqual(indexcache.series_key('t1', 'B', 4096), 'S:t1:B:4096')
        mkey = b'job=a\x00pod=p\x00'
        self.assertEqual(indexcache.matchers_key({'pod': 'p', 'job': 'a'}), mkey.decode())
        self.assertEqual(indexcache.expanded_postings_key('t1', 'B', mkey.decode()),
                         'E2:t1:B:' + b64(hashlib.blake2b(mkey, digest_size=32).digest()) + ':worst-case0.8')

    def test_block_ttl_is_the_span_rounded_up_to_the_hour_and_seven_days_from_a_day(self):
        self.assertEqual(indexcache.block_ttl(0, 2 * H), 2 * 3600)
        self.assertEqual(indexcache.block_ttl(0, 2 * H + 1), 3 * 3600)
        self.assertEqual(indexcache.block_ttl(0, H // 2), 3600)
        self.assertEqual(indexcache.block_ttl(0, 23 * H), 23 * 3600)
        self.assertEqual(indexcache.block_ttl(0, 24 * H), 7 * 24 * 3600)


class ReadPath(unittest.TestCase):
    def setUp(self):
        self.e = CachedEnv()
        e = self.e
        b = e.block('t1', ulid(1), -24 * H, -22 * H, STRIPES)
        e.index('t1', [b])
        e.start_all()
        e.run(100)

    def test_a_repeated_query_reads_no_index_range_from_the_bucket(self):
        e = self.e
        first = e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        before = len(e.ranges)
        second = e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        self.assertEqual(second, first)
        self.assertEqual(e.ranges[before:], [])  # expanded postings, series and chunks all from the caches

    def test_a_new_matcher_set_reads_only_the_postings_the_cache_lacks(self):
        e = self.e
        e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        before = len(e.ranges)
        out = e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p', '__name__': 'm'})
        self.assertEqual(out['series'], [[LAB, 5, [-24 * H, -23 * H]]])
        self.assertEqual([(off, n) for _, k, off, n in e.ranges[before:]], [self.span(('__name__', 'm'))])

    def test_a_repeated_matcher_set_is_answered_from_expanded_postings(self):
        e = self.e
        e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        e.cache['mc-index'].delete(indexcache.postings_key('t1', ulid(1), 'pod', 'p'))
        before = len(e.ranges)
        e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        self.assertEqual(e.ranges[before:], [])

    def span(self, pair):
        index, _ = blockfmt.write(STRIPES)
        toc = blockfmt.toc(index)
        return blockfmt.postings_table(index[toc['postings_table']:-blockfmt.TOC_LEN])[pair]

    def test_postings_of_a_two_hour_block_expire_after_two_hours(self):
        e = self.e
        e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        p = indexcache.postings_key('t1', ulid(1), 'pod', 'p')
        x = indexcache.expanded_postings_key('t1', ulid(1), indexcache.matchers_key({'pod': 'p'}))
        self.assertIn(p, e.keys('mc-index'))
        e.run(e.w.now() + 2 * 3600 - 30)
        self.assertIn(p, e.keys('mc-index'))
        e.run(e.w.now() + 60)
        self.assertNotIn(p, e.keys('mc-index'))
        self.assertIn(x, e.keys('mc-index'))  # 7 days

    def test_chunks_come_from_the_chunks_cache_and_attributes_from_the_metadata_cache(self):
        e = self.e
        e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        chunks = 't1/%s/chunks/000001' % ulid(1)
        self.assertTrue(any(k.startswith('subrange:') for k in e.keys('mc-chunks')))
        self.assertIn('attrs:' + b64(hashlib.blake2b(chunks.encode(), digest_size=32).digest()), e.keys('mc-meta'))
        self.assertIn('attrs:t1/%s/index' % ulid(1), e.keys('mc-meta'))  # read at sync for the index-header
        self.assertIn('iter:', e.keys('mc-meta'))                        # the tenants listing
        self.assertIn('content:t1/bucket-index.json.gz', e.keys('mc-meta'))

    def test_concurrent_identical_queries_share_one_expanded_postings_lookup(self):
        e = self.e
        before = len(e.ranges)
        out = []

        async def ask():
            out.append(await e.client.rpc('sg1', 'store_series', {
                'tenant': 't1', 'matchers': {'pod': 'p'}, 'start': -100 * H, 'end': 0, 'blocks': [ulid(1)]}, 30.0))
        for _ in range(2):
            e.client.spawn(ask(), 'ask')
        e.run(e.w.now() + 5)
        self.assertEqual(out[0], out[1])
        index_reads = [k for _, k, _, _ in e.ranges[before:] if k.endswith('/index')]
        # one postings read, shared; each query then reads its own series (the first's stores are
        # asynchronous, so the second misses too), as in Mimir
        self.assertEqual(len(index_reads), 3)


class Strategy(unittest.TestCase):
    def test_a_large_posting_list_is_left_out_when_a_small_one_bounds_the_series(self):
        # worst-case: pod=p selects 1 series, so at most 512 bytes of series; job=a's 1.2 MB list is not
        # fetched, and job=a is applied to the series instead
        e = CachedEnv()
        stripes = [[[['__name__', 'm'], ['job', 'a'], ['pod', 'p']], 1, [-24 * H]],
                   [[['__name__', 'm'], ['job', 'b'], ['pod', 'p']], 1, [-24 * H]]]
        stripes += [[[['__name__', 'm'], ['job', 'a'], ['pod', 'q%d' % k]], 100000, [-24 * H]] for k in range(3)]
        b = e.block('t1', ulid(1), -24 * H, -22 * H, stripes)
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        before = len(e.ranges)
        out = e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p', 'job': 'a'})
        self.assertEqual([s[0] for s in out['series']], [stripes[0][0]])
        postings = [length for _, k, _, length in e.ranges[before:] if k.endswith('/index')][0]
        self.assertLess(postings, 100 * 1024)


    def test_the_metric_name_group_is_fetched_even_when_it_is_the_largest(self):
        e = CachedEnv()
        stripes = [[[['__name__', 'm'], ['job', 'a'], ['pod', 'p']], 1, [-24 * H]]]
        stripes += [[[['__name__', 'm'], ['job', 'a'], ['pod', 'q%d' % k]], 100000, [-24 * H]] for k in range(3)]
        b = e.block('t1', ulid(1), -24 * H, -22 * H, stripes)
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        index, _ = blockfmt.write(stripes)
        toc = blockfmt.toc(index)
        table = blockfmt.postings_table(index[toc['postings_table']:-blockfmt.TOC_LEN])
        before = len(e.ranges)
        out = e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p', 'job': 'a', '__name__': 'm'})
        self.assertEqual([s[0] for s in out['series']], [stripes[0][0]])
        reads = [(off, off + n) for _, k, off, n in e.ranges[before:] if k.endswith('/index')]
        name, job = table[('__name__', 'm')], table[('job', 'a')]
        self.assertTrue(any(s <= name[0] and name[0] + name[1] <= t for s, t in reads))  # __name__=m was fetched
        self.assertFalse(any(s <= job[0] < t for s, t in reads))                         # job=a was not


class Unchanged(unittest.TestCase):
    def test_without_caches_the_v2_read_path_is_unchanged(self):
        e = CachedEnv(caches={})
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        sg = e.sg['sg1']
        self.assertIsInstance(sg.bucket, BucketClient)
        self.assertIsNone(sg.index_cache)
        e.series('sg1', 't1', [ulid(1)])
        self.assertEqual([e.keys(n) for n in ('mc-index', 'mc-meta', 'mc-chunks')], [[], [], []])

    def test_with_caches_the_bucket_is_the_caching_bucket_with_the_empty_id(self):
        e = CachedEnv()
        e.start_all()
        for name in sorted(e.w.nodes):  # the World never runs: stopping each node closes coroutines that never started
            self.addCleanup(e.w.crash, name)
        self.assertIsInstance(e.sg['sg1'].bucket, CachingBucket)
        self.assertEqual(e.sg['sg1'].bucket.bucket_id, '')


if __name__ == '__main__':
    unittest.main()
