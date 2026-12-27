"""The bucket's drivers and its condition (modes design, Section 2, blocks bucket).

`bucket.latency` moves the medium's service time and `bucket.load` stands for the other systems that
share the bucket's prefixes (pooling). The condition is the medium's own: request capacity left on every
prefix. Drivers come from the scenario side; the bucket component never sees a level.

Run: python3 -m unittest discover -s tests
"""
import math
import unittest

import model_path  # noqa: F401
from cairn.media.bucket import BucketClient, BucketServer, SlowDown
from cairn.rt.sim import World
from cairn.scenario.media import bucket_capacity_margin, bucket_host, bucket_options, register_media_drivers, start_bucket_load


def run(latency=0, load=0, seed=4, limits=(100, 200), watch=False):
    w = World(seed=seed)
    register_media_drivers(w)
    w.drivers.set('bucket.latency', latency)
    w.drivers.set('bucket.load', load)
    w.net.latency(lambda rng, src, dst: 0.001)
    s3 = bucket_host(w, 's3')
    server = BucketServer(s3, rate_limits=limits, **bucket_options(w, 's3'))
    start_bucket_load(w, server, prefixes=['blocks'])
    c = w.node('c')
    client = BucketClient(c, 's3', timeout=10.0)
    if watch:
        w.monitor('bucket-capacity', kind='state', medium='bucket', period=0.05,
                  margin=lambda: bucket_capacity_margin(server))
    out = {'times': [], 'slowdowns': 0}

    async def foreground():
        for i in range(400):  # 10 writes a second for 40 s: a tenth of the write limit
            start = w.now()
            try:
                await client.put('blocks/%d' % i, b'x')
            except SlowDown:
                out['slowdowns'] += 1
            out['times'].append(w.now() - start)
            await c.sleep(0.1)
    c.spawn(foreground(), 'fg')
    w.run(until=42)
    w.end()
    assert not w.errors, w.errors
    out['world'] = w
    return out


class BucketDrivers(unittest.TestCase):
    def test_registered_with_kinds_and_levels(self):
        w = World(seed=1)
        register_media_drivers(w)
        cat = {d.name: d for d in w.drivers.catalog()}
        self.assertEqual(cat['bucket.latency'].kinds, ('state',))
        self.assertEqual(cat['bucket.load'].kinds, ('state',))
        self.assertEqual({cat[n].medium for n in ('bucket.latency', 'bucket.load')}, {'bucket'})

    def test_level_zero_draws_nothing_and_changes_nothing(self):
        a, b = run(), run()
        self.assertEqual(a['world'].trace_hash(), b['world'].trace_hash())
        self.assertEqual(a['world'].drivers.streams_used(), [])
        self.assertEqual(a['slowdowns'], 0)

    def test_latency_driver_slows_service_and_replays(self):
        base, slow = run(), run(latency=2)
        median = lambda xs: sorted(xs)[len(xs) // 2]  # noqa: E731
        self.assertGreater(median(slow['times']), median(base['times']) + 0.005)
        self.assertEqual(slow['world'].trace_hash(), run(latency=2)['world'].trace_hash())

    def test_neighbours_load_makes_a_correct_client_slow_down(self):
        # the foreground client stays at a tenth of the limit throughout; only the shared prefix fills.
        # At level 3 the prefix is oversubscribed by 5%, so its one-second burst allowance lasts about 20 s
        self.assertEqual(run(load=1)['slowdowns'], 0)
        self.assertGreater(run(load=3)['slowdowns'], 0)

    def test_capacity_condition_cracks_under_load(self):
        calm, loaded = run(watch=True), run(load=3, watch=True)
        self.assertEqual(calm['world'].cracks(), [])
        cracks = loaded['world'].cracks()
        self.assertTrue(cracks)
        self.assertEqual({(c.kind, c.medium) for c in cracks}, {('state', 'bucket')})


class ServiceTime(unittest.TestCase):
    """E2: first-byte latency, in a normal or a degraded state that switches over time, plus size over
    per-connection throughput."""

    def test_size_adds_its_transfer_time(self):
        def draw(size):
            w = World(seed=3)
            register_media_drivers(w)
            w.drivers.set('bucket.latency', 2)
            return bucket_options(w, 's3')['service_time'](None, 'get', size)
        throughput = World_params('bucket.latency', 2)['throughput']
        self.assertAlmostEqual(draw(50_000_000) - draw(0), 50_000_000 / throughput, places=9)

    def test_slow_requests_come_in_spells(self):
        # a degraded spell makes neighbouring requests slow together: the lag-one autocorrelation of the
        # log latency is well above zero, where independent draws would give about zero. Six hours hold
        # only a few spells, so the claim is made over an ensemble of seeds, never one.
        def lag_one(seed):
            w = World(seed=seed)
            register_media_drivers(w)
            w.drivers.set('bucket.latency', 2)
            service = bucket_options(w, 's3')['service_time']
            a = w.node('a')
            logs = []

            async def probe():
                for _ in range(6 * 3600):
                    logs.append(math.log(service(None, 'get', 0)))
                    await a.sleep(1.0)
            a.spawn(probe(), 'probe')
            w.run()
            mean = sum(logs) / len(logs)
            dev = [x - mean for x in logs]
            return sum(x * y for x, y in zip(dev, dev[1:])) / sum(x * x for x in dev)
        values = [lag_one(seed) for seed in range(10)]
        self.assertGreater(sum(values) / len(values), 0.2, values)

def World_params(name, level):
    w = World(seed=0)
    register_media_drivers(w)
    return w.drivers.catalog_entry(name).levels[level]


if __name__ == '__main__':
    unittest.main()
