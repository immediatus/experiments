"""The caching bucket: Mimir 3.2.7's `pkg/storage/tsdb/bucketcache`, in front of the object store.

Each operation a config matches is looked up in its cache first. A miss goes to the bucket and is
stored with the operation's TTL, less the time the bucket took (Iter, Exists, Get). Exists, Get and
Attributes store only when they can `add` a 15-second lock key, which a write through the caching
bucket sets before it writes and leaves in place when it deletes the entries afterwards. GetRange is
cached in 16,000-byte subranges, fetched as at most three requests. A write that does not go through
the caching bucket invalidates nothing. A cache error is a miss.

Run: python3 -m unittest discover -s tests -p test_bucketcache.py
"""
import base64
import hashlib
import unittest

import model_path  # noqa: F401
from cairn.media.bucket import BucketClient, BucketServer, NotFound
from cairn.media.bucketcache import CachingBucket, CachingBucketConfig, cache_key
from cairn.media.cache import CacheClient, CacheError, CacheServer
from cairn.rt.sim import World

MiB = 1024 * 1024
META = 't1/01ABC/meta.json'


class Env:
    def __init__(self, bucket_id='', service_time=None, **cfg):
        self.w = World(seed=1)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        args = {'service_time': service_time} if service_time else {}
        self.server = BucketServer(self.w.node('s3'), **args)
        self.cache_server = CacheServer(self.w.node('memcached'), memory=64 * MiB)
        self.q = self.w.node('q')
        self.raw = BucketClient(self.q, 's3', 30.0, attempts=10)
        self.cache = CacheClient(self.q, ['memcached'])
        self.config = CachingBucketConfig()
        self.config.cache_get('metafile', self.cache, lambda n: n.endswith('/meta.json'), cfg.get('max_size', MiB),
                              cfg.get('content_ttl', 24 * 3600), 2 * 3600, 300)
        self.config.cache_exists('metafile', self.cache, lambda n: n.endswith('/meta.json'), 2 * 3600, 300)
        self.config.cache_attributes('metafile', self.cache, lambda n: n.endswith('/meta.json'), 168 * 3600)
        self.config.cache_iter('tenants-iter', self.cache, lambda d: d == '', cfg.get('iter_ttl', 900))
        self.config.cache_get_range('chunks', self.cache, lambda n: '/chunks/' in n, 16000, self.cache,
                                    168 * 3600, 24 * 3600, 3)
        self.cb = CachingBucket(self.q, self.raw, bucket_id, self.config)
        self.gets, self.ranges = [], []
        get, get_range = self.server._get, self.server._get_range

        async def watch(caller, p):
            self.gets.append(p['key'])
            return await get(caller, p)

        async def watch_range(caller, p):
            self.ranges.append((p['offset'], p['length']))
            return await get_range(caller, p)
        self.w.nodes['s3'].serve('get', watch)
        self.w.nodes['s3'].serve('get_range', watch_range)
        self.w.run(until=1.0)

    def go(self, coro, until=None):
        out = []

        async def run():
            try:
                out.append(await coro)
            except NotFound as e:
                out.append(type(e).__name__)
        self.q.spawn(run(), 'scenario')
        self.w.run(until=until if until is not None else self.w.now() + 1.0)
        assert not self.w.errors, self.w.errors
        return out[0] if out else None

    def at(self, t, coro):
        self.w.run(until=t)
        return self.go(coro)

    def metric(self, name, **labels):
        return sum(m[4] for m in self.w.recorder.metrics
                   if m[2] == name and all(m[3].get(k) == v for k, v in labels.items()))


class Keys(unittest.TestCase):
    def test_keys_follow_mimirs_layout_and_long_names_are_hashed(self):
        self.assertEqual(cache_key('content', '', 't1/01ABC/meta.json'), 'content:t1/01ABC/meta.json')
        self.assertEqual(cache_key('content', 'ruler', 'rules/t1/g', 'lock'), 'ruler:content:rules/t1/g:lock')
        self.assertEqual(cache_key('subrange', '', 'a/chunks/000001', '0', '16000'), 'subrange:a/chunks/000001:0:16000')
        exact = 't1/' + 'X' * 26 + '/chunks/000001'  # 43 characters: kept, as for any 2-character tenant
        self.assertEqual(cache_key('attrs', '', exact), 'attrs:' + exact)
        long = 'tenant-1/' + 'X' * 26 + '/chunks/000001'
        digest = base64.urlsafe_b64encode(hashlib.blake2b(long.encode(), digest_size=32).digest()).rstrip(b'=').decode()
        self.assertEqual(cache_key('attrs', '', long), 'attrs:' + digest)
        self.assertEqual(len(digest), 43)
        self.assertEqual(cache_key('attrs', '', 'x' * 43), 'attrs:' + 'x' * 43)


class Get(unittest.TestCase):
    def test_get_is_answered_from_the_cache_after_one_read(self):
        e = Env()
        e.go(e.raw.put(META, b'{"v":1}'))
        first = e.go(e.cb.get(META))
        second = e.go(e.cb.get(META))
        self.assertEqual(first[0], b'{"v":1}')
        self.assertEqual(second, first)  # the etag of a hit is the MD5 of its bytes, as S3's
        self.assertEqual(e.gets, [META])
        self.assertEqual(e.metric('thanos_store_bucket_cache_operation_requests_total', operation='get', config='metafile'), 2)
        self.assertEqual(e.metric('thanos_store_bucket_cache_operation_hits_total', operation='get', config='metafile'), 1)

    def test_a_missing_object_is_cached_as_missing_for_the_doesnt_exist_ttl(self):
        e = Env()
        t = e.w.now()
        self.assertEqual(e.go(e.cb.get(META)), 'NotFound')
        e.go(e.raw.put(META, b'{}'))
        self.assertEqual(e.at(t + 290, e.cb.get(META)), 'NotFound')  # a cached absence, 300 s
        self.assertEqual(e.at(t + 310, e.cb.get(META))[0], b'{}')
        self.assertEqual(e.gets, [META, META])

    def test_cached_not_exists_wins_over_cached_content(self):
        e = Env()
        e.go(e.raw.put(META, b'{}'))
        e.go(e.cb.get(META))
        e.go(e.cache.set(cache_key('exists', '', META), b'false', 300))
        self.assertEqual(e.go(e.cb.get(META)), 'NotFound')
        self.assertEqual(e.gets, [META])

    def test_an_object_over_max_item_size_is_served_but_not_cached(self):
        e = Env(max_size=100)
        e.go(e.raw.put(META, b'x' * 200))
        for _ in range(2):
            self.assertEqual(len(e.go(e.cb.get(META))[0]), 200)
        self.assertEqual(e.gets, [META, META])

    def test_the_content_ttl_runs_from_when_the_read_started(self):
        slow = Env(content_ttl=10, service_time=lambda rng, op, size: 4.0 if op == 'get' else 0.0)
        slow.go(slow.raw.put(META, b'{}'), until=slow.w.now() + 10)
        t = slow.w.now()
        slow.go(slow.cb.get(META), until=t + 5)     # the read takes 4 s: cached for the 6 s left
        slow.at(t + 7, slow.cb.get(META))            # a hit
        slow.at(t + 12, slow.cb.get(META))           # 12 s after the first read began: expired
        self.assertEqual(len(slow.gets), 2)


class Iter(unittest.TestCase):
    def test_iter_is_cached_for_its_ttl_and_never_invalidated(self):
        e = Env(iter_ttl=900)
        e.go(e.raw.put('t1/x', b''))
        t = e.w.now()
        self.assertEqual(e.go(e.cb.iter('')), ['t1/'])
        e.go(e.cb.put('t2/x', b''))  # through the caching bucket: an Iter entry is not invalidated
        self.assertEqual(e.at(t + 890, e.cb.iter('')), ['t1/'])
        self.assertEqual(e.at(t + 905, e.cb.iter('')), ['t1/', 't2/'])


    def test_a_listing_with_lookup_off_reads_the_bucket_and_still_stores_its_result(self):
        """Source: CachingBucket.Iter skips the lookup when cache lookup is disabled in the context, and
        stores the listing either way (caching_bucket.go Iter; the ruler's WithCacheDisabled)."""
        e = Env(iter_ttl=900)
        e.go(e.raw.put('t1/x', b''))
        t = e.w.now()
        self.assertEqual(e.go(e.cb.iter('')), ['t1/'])
        e.go(e.raw.put('t2/x', b''))
        self.assertEqual(e.go(e.cb.iter('', lookup=False)), ['t1/', 't2/'])
        e.go(e.raw.put('t3/x', b''))
        self.assertEqual(e.at(t + 100, e.cb.iter('')), ['t1/', 't2/'])  # the uncached listing was stored


class Invalidation(unittest.TestCase):
    def test_a_write_through_the_caching_bucket_invalidates_its_entries(self):
        e = Env()
        e.go(e.raw.put(META, b'{"v":1}'))
        e.go(e.cb.get(META))
        e.go(e.cb.put(META, b'{"v":2}'))
        self.assertEqual(e.go(e.cb.get(META))[0], b'{"v":2}')
        t = e.w.now()
        e.at(t + 20, e.cb.get(META))   # the lock has expired: cached again
        e.go(e.cb.delete(META))
        self.assertEqual(e.go(e.cb.get(META)), 'NotFound')

    def test_exists_and_attributes_read_during_a_writes_lock_are_not_stored(self):
        e = Env()
        self.assertFalse(e.go(e.cb.exists(META)))
        t = e.w.now()
        e.go(e.cb.put(META, b'{}'))
        self.assertTrue(e.at(t + 3, e.cb.exists(META)))
        self.assertEqual(e.go(e.cb.attributes(META))['size'], 2)
        e.go(e.raw.put(META, b'{"v":2}'))   # behind the caching bucket's back
        e.go(e.raw.delete(META))
        self.assertFalse(e.at(t + 10, e.cb.exists(META)))
        self.assertIsNone(e.go(e.cb.attributes(META)))

    def test_a_read_during_the_lock_is_not_stored(self):
        e = Env()
        e.go(e.raw.put(META, b'{"v":1}'))
        e.go(e.cb.get(META))
        t = e.w.now()
        e.go(e.cb.put(META, b'{"v":2}'))
        for dt in (2, 7, 13):  # the write's lock holds for 15 s: every read goes to the bucket
            self.assertEqual(e.at(t + dt, e.cb.get(META))[0], b'{"v":2}')
        before = len(e.gets)
        e.at(t + 16, e.cb.get(META))  # the lock expired: this read stores, and sets its own lock
        e.at(t + 17, e.cb.get(META))
        self.assertEqual(len(e.gets), before + 1)

    def test_a_write_that_bypasses_it_leaves_entries_until_their_ttl(self):
        e = Env(content_ttl=600)
        e.go(e.raw.put(META, b'{"v":1}'))
        t = e.w.now()
        e.go(e.cb.get(META))
        e.go(e.raw.put(META, b'{"v":2}'))  # the compactor writes without the caching bucket
        e.go(e.raw.delete(META))
        self.assertEqual(e.at(t + 590, e.cb.get(META))[0], b'{"v":1}')
        self.assertEqual(e.at(t + 605, e.cb.get(META)), 'NotFound')


class Exists(unittest.TestCase):
    def test_exists_caches_both_answers_under_their_own_ttls(self):
        e = Env()
        t = e.w.now()
        self.assertFalse(e.go(e.cb.exists(META)))
        e.go(e.raw.put(META, b'{}'))
        self.assertFalse(e.at(t + 290, e.cb.exists(META)))
        self.assertTrue(e.at(t + 305, e.cb.exists(META)))
        e.go(e.raw.delete(META))
        self.assertTrue(e.at(t + 305 + 7190, e.cb.exists(META)))
        self.assertFalse(e.at(t + 305 + 7205, e.cb.exists(META)))


class Attributes(unittest.TestCase):
    def test_attributes_are_cached_for_their_whole_ttl(self):
        e = Env()
        e.go(e.raw.put(META, b'{}'))
        t = e.w.now()
        first = e.go(e.cb.attributes(META))
        e.go(e.raw.put(META, b'{"changed": true}'))
        self.assertEqual(e.at(t + 168 * 3600 - 10, e.cb.attributes(META)), first)
        self.assertEqual(e.at(t + 168 * 3600 + 10, e.cb.attributes(META))['size'], len(b'{"changed": true}'))


class GetRange(unittest.TestCase):
    KEY = 't1/01ABC/chunks/000001'
    DATA = bytes(i % 251 for i in range(100000))

    def test_get_range_fetches_only_missing_subranges(self):
        e = Env()
        e.go(e.raw.put(self.KEY, self.DATA))
        self.assertEqual(e.go(e.cb.get_range(self.KEY, 0, 20000)), self.DATA[:20000])
        self.assertEqual(e.go(e.cb.get_range(self.KEY, 10000, 40000)), self.DATA[10000:50000])
        self.assertEqual(e.go(e.cb.get_range(self.KEY, 95000, 10000)), self.DATA[95000:])
        self.assertEqual(e.ranges, [(0, 32000), (32000, 32000), (80000, 32000)])
        self.assertEqual(e.go(e.cb.get_range(self.KEY, 0, 100000)), self.DATA)
        self.assertEqual(e.ranges[3:], [(64000, 16000)])  # only [64000, 80000) was missing
        self.assertEqual(e.go(e.cb.get_range(self.KEY, 100000, 10)), b'')  # past the end: nothing
        self.assertEqual(e.metric('thanos_store_bucket_cache_getrange_requested_bytes_total', config='chunks'),
                         20000 + 40000 + 5000 + 100000)

    def test_missing_subranges_are_merged_to_at_most_three_requests(self):
        e = Env()
        e.go(e.raw.put(self.KEY, self.DATA))
        for k in (1, 3, 5):
            e.go(e.cb.get_range(self.KEY, k * 16000, 16000))
        del e.ranges[:]
        self.assertEqual(e.go(e.cb.get_range(self.KEY, 0, 100000)), self.DATA)
        # 0, 2, 4 and 6 are missing: four requests are too many, so gaps of one subrange merge
        self.assertEqual(e.ranges, [(0, 112000)])

    def test_attributes_for_ranges_are_read_once(self):
        e = Env()
        e.go(e.raw.put(self.KEY, self.DATA))
        heads = []
        head = e.server._head

        async def watch(caller, p):
            heads.append(p['key'])
            return await head(caller, p)
        e.w.nodes['s3'].serve('head', watch)
        for off in (0, 50000, 90000):
            e.go(e.cb.get_range(self.KEY, off, 100))
        self.assertEqual(heads, [self.KEY])


class Failures(unittest.TestCase):
    def test_a_cache_timeout_is_a_miss_not_a_failure(self):
        e = Env()
        e.go(e.raw.put(META, b'{}'))
        e.w.net.block('q', 'memcached')
        t = e.w.now()
        for _ in range(2):
            self.assertEqual(e.go(e.cb.get(META))[0], b'{}')
        self.assertEqual(e.go(e.cb.get_range(GetRange.KEY, 0, 10)), 'NotFound')
        self.assertEqual(e.gets, [META, META])
        self.assertLess(e.w.now() - t, 30.0)

    def test_a_failed_invalidation_leaves_the_write_done(self):
        e = Env()
        e.w.net.block('q', 'memcached')
        t = e.w.now()
        done = []

        async def write():
            await e.cb.put(META, b'{"v":2}')
            done.append(e.w.now() - t)
        e.go(write(), until=t + 10)
        self.assertGreater(done[0], 2 * 3 * 3 * 0.2)  # every set and delete times out, three times over
        e.w.net.unblock('q', 'memcached')
        self.assertEqual(e.go(e.raw.get(META))[0], b'{"v":2}')
        # three lock attempts and three delete attempts, each 3 sets or deletes timing out at 200 ms
        self.assertEqual(e.cb.stats['invalidation_failures'], 2)

    def test_invalidation_waits_between_its_three_attempts_and_not_after_the_last(self):
        # dskit's Backoff.Wait counts the retry first and sleeps only while retries remain, so three
        # failed attempts wait twice: [10, 20) ms, then [20, 40) ms. A third wait would add [40, 80) ms.
        e = Env()
        attempts = []

        async def fails():
            attempts.append(e.w.now())
            raise CacheError('down')
        t = e.w.now()
        out = []

        async def run():
            out.append(await e.cb._with_retries(fails))
            out.append(e.w.now() - t)
        e.go(run())
        self.assertEqual(len(attempts), 3)
        self.assertFalse(out[0])
        self.assertGreaterEqual(out[1], 0.030)
        self.assertLess(out[1], 0.060)


if __name__ == '__main__':
    unittest.main()
