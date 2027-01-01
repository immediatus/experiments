"""The cache medium: a memcached-like server and the sharding client Mimir's dskit library provides.

Server behaviour is memcached 1.6's, read from its source:
- memory comes in 1 MiB pages that slab classes claim as they fill;
- each class has its own segmented LRU (HOT, WARM, COLD), and an item must be hit twice to be protected;
- items expire on the server's whole-second clock;
- slab automove shifts pages from the class whose items are oldest to one that is evicting.

Client behaviour is dskit's:
- keys go to servers by jump hash over a naturally sorted server list;
- a get of more than 100 keys is split into batches, at most 100 of them in flight;
- sets go through a bounded queue served by a fixed number of workers, and a full queue drops the set;
- a server that fails or times out gives misses, never an error.

Run: python3 -m unittest discover -s tests
"""
import collections
import tempfile
import unittest

import model_path  # noqa: F401
from cairn.media.cache import CacheClient, CacheError, CacheServer, LRUCache, item_size, jump_hash, key_hash, natural_key, slab_sizes
from cairn.rt.real import RealCluster
from cairn.rt.sim import World

MiB = 1024 * 1024


def server(memory=4 * MiB, **kw):
    w = World(seed=1)
    rt = w.node('cache-0')
    return w, CacheServer(rt, memory=memory, **kw)


def advance(w, to):
    w.run(until=to)


class SlabClasses(unittest.TestCase):
    def test_classes_follow_memcached_growth(self):
        # memcached 1.6 on a 64-bit build, -f 1.25 -n 48: `memcached -vv` prints these chunk sizes
        sizes = slab_sizes()
        self.assertEqual(sizes[:12], [96, 120, 152, 192, 240, 304, 384, 480, 600, 752, 944, 1184])
        self.assertEqual(sizes[-1], MiB // 2)
        self.assertEqual(len(sizes), 39)

    def test_item_size_counts_header_cas_key_and_line_ending(self):
        # 48-byte header, 8-byte CAS, key and its terminator, value and its "\r\n"
        self.assertEqual(item_size('k' * 10, 100), 48 + 8 + 10 + 1 + 100 + 2)

    def test_an_item_whose_total_exceeds_the_item_size_max_is_refused(self):
        w, s = server()
        self.assertFalse(s.store('big', b'x' * MiB, 0))  # value fits 1 MiB, the item does not
        self.assertTrue(s.store('ok', b'x' * (MiB - 200), 0))
        self.assertEqual(s.fetch(['big', 'ok']).keys(), {'ok'})


class Expiry(unittest.TestCase):
    def test_items_expire_on_the_servers_whole_second_clock(self):
        w, s = server()
        advance(w, 0.7)
        s.store('k', b'v', 5)
        advance(w, 4.98)
        self.assertIn('k', s.fetch(['k']))
        advance(w, 5.02)  # the clock ticked to 5 s after start: 4.3 s of real lifetime, not 5
        self.assertNotIn('k', s.fetch(['k']))
        self.assertEqual(s.stats()['expired'], 1)

    def test_ttl_zero_never_expires_and_a_set_replaces(self):
        w, s = server()
        s.store('k', b'one', 0)
        s.store('k', b'two', 0)
        advance(w, 1e6)
        self.assertEqual(s.fetch(['k']), {'k': b'two'})
        self.assertEqual(s.stats()['items'], 1)


class AddAndDelete(unittest.TestCase):
    """memcached 1.6 `do_store_item` (NREAD_ADD) and `process_delete_command`."""

    def test_add_stores_only_when_the_key_is_absent_or_expired(self):
        w, s = server()
        self.assertTrue(s.add('k', b'1', 2))
        self.assertFalse(s.add('k', b'2', 0))
        self.assertEqual(s.fetch(['k']), {'k': b'1'})
        advance(w, 3.0)
        self.assertTrue(s.add('k', b'3', 0))
        self.assertEqual(s.fetch(['k']), {'k': b'3'})
        s.check()

    def test_a_refused_add_refreshes_the_items_time_and_leaves_its_value(self):
        w, s = server()
        s.store('k', b'1', 0)
        advance(w, 5.0)
        before = s.items['k'].time
        self.assertFalse(s.add('k', b'2', 0))
        self.assertGreater(s.items['k'].time, before)
        self.assertEqual(s.items['k'].value, b'1')

    def test_an_add_too_large_is_refused_even_when_the_key_is_absent(self):
        w, s = server()
        self.assertFalse(s.add('big', b'x' * MiB, 0))
        self.assertEqual(s.fetch(['big']), {})

    def test_delete_removes_an_item_and_reports_a_missing_or_expired_one(self):
        w, s = server()
        s.store('k', b'1', 0)
        s.store('e', b'1', 1)
        self.assertTrue(s.delete('k'))
        self.assertEqual(s.fetch(['k']), {})
        self.assertFalse(s.delete('k'))
        advance(w, 2.0)
        self.assertFalse(s.delete('e'))
        self.assertEqual(s.stats()['items'], 0)
        s.check()


class SegmentedLru(unittest.TestCase):
    def test_items_hit_twice_survive_a_burst_that_evicts_the_rest(self):
        w, s = server(memory=4 * MiB)
        value = b'x' * 900
        for i in range(4000):  # fill the class: WARM's limit is 40% of what the class holds
            s.store('fill-%d' % i, value, 0)
        for i in range(600):
            s.store('twice-%d' % i, value, 0)
            s.store('once-%d' % i, value, 0)
        for i in range(600):
            s.fetch(['twice-%d' % i])
            s.fetch(['twice-%d' % i])
            s.fetch(['once-%d' % i])
        for i in range(12000):  # three times what memory holds, each key written once and never read
            s.store('burst-%d' % i, value, 0)
        twice = s.fetch(['twice-%d' % i for i in range(600)])
        once = s.fetch(['once-%d' % i for i in range(600)])
        self.assertEqual(len(twice), 600)
        self.assertEqual(len(once), 0)
        self.assertGreater(s.stats()['evictions'], 8000)
        s.check()


class SlabPages(unittest.TestCase):
    def fill_small(self, s, n):
        for i in range(n):
            s.store('small-%d' % i, b's' * 900, 0)

    def test_a_full_class_evicts_inside_itself_while_other_classes_keep_their_pages(self):
        w, s = server(memory=8 * MiB)
        self.fill_small(s, 8 * 885)  # every page now belongs to the 1184-byte class
        small_before = s.stats()['items']
        for i in range(40):
            s.store('large-%d' % i, b'L' * 100_000, 0)
        stats = s.stats()
        self.assertGreater(stats['evictions'], 20)  # the large class got one page, past the limit
        self.assertEqual(stats['items'] - len(s.fetch(['large-%d' % i for i in range(40)])), small_before)
        s.check()

    def test_automove_moves_pages_to_the_evicting_class_and_its_evictions_stop(self):
        w, s = server(memory=8 * MiB)
        self.fill_small(s, 8 * 885)
        evictions = []
        for second in range(60):
            advance(w, second + 0.5)
            for i in range(40):
                s.store('large-%d' % i, b'L' * 100_000, 0)
            evictions.append(s.stats()['evictions'])
            s.check()
        large = s.class_of(item_size('large-0', 100_000))
        perslab = MiB // s.classes[large].size
        # pages move until the 40 large items fit, and stop when the class stops evicting
        self.assertEqual(s.stats()['slabs_moved'], -(-40 // perslab) - 1)
        self.assertEqual(s.class_pages(large), -(-40 // perslab))
        self.assertEqual(s.class_pages(s.class_of(item_size('small-0', 900))), 8 - s.stats()['slabs_moved'])
        self.assertEqual(evictions[-1], evictions[-6])  # the 40 large items fit: no more evictions
        self.assertGreater(evictions[11], evictions[0])  # but there were, before the window filled


class Hashing(unittest.TestCase):
    def test_jump_hash_matches_the_published_algorithm(self):
        # Lamport and Veach (2014); the vectors are those of the Go implementation's tests
        self.assertEqual([jump_hash(k, n) for k, n in ((1, 1), (42, 57), (0xDEAD10CC, 1), (0xDEAD10CC, 666),
                                                         (256, 1024))], [0, 43, 0, 361, 520])
        for n in (1, 2, 7, 100):
            self.assertTrue(all(0 <= jump_hash(k, n) < n for k in range(1000)))

    def test_one_server_more_moves_one_share_of_the_keys(self):
        keys = ['key-%d' % i for i in range(10000)]
        before = [jump_hash(key_hash(k), 4) for k in keys]
        after = [jump_hash(key_hash(k), 5) for k in keys]
        moved = sum(a != b for a, b in zip(before, after)) / len(keys)
        self.assertAlmostEqual(moved, 0.2, delta=0.01)
        self.assertTrue(all(a == 4 for a, b in zip(after, before) if a != b))  # moved keys go to the new one

    def test_natural_sort_keeps_indices_when_the_tenth_server_arrives(self):
        ten = ['cache-%d' % i for i in range(10)]
        self.assertEqual(sorted(ten + ['cache-10'], key=natural_key)[-1], 'cache-10')
        w = World(seed=1)
        a = CacheClient(w.node('q'), ten)
        b = CacheClient(w.node('q2'), ten + ['cache-10'])
        keys = ['key-%d' % i for i in range(10000)]
        moved = sum(a.server_for(k) != b.server_for(k) for k in keys) / len(keys)
        self.assertAlmostEqual(moved, 1 / 11, delta=0.01)


class Cluster:
    def __init__(self, n=3, latency=0.0005, **client_kw):
        self.w = World(seed=1)
        self.w.net.latency(lambda rng, src, dst: latency)
        self.names = ['cache-%d' % i for i in range(n)]
        self.servers = {}
        for name in self.names:
            self.servers[name] = CacheServer(self.w.node(name), memory=64 * MiB)
        self.q = self.w.node('q')
        self.client = CacheClient(self.q, self.names, **client_kw)
        self.out = []

    def go(self, coro, until=None):
        self.q.spawn(coro, 'scenario')
        self.w.run(until=until)
        assert not self.w.errors, self.w.errors


class Client(unittest.TestCase):
    def test_round_trip_through_the_servers_the_keys_hash_to(self):
        c = Cluster()
        keys = ['k%d' % i for i in range(50)]

        async def run():
            for k in keys:
                c.client.set_async(k, k.encode(), 60)
            await c.q.sleep(1.0)
            c.out.append(await c.client.get_multi(keys + ['absent']))
        c.go(run())
        self.assertEqual(c.out[0], {k: k.encode() for k in keys})
        for name, s in c.servers.items():
            self.assertEqual(s.stats()['items'], sum(c.client.server_for(k) == name for k in keys))

    def test_a_down_server_gives_misses_within_the_timeout_and_no_error(self):
        c = Cluster()
        keys = ['k%d' % i for i in range(30)]

        async def run():
            for k in keys:
                c.client.set_async(k, b'v', 60)
            await c.q.sleep(1.0)
            c.w.crash('cache-1', host=True)
            t0 = c.q.monotonic()
            hits = await c.client.get_multi(keys)
            c.out.append((set(hits), c.q.monotonic() - t0))
        c.go(run())
        hits, took = c.out[0]
        self.assertEqual(hits, {k for k in keys if c.client.server_for(k) != 'cache-1'})
        self.assertLess(took, 0.25)
        self.assertGreater(took, 0.19)

    def test_large_gets_go_in_batches_of_one_hundred(self):
        c = Cluster(n=1)

        async def run():
            await c.client.get_multi(['k%d' % i for i in range(250)])
        c.go(run())
        self.assertEqual(c.servers['cache-0'].stats()['requests'], 3)

    def test_batches_wait_for_a_free_slot(self):
        # five batches, two slots, 10 ms each way: three rounds of 20 ms
        c = Cluster(n=1, latency=0.010, max_get_multi_batch_size=10, max_get_multi_concurrency=2)

        async def run():
            t0 = c.q.monotonic()
            await c.client.get_multi(['k%d' % i for i in range(50)])
            c.out.append(c.q.monotonic() - t0)
        c.go(run())
        self.assertAlmostEqual(c.out[0], 0.060, delta=0.002)

    def test_a_full_set_queue_drops_sets(self):
        # one worker takes the first set, three wait in the buffer, the other six are dropped
        c = Cluster(n=1, max_async_concurrency=1, max_async_buffer_size=3)

        async def run():
            for i in range(10):
                c.client.set_async('k%d' % i, b'v', 60)
            await c.q.sleep(1.0)
        c.go(run())
        self.assertEqual(c.servers['cache-0'].stats()['items'], 4)
        self.assertEqual(c.client.skipped, collections.Counter({'async_buffer_full': 6}))

    def test_values_over_the_max_item_size_are_skipped_without_a_request(self):
        c = Cluster(n=1)

        async def run():
            c.client.set_async('big', b'x' * (MiB + 1), 60)
            await c.q.sleep(1.0)
        c.go(run())
        self.assertEqual(c.servers['cache-0'].stats()['requests'], 0)
        self.assertEqual(c.client.skipped, collections.Counter({'max_item_size': 1}))


    def test_set_add_and_delete_are_synchronous(self):
        c = Cluster()

        async def run():
            await c.client.set('k', b'1', 60)
            c.out.append(await c.client.get_multi(['k']))
            c.out.append(await c.client.add('k', b'2', 60))
            c.out.append(await c.client.add('n', b'2', 60))
            c.out.append(await c.client.delete('k'))
            c.out.append(await c.client.delete('k'))
            c.out.append(await c.client.get_multi(['k', 'n']))
        c.go(run())
        self.assertEqual(c.out, [{'k': b'1'}, False, True, True, False, {'n': b'2'}])

    def test_add_and_delete_on_a_down_server_raise_within_the_timeout(self):
        c = Cluster(n=1)

        async def run():
            c.w.crash('cache-0', host=True)
            for op in (c.client.add('k', b'v', 60), c.client.delete('k'), c.client.set('k', b'v', 60)):
                t0 = c.q.monotonic()
                try:
                    await op
                    c.out.append('no error')
                except CacheError:
                    c.out.append(round(c.q.monotonic() - t0, 1))
        c.go(run())
        self.assertEqual(c.out, [0.2, 0.2, 0.2])

    def test_an_add_too_large_for_the_server_errs_even_when_the_key_exists(self):
        # process_update_command allocates the item before do_store_item looks for the key:
        # SERVER_ERROR, not NOT_STORED, and the existing item is not touched
        c = Cluster(n=1, max_item_size=0)

        async def run():
            await c.client.set('k', b'1', 60)
            try:
                await c.client.add('k', b'x' * MiB, 60)
                c.out.append('no error')
            except CacheError:
                c.out.append('error')
        c.go(run())
        self.assertEqual(c.out, ['error'])

    def test_an_add_over_the_max_item_size_is_skipped_and_reports_no_error(self):
        # dskit's storeOperation returns nil when itemSizeIsAcceptable refuses the value
        c = Cluster(n=1)

        async def run():
            c.out.append(await c.client.add('big', b'x' * (MiB + 1), 60))
        c.go(run())
        self.assertEqual(c.out, [True])
        self.assertEqual(c.servers['cache-0'].stats()['requests'], 0)
        self.assertEqual(c.client.skipped, collections.Counter({'max_item_size': 1}))

    def test_ttls_are_whole_seconds_and_a_sub_second_or_over_thirty_day_ttl_is_refused(self):
        # dskit toSeconds: truncation; a non-zero TTL under a second, or one over 30 days, is ErrInvalidTTL,
        # because memcached reads 0 as "never expire" and more than 30 days as a UNIX time
        c = Cluster(n=1)

        async def run():
            c.client.set_async('half', b'v', 0.5)
            c.client.set_async('month', b'v', 31 * 86400)
            c.client.set_async('trunc', b'v', 1.9)
            c.client.set_async('forever', b'v', 0)
            await c.q.sleep(0.1)
            c.out.append(sorted(await c.client.get_multi(['half', 'month', 'trunc', 'forever'])))
            await c.q.sleep(1.5)
            c.out.append(sorted(await c.client.get_multi(['trunc', 'forever'])))
            try:
                await c.client.add('half', b'v', 0.5)
                c.out.append('no error')
            except CacheError:
                c.out.append('invalid')
        c.go(run())
        self.assertEqual(c.out, [['forever', 'trunc'], ['forever'], 'invalid'])
        self.assertEqual(c.client.failures['ErrInvalidTTL'], 3)


class InProcessLru(unittest.TestCase):
    """dskit's `WrapWithLRUCache` (cache/lru.go): a bounded in-process LRU in front of a cache client."""

    def setUp(self):
        self.c = Cluster(n=1)
        self.lru = LRUCache(self.c.q, self.c.client, max_items=2, default_ttl=100.0)

    def call(self, coro, until=None):
        out = []

        async def run():
            out.append(await coro)
        self.c.go(run(), until=until)
        return out[0]

    def test_a_backend_hit_is_answered_locally_until_the_default_ttl(self):
        c, lru = self.c, self.lru
        self.call(c.client.set('k', b'v', 3600))
        t = c.w.now()
        self.assertEqual(self.call(lru.get_multi(['k'])), {'k': b'v'})
        c.w.net.block('q', 'cache-0')
        c.w.run(until=t + 90)
        self.assertEqual(self.call(lru.get_multi(['k']), until=t + 95), {'k': b'v'})
        c.w.run(until=t + 110)
        self.assertEqual(self.call(lru.get_multi(['k']), until=t + 115), {})

    def test_the_least_recently_used_item_is_evicted_past_max_items(self):
        c, lru = self.c, self.lru
        for k in ('a', 'b'):
            lru.set_async(k, k.encode(), 3600)
        self.call(lru.get_multi(['a']))
        lru.set_async('c', b'c', 3600)     # evicts b, the least recently used
        self.call(c.client.delete('a'))
        self.call(c.client.delete('b'))
        self.assertEqual(self.call(lru.get_multi(['a', 'b', 'c'])), {'a': b'a', 'c': b'c'})

    def test_add_keeps_the_item_locally_only_when_the_backend_stored_it(self):
        c, lru = self.c, self.lru
        self.call(c.client.set('k', b'old', 3600))
        self.assertFalse(self.call(lru.add('k', b'new', 3600)))
        self.assertTrue(self.call(lru.add('j', b'new', 3600)))
        self.call(c.client.delete('j'))
        self.assertEqual(self.call(lru.get_multi(['k', 'j'])), {'k': b'old', 'j': b'new'})

    def test_delete_removes_the_item_from_both(self):
        lru = self.lru
        lru.set_async('k', b'v', 3600)
        self.call(lru.delete('k'))
        self.assertEqual(self.call(lru.get_multi(['k'])), {})

    def test_lookups_wait_for_each_other_while_one_asks_the_backend(self):
        # the LRU's mutex is held across the backend request
        c, lru = self.c, self.lru
        c.w.net.block('q', 'cache-0')
        t = c.w.now()
        done = []

        async def look(k):
            await lru.get_multi([k])
            done.append(c.w.now() - t)
        c.q.spawn(look('x'), 'a')
        c.q.spawn(look('y'), 'b')
        c.w.run(until=t + 5)
        self.assertEqual(len(done), 2)
        self.assertGreaterEqual(done[1], 2 * c.client.timeout)


class RealMode(unittest.TestCase):
    def test_same_client_and_server_in_real_mode(self):
        with tempfile.TemporaryDirectory(prefix='cairn-cache-') as base:
            cluster = RealCluster(base, seed=1)
            servers = ['cache-0', 'cache-1']
            for name in servers:
                rt = cluster.node(name)

                async def main(rt=rt):
                    CacheServer(rt, memory=8 * MiB)
                cluster.spawn(rt, main(), 'main')
            q = cluster.node('q')
            client = CacheClient(q, servers, timeout=0.5, max_get_multi_batch_size=4)
            keys = ['k%d' % i for i in range(10)]
            out = []

            async def run():
                await q.sleep(0.2)
                for k in keys:
                    client.set_async(k, k.encode(), 60)
                await q.sleep(0.3)
                out.append(await client.get_multi(keys + ['absent']))
            cluster.spawn(q, run(), 'run')
            cluster.run(30.0, until=lambda: out)
            cluster.close()
            self.assertEqual(cluster.errors, [])
            self.assertEqual(out, [{k: k.encode() for k in keys}])

if __name__ == '__main__':
    unittest.main()
