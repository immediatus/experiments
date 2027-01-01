"""The object store medium: S3 semantics as documented, over rt.

Strong read-after-write and list consistency. Conditional writes as S3 documents them:
of concurrent conditional writes to one key the first to finish succeeds and the rest get 412; a delete
that completes before a conditional write finishes makes that write fail with 409. Per-prefix request
limits answer "slow down". Objects survive a crash once acknowledged, and a crash never leaves a torn
object.

Run: python3 -m unittest discover -s tests
"""
import tempfile
import unittest

import model_path  # noqa: F401
from cairn.media.bucket import BucketClient, BucketServer, Conflict, InvalidRange, NotFound, PreconditionFailed, SlowDown
from cairn.rt.api import RpcTimeout, RpcUnavailable
from cairn.rt.real import RealCluster
from cairn.rt.sim import World
from cairn.scenario.media import bucket_host

# a device whose every access takes a millisecond, so crashes land between the steps of a put
STEPS = {'latency': 0.001, 'iops': 1e6, 'bandwidth': 1e12}


class Env:
    """One bucket node and two client nodes in simulation."""

    def __init__(self, seed=1, **server_args):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: 0.002)
        self.s3 = bucket_host(self.w, 's3')
        self.server_args = server_args
        self.server = BucketServer(self.s3, **server_args)
        self.c1, self.c2 = self.w.node('c1'), self.w.node('c2')
        self.b1 = BucketClient(self.c1, 's3', timeout=5.0)
        self.b2 = BucketClient(self.c2, 's3', timeout=5.0)
        self.out = []

    def go(self, rt, coro):
        rt.spawn(coro, 'scenario')
        self.w.run()
        self.w.end()
        assert not self.w.errors, self.w.errors

    def attempt(self, coro):
        """Run a client call, logging its result or the type of its error."""
        async def run():
            try:
                self.out.append(await coro)
            except (NotFound, PreconditionFailed, Conflict, SlowDown, InvalidRange, RpcTimeout, RpcUnavailable) as e:
                self.out.append(type(e).__name__)
        return run()


class Semantics(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def test_round_trip_and_etag(self):
        e = self.e

        async def run():
            t1 = await e.b1.put('t/a', b'one')
            data, t2 = await e.b1.get('t/a')
            t3 = await e.b1.put('t/a', b'two')
            e.out.extend([data, t1 == t2, t3 != t1, await e.b1.head('t/a') == t3, await e.b1.head('t/none')])
        e.go(e.c1, run())
        self.assertEqual(e.out, [b'one', True, True, True, None])

    def test_get_missing_is_not_found(self):
        e = self.e
        e.go(e.c1, e.attempt(e.b1.get('nope')))
        self.assertEqual(e.out, ['NotFound'])

    def test_if_match_with_stale_etag_fails(self):
        e = self.e

        async def run():
            old = await e.b1.put('k', b'1')
            await e.b2.put('k', b'2')
            try:
                await e.b1.put('k', b'3', if_match=old)
            except PreconditionFailed:
                e.out.append('412')
            e.out.append((await e.b1.get('k'))[0])
        e.go(e.c1, run())
        self.assertEqual(e.out, ['412', b'2'])

    def test_if_match_on_missing_key_is_not_found(self):
        e = self.e
        e.go(e.c1, e.attempt(e.b1.put('k', b'1', if_match='abc')))
        self.assertEqual(e.out, ['NotFound'])

    def test_delete_is_idempotent_and_visible_at_once(self):
        e = self.e

        async def run():
            await e.b1.put('k', b'1')
            await e.b1.delete('k')
            await e.b1.delete('k')
            e.out.append(await e.b2.head('k'))
            e.out.append(await e.b2.list_all(''))
        e.go(e.c1, run())
        self.assertEqual(e.out, [None, []])

    def test_listing_is_lexicographic_and_paginated(self):
        e = self.e
        keys = ['p/%04d' % i for i in range(2500)] + ['q/x', 'o/y']

        async def run():
            for k in reversed(keys):
                await e.b1.put(k, b'')
            page, token = await e.b1.list('p/')
            e.out.append((len(page), page[0], page[-1], token))
            page2, token2 = await e.b1.list('p/', start_after=token, max_keys=5)
            e.out.append((page2, token2))
            e.out.append(len(await e.b1.list_all('p/')))
            e.out.append(await e.b1.list_all('') == sorted(keys))
        e.go(e.c1, run())
        self.assertEqual(e.out[0], (1000, 'p/0000', 'p/0999', 'p/0999'))
        self.assertEqual(e.out[1], (['p/1000', 'p/1001', 'p/1002', 'p/1003', 'p/1004'], 'p/1004'))
        self.assertEqual(e.out[2:], [2500, True])

    def test_large_object(self):
        e = self.e
        blob = bytes(range(256)) * 4096  # 1 MiB

        async def run():
            await e.b1.put('big', blob)
            e.out.append((await e.b1.get('big'))[0] == blob)
        e.go(e.c1, run())
        self.assertEqual(e.out, [True])


class ConcurrentWrites(unittest.TestCase):
    """Races between writes, each with its own service times (no shared fixture)."""

    def test_concurrent_if_none_match_first_to_finish_wins(self):
        # service time grows with size: c2 starts first with the larger object, c1's write finishes first
        e = Env(service_time=lambda rng, op, size: 0.010 if size == 1 else 0.050)

        async def slow():
            e.out.append(('c2', await _resolve(e.b2.put('lock', b'xx', if_none_match=True))))

        async def fast():
            await e.c1.sleep(0.001)
            e.out.append(('c1', await _resolve(e.b1.put('lock', b'x', if_none_match=True))))
        e.c2.spawn(slow(), 's')
        e.go(e.c1, fast())
        self.assertEqual(sorted(e.out), [('c1', 'ok'), ('c2', 'PreconditionFailed')])
        data = []

        async def read():
            data.append((await e.b1.get('lock'))[0])
        e.go(e.c1, read())
        self.assertEqual(data, [b'x'])

    def test_delete_completing_first_makes_conditional_write_conflict(self):
        e = Env(service_time=lambda rng, op, size: 0.050 if op == 'put' else 0.0)

        async def setup():
            await e.b1.put('k', b'1')
        e.go(e.c1, setup())

        async def deleter():
            await e.c2.sleep(0.010)
            await e.b2.delete('k')
        e.c2.spawn(deleter(), 'd')
        e.go(e.c1, e.attempt(e.b1.put('k', b'2', if_none_match=True)))
        self.assertEqual(e.out, ['Conflict'])


async def _resolve(coro):
    try:
        await coro
        return 'ok'
    except (NotFound, PreconditionFailed, Conflict, SlowDown, RpcTimeout, RpcUnavailable) as e:
        return type(e).__name__


class RateLimits(unittest.TestCase):
    def test_slow_down_past_the_prefix_limit_but_not_across_prefixes(self):
        e = Env(rate_limits=(10, 20))
        counts = {}

        async def burst(prefix, n):
            for i in range(n):
                r = await _resolve(e.b1.put('%s/%d' % (prefix, i), b''))
                counts[(prefix, r)] = counts.get((prefix, r), 0) + 1
        # 15 writes in about 30 ms to prefix a, 8 to prefix b: a exceeds its 10 per second, b does not
        e.c1.spawn(burst('a', 15), 'a')
        e.go(e.c1, burst('b', 8))
        self.assertEqual(counts[('a', 'ok')], 10)
        self.assertEqual(counts[('a', 'SlowDown')], 5)
        self.assertEqual(counts[('b', 'ok')], 8)

    def test_capacity_refills_over_time(self):
        e = Env(rate_limits=(10, 20))
        results = []

        async def run():
            for i in range(12):
                results.append(await _resolve(e.b1.put('a/%d' % i, b'')))
            await e.c1.sleep(1.0)
            results.append(await _resolve(e.b1.put('a/late', b'')))
        e.go(e.c1, run())
        self.assertEqual(results.count('SlowDown'), 2)
        self.assertEqual(results[-1], 'ok')

    def test_the_burst_allowance_is_a_parameter(self):
        for burst, admitted in ((1.0, 10), (2.0, 20), (0.5, 5)):
            e = Env(rate_limits=(10, 20), burst=burst)
            results = []

            async def run():
                for i in range(25):
                    results.append(await _resolve(e.b1.put('a/%d' % i, b'')))
            e.go(e.c1, run())
            self.assertEqual(results.count('ok'), admitted, burst)


class ClientRetries(unittest.TestCase):
    """minio-go's retry, as Mimir's S3 client runs it (`MaxRetries` unset, so 10 attempts): a SlowDown,
    a 5xx or a network error is retried after a full-jitter wait, uniform up to min(1 s, 200 ms x 2^i).
    `attempts=1`, minio-go's way to disable retries, gives the bare wire behaviour."""

    def test_a_retrying_client_rides_out_a_transient_slowdown(self):
        e = Env(rate_limits=(1.0, 1.0))  # one write a second, a burst of one
        retrying = BucketClient(e.c1, 's3', timeout=5.0, attempts=10)
        out = []

        async def go():
            await e.c1.sleep(5.0)
            await e.b1.put('p/a', b'x')  # takes the prefix's token
            for client, key in ((e.b2, 'p/b'), (retrying, 'p/c')):
                try:
                    await client.put(key, b'x')
                    out.append('ok')
                except SlowDown:
                    out.append('SlowDown')
        e.c1.spawn(go(), 'probe')
        e.w.run(until=30)
        self.assertEqual(out, ['SlowDown', 'ok'])
        self.assertGreater(retrying.stats['attempts'], 1)

    def test_ten_attempts_then_the_error_within_the_capped_waits(self):
        e = Env(rate_limits=(1e-9, 1e-9))
        retrying = BucketClient(e.c1, 's3', timeout=5.0, attempts=10)
        out = []

        async def go():
            await e.c1.sleep(5.0)
            t0 = e.c1.monotonic()
            try:
                await retrying.put('k', b'x')
            except SlowDown:
                out.append(e.c1.monotonic() - t0)
        e.c1.spawn(go(), 'probe')
        e.w.run(until=60)
        self.assertEqual(len(out), 1)
        self.assertEqual(retrying.stats['attempts'], 10)
        self.assertLess(out[0], 0.2 + 0.4 + 0.8 + 6 * 1.0 + 10 * 0.01)

    def test_answers_that_are_not_transient_are_not_retried(self):
        e = Env()
        retrying = BucketClient(e.c1, 's3', timeout=5.0, attempts=10)
        out = []

        async def go():
            await e.c1.sleep(5.0)
            try:
                await retrying.get('missing')
            except NotFound:
                out.append('NotFound')
        e.c1.spawn(go(), 'probe')
        e.w.run(until=30)
        self.assertEqual(out, ['NotFound'])
        self.assertEqual(retrying.stats['attempts'], 1)

class Scaling(unittest.TestCase):
    """E1: sustained throttling on a prefix raises its capacity after a delay, as AWS describes."""

    def run_hot(self, scaling):
        e = Env(rate_limits=(10, 20), scaling=scaling)
        e.w.net.bandwidth(None)
        slow = []

        async def one(i):
            if await _resolve(e.b1.put('hot/%d' % i, b'')) == 'SlowDown':
                slow.append(e.w.now())

        async def load():
            for i in range(15 * 200):  # 15 writes a second for 200 s against a limit of 10
                e.c1.spawn(one(i), 'put')
                await e.c1.sleep(1 / 15)
        e.go(e.c1, load())
        return slow

    def test_sustained_throttling_scales_the_prefix_after_a_delay(self):
        slow = self.run_hot({'after': 10.0, 'delay': 60.0, 'factor': 2.0})
        # throttling starts once the one-second burst is spent (about 2 s); after 10 s of it the
        # prefix is scheduled to scale, and 60 s later it doubles to 20 a second
        self.assertTrue(any(t < 60 for t in slow))
        self.assertEqual([t for t in slow if t > 80], [])

    def test_without_scaling_the_prefix_stays_throttled(self):
        slow = self.run_hot(None)
        self.assertTrue(any(t > 150 for t in slow))


class ObjectAttributes(unittest.TestCase):
    """HeadObject's Last-Modified: the server's clock when it started writing the object, kept
    with the object, so a restart reports the same time."""

    def test_head_object_reports_last_modified_when_the_write_started(self):
        e = Env()

        async def run():
            await e.c1.sleep(100.0)
            await e.b1.put('t/a', b'one')
            e.out.append((await e.b1.attributes('t/a'), e.s3.wall()))
        e.go(e.c1, run())
        attrs, now = e.out[0]
        self.assertEqual(attrs['size'], 3)
        self.assertEqual(attrs['etag'], e.server._index['t/a'][0])
        self.assertLessEqual(attrs['last_modified'], now)
        self.assertGreater(attrs['last_modified'], now - 0.01)

    def test_an_overwrite_moves_last_modified(self):
        e = Env()

        async def run():
            await e.b1.put('t/a', b'one')
            first = (await e.b1.attributes('t/a'))['last_modified']
            await e.c1.sleep(50.0)
            await e.b1.put('t/a', b'two')
            e.out.append((await e.b1.attributes('t/a'))['last_modified'] - first)
        e.go(e.c1, run())
        self.assertAlmostEqual(e.out[0], 50.0, delta=0.05)

    def test_a_missing_key_has_no_attributes(self):
        e = Env()

        async def run():
            e.out.append(await e.b1.attributes('t/none'))
        e.go(e.c1, run())
        self.assertEqual(e.out, [None])

    def test_last_modified_survives_a_restart(self):
        e = Env()

        async def run():
            await e.c1.sleep(10.0)
            await e.b1.put('k', b'v')
            e.out.append(await e.b1.attributes('k'))
        e.go(e.c1, run())
        e.w.crash('s3', host=True)
        e.w.restart('s3', lambda rt: BucketServer.start(rt))
        e.w.run()

        async def again():
            e.out.append(await e.b1.attributes('k'))
            e.out.append((await e.b1.get('k'))[0])
        e.go(e.c1, again())
        self.assertEqual(e.out[1], e.out[0])
        self.assertEqual(e.out[2], b'v')

class Delimiter(unittest.TestCase):
    """ListObjectsV2 with Delimiter '/': keys below the next '/' roll up into one common prefix, which
    counts once toward MaxKeys; objstore's Iter returns objects and prefixes of one level, in order."""

    def fill(self, e, keys):
        async def run():
            for k in keys:
                await e.b1.put(k, b'x')
        e.go(e.c1, run())

    def test_iter_returns_one_level(self):
        e = Env()
        self.fill(e, ['t1/A/meta.json', 't1/A/index', 't1/B/meta.json', 't1/bucket-index.json.gz', 't2/C/meta.json'])

        async def run():
            e.out.append(await e.b1.iter(''))
            e.out.append(await e.b1.iter('t1/'))
        e.go(e.c1, run())
        self.assertEqual(e.out, [['t1/', 't2/'], ['t1/A/', 't1/B/', 't1/bucket-index.json.gz']])

    def test_a_common_prefix_counts_once_toward_a_page(self):
        e = Env()
        self.fill(e, ['p/%02d/%d' % (i, j) for i in range(5) for j in range(3)])

        async def run():
            page = await e.b1.list('p/', max_keys=2, delimiter='/')
            e.out.append(page)
            e.out.append(await e.b1.list('p/', start_after=page[1], max_keys=2, delimiter='/'))
            e.out.append(await e.b1.iter('p/'))
        e.go(e.c1, run())
        self.assertEqual(e.out[0], (['p/00/', 'p/01/'], 'p/01/'))
        self.assertEqual(e.out[1], (['p/02/', 'p/03/'], 'p/03/'))
        self.assertEqual(e.out[2], ['p/%02d/' % i for i in range(5)])

    def test_without_a_delimiter_listing_is_unchanged(self):
        e = Env()
        self.fill(e, ['a/1', 'a/b/2'])

        async def run():
            e.out.append(await e.b1.list_all('a/'))
        e.go(e.c1, run())
        self.assertEqual(e.out, [['a/1', 'a/b/2']])

class RangeReads(unittest.TestCase):
    """GetObject with a Range header (RFC 9110 byte ranges, as S3 documents them): the bytes asked for,
    clipped at the end of the object; a first byte past the end is 416 InvalidRange."""

    def test_get_range_returns_the_bytes_and_clips_past_the_end(self):
        e = Env()

        async def run():
            await e.b1.put('k', bytes(range(100)))
            e.out.append(await e.b1.get_range('k', 10, 5))
            e.out.append(await e.b1.get_range('k', 95, 16000))
        e.go(e.c1, run())
        self.assertEqual(e.out, [bytes(range(10, 15)), bytes(range(95, 100))])

    def test_get_range_past_the_end_is_invalid_range_and_a_missing_key_not_found(self):
        e = Env()

        async def run():
            await e.b1.put('k', b'abc')
        e.go(e.c1, run())
        for coro in (e.b1.get_range('k', 3, 10), e.b1.get_range('none', 0, 10)):
            e.go(e.c1, e.attempt(coro))
        self.assertEqual(e.out, ['InvalidRange', 'NotFound'])

    def test_a_range_read_is_a_get_that_transfers_only_its_bytes(self):
        seen = []
        e = Env(service_time=lambda rng, op, size: seen.append((op, size)) or 0.0)

        async def run():
            await e.b1.put('k', b'x' * 1000)
            await e.b1.get_range('k', 900, 500)
        e.go(e.c1, run())
        self.assertEqual(seen, [('put', 1000), ('get', 100)])
        gets = [m for m in e.w.recorder.metrics if m[2] == 'bucket_requests' and m[3].get('op') == 'get']
        self.assertEqual(len(gets), 1)


class ServiceTimeSees(unittest.TestCase):
    def test_the_size_each_operation_transfers(self):
        seen = []
        e = Env(service_time=lambda rng, op, size: seen.append((op, size)) or 0.0)

        async def run():
            await e.b1.put('k', b'x' * 1000)
            await e.b1.get('k')
            await e.b1.head('k')
        e.go(e.c1, run())
        self.assertEqual(seen, [('put', 1000), ('get', 1000), ('head', 0)])


class Durability(unittest.TestCase):
    def test_acknowledged_objects_survive_a_crash(self):
        e = Env()

        async def run():
            await e.b1.put('k', b'v')
        e.go(e.c1, run())
        e.w.crash('s3', host=True)
        e.w.restart('s3', lambda rt: BucketServer.start(rt))
        e.w.run()
        e.go(e.c1, e.attempt(e.b1.get('k')))
        self.assertEqual(e.out[0][0], b'v')

    def test_a_crash_never_leaves_a_torn_object(self):
        # crash at many points during a put of a large object; the key is absent or whole
        blob = b'z' * 100_000
        for k in range(40):
            e = Env(seed=k)
            e.w.disk_profile(STEPS, host='s3')
            e.c1.spawn(e.attempt(e.b1.put('k', blob)), 'put')
            e.w.run(until=0.002 + k * 0.0004)
            e.w.crash('s3', host=True)
            e.w.restart('s3', lambda rt: BucketServer.start(rt))
            e.w.run()
            e.out.clear()
            e.go(e.c1, e.attempt(e.b1.get('k')))
            self.assertIn(e.out[0] if e.out[0] == 'NotFound' else e.out[0][0], ('NotFound', blob), k)

    def test_restarted_server_starts_clean_of_partial_uploads(self):
        e = Env()
        e.w.disk_profile(STEPS, host='s3')
        e.c1.spawn(e.attempt(e.b1.put('k', b'v' * 1000)), 'put')
        e.w.run(until=0.0035)
        e.w.crash('s3')
        e.w.restart('s3', lambda rt: BucketServer.start(rt))
        e.w.run()
        self.assertEqual(e.w.disks['s3'].list('tmp/'), [])


class RealMode(unittest.TestCase):
    def test_same_semantics_in_real_mode(self):
        with tempfile.TemporaryDirectory(prefix='cairn-bucket-') as base:
            cluster = RealCluster(base, seed=1)
            s3 = cluster.node('s3')
            cluster.spawn(s3, BucketServer.start(s3), 'main')
            c = cluster.node('c')
            client = BucketClient(c, 's3', timeout=5.0)
            out = []

            async def run():
                await client.put('t/a', b'one')
                out.append(await _resolve(client.put('t/a', b'x', if_none_match=True)))
                out.append((await client.get('t/a'))[0])
                out.append(await client.list_all('t/'))
                await client.delete('t/a')
                out.append(await _resolve(client.get('t/a')))
            cluster.spawn(c, run(), 'run')
            cluster.run(30.0, until=lambda: len(out) == 4)
            cluster.close()
            self.assertEqual(cluster.errors, [])
            self.assertEqual(out, ['PreconditionFailed', b'one', ['t/a'], 'NotFound'])


if __name__ == '__main__':
    unittest.main()
