"""The disk device (audit D1): writes land in the page cache; fsync pays for the dirty bytes.

A device has an access latency, an IOPS cap and a bandwidth cap. An operation on an idle device takes
latency + size / bandwidth; operations queue only when they arrive faster than the caps allow, each
holding the device for max(1 / iops, size / bandwidth). That is an M/D/1 queue for equal operations,
whose mean wait is rho / (2 mu (1 - rho)). fsync makes durable what was written before the call, and
costs the file's dirty bytes then; data appended while it runs stays volatile.

Run: python3 -m unittest discover -s tests
"""
import random
import unittest

import model_path  # noqa: F401
from tally.rt.sim import World

MIB = 2 ** 20
PROFILE = {'latency': 0.001, 'iops': 3000.0, 'bandwidth': 125 * MIB}


def world(seed=1):
    w = World(seed=seed)
    w.disk_profile(PROFILE)
    return w, w.node('a')


class Device(unittest.TestCase):
    def test_the_default_device_is_a_cloud_volume_at_baseline(self):
        self.assertEqual(World(seed=1).disk_profile_of('a'), PROFILE)

    def test_writes_land_in_the_page_cache_at_once(self):
        w, a = world()
        out = []

        async def run():
            await a.disk.write('f', b'x' * MIB)
            await a.disk.append('f', b'y' * MIB)
            out.append(w.now())
        a.spawn(run(), 'w')
        w.run()
        self.assertEqual(out, [0.0])

    def test_fsync_costs_the_dirty_bytes(self):
        for k in (1, 2, 4):
            w, a = world()
            out = []

            async def run(k=k):
                await a.disk.write('f', b'x' * (k * MIB))
                await a.disk.fsync('f')
                out.append(w.now())
                await a.disk.fsync('f')  # clean now: one flush, no data
                out.append(w.now())
            a.spawn(run(), 'w')
            w.run()
            self.assertAlmostEqual(out[0], 0.001 + k * MIB / PROFILE['bandwidth'], places=9)
            self.assertAlmostEqual(out[1] - out[0], 0.001, places=9)

    def test_small_operations_queue_at_the_iops_cap(self):
        w, a = world()
        done = []

        async def sync(i):
            await a.disk.write('f%d' % i, b'x' * 4096)
            await a.disk.fsync('f%d' % i)
            done.append(w.now())
        for i in range(10):
            a.spawn(sync(i), 's%d' % i)
        w.run()
        # each holds the device for 1/3000 s (more than 4 KiB / 125 MiB/s), and completes after its
        # own transfer and the access latency
        expected = [k / 3000 + 4096 / PROFILE['bandwidth'] + 0.001 for k in range(10)]
        self.assertEqual([round(t, 9) for t in sorted(done)], [round(t, 9) for t in expected])

    def test_poisson_reads_wait_as_md1_predicts(self):
        size = 4096
        hold = max(1 / PROFILE['iops'], size / PROFILE['bandwidth'])
        for rho in (0.5, 0.8):
            means = []
            for seed in range(30):
                w, a = world(seed)
                rng = random.Random(seed)
                times = []

                async def read():
                    start = w.now()
                    await a.disk.read('f', 0, size)
                    times.append(w.now() - start)

                async def arrivals(rng=rng):
                    await a.disk.write('f', b'x' * size)
                    for _ in range(4000):
                        await a.sleep(rng.expovariate(rho / hold))
                        a.spawn(read(), 'r')
                a.spawn(arrivals(), 'arrivals')
                w.run()
                kept = times[400:]
                means.append(sum(kept) / len(kept))
            wait = rho * hold / (2 * (1 - rho))
            expected = wait + size / PROFILE['bandwidth'] + PROFILE['latency']
            observed = sum(means) / len(means)
            self.assertLess(abs(observed - expected) / expected, 0.05, (rho, observed, expected))

    def test_no_device_means_free_operations(self):
        w = World(seed=1)
        w.disk_profile(None)
        a = w.node('a')
        out = []

        async def run():
            await a.disk.write('f', b'x' * MIB)
            await a.disk.fsync('f')
            out.append(w.now())
        a.spawn(run(), 'w')
        w.run()
        self.assertEqual(out, [0.0])


class FsyncCoversWhatCameBefore(unittest.TestCase):
    def test_an_append_during_fsync_stays_volatile(self):
        for seed in range(20):
            w, a = world(seed)

            async def run():
                await a.disk.write('wal', b'a' * 1000)
                await a.disk.fsync_dir()
                sync = a.spawn(a_fsync(a), 'sync')
                await a.sleep(0.0001)
                await a.disk.append('wal', b'b' * 1000)  # lands while the fsync is in progress
                await sync
            a.spawn(run(), 'w')
            w.run()
            w.crash('a', host=True)
            content = w.disks['a'].read('wal')
            self.assertEqual(content[:1000], b'a' * 1000)
            self.assertLessEqual(len(content), 2000)
            if len(content) < 2000:
                break  # part of the append was lost: the fsync did not cover it
        else:
            self.fail('the appended bytes survived every crash: the fsync covered them')

    def test_fsync_follows_the_file_through_a_rename(self):
        w, a = world()
        out = []

        async def run():
            await a.disk.write('tmp', b'x' * 1000)
            sync = a.spawn(a_fsync(a, 'tmp'), 'sync')
            await a.sleep(0.0001)
            await a.disk.rename('tmp', 'final')
            await a.disk.fsync_dir()
            await sync
            out.append('done')
        a.spawn(run(), 'w')
        w.run()
        w.end()
        self.assertEqual((out, w.errors), (['done'], []))
        w.crash('a', host=True)
        self.assertEqual(w.disks['a'].read('final'), b'x' * 1000)


async def a_fsync(a, path='wal'):
    await a.disk.fsync(path)


if __name__ == '__main__':
    unittest.main()
