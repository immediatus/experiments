"""Memory, garbage collection and the OOM kill (audit B2), after the Go runtime's collector.

A process's heap holds live bytes (retained) and garbage (allocated and no longer live). A collection
starts when the heap reaches the goal, live-at-last-mark * (1 + GOGC/100), at least 4 MB * GOGC/100,
and at most GOMEMLIMIT when one is set. The mark phase scans the live bytes at `scan_rate` bytes per
CPU-second on 25% of the host's cores, beside the application, and its CPU counts against the quota;
when it ends the heap is the live bytes plus what was allocated during the mark. A heap past the
container's memory limit is killed by the OOM killer, as a process crash.

Run: python3 -m unittest discover -s tests
"""
import random
import unittest

import model_path  # noqa: F401
from tally.rt.api import RpcTimeout, RpcUnavailable
from tally.rt.sim import World

MB = 2 ** 20


def host(seed=1, cores=4.0, quota=None, **memory):
    w = World(seed=seed)
    w.configure_cpu('a', cores=cores, quota=quota)
    w.configure_memory('a', **memory)
    return w, w.node('a')


class Collector(unittest.TestCase):
    def test_cycle_frequency_is_allocation_over_the_gogc_headroom(self):
        # steady state: live L, allocation rate A; a cycle every L * GOGC/100 / A seconds
        live, rate, horizon = 100 * MB, 50 * MB, 100.0
        counts = []
        for seed in range(30):
            w, a = host(seed, scan_rate=1e12)
            rng = random.Random(seed)

            async def work(rng=rng):
                a.retain(live)
                while w.now() < horizon:
                    await a.sleep(rng.expovariate(100.0))
                    await a.compute(0.0, alloc=rng.expovariate(1 / (rate / 100.0)))
            a.spawn(work(), 'work')
            w.run(until=horizon)
            counts.append(len(w.memory_stats('a')['cycles']))
        expected = 1 + rate * horizon / live  # the first cycle runs when the live set is retained
        observed = sum(counts) / len(counts)
        self.assertLess(abs(observed - expected) / expected, 0.10, (observed, expected))

    def test_the_mark_phase_takes_a_quarter_of_the_cores(self):
        # 1 GB live at 1 GB per CPU-second: one CPU-second of marking at 0.25 cores, so 4 s
        w, a = host(cores=1.0, scan_rate=1e9)
        done = []

        async def job():
            await a.compute(1.5)
            done.append(w.now())
        a.retain(1e9)
        a.spawn(job(), 'job')
        w.run()
        self.assertEqual([tuple(round(t, 9) for t in c) for c in w.memory_stats('a')['cycles']], [(0.0, 4.0)])
        self.assertEqual([round(t, 9) for t in done], [2.0])  # 1.5 CPU-seconds at 0.75 cores

    def test_marking_counts_against_the_quota(self):
        w, a = host(cores=2.0, quota=0.1, scan_rate=1e9)
        a.retain(0.2e9)  # 0.2 CPU-seconds of marking

        async def job():
            await a.compute(1.0)
        a.spawn(job(), 'job')
        w.run()
        stats = w.cpu_stats('a')
        self.assertAlmostEqual(stats['usage'], 1.2, places=6)
        self.assertGreater(stats['nr_throttled'], 0)

    def test_released_bytes_are_reclaimed_by_the_next_cycle(self):
        w, a = host(scan_rate=1e12)

        async def work():
            a.retain(100 * MB)
            await a.sleep(1)
            a.release(60 * MB)
            await a.compute(0.0, alloc=100 * MB)  # reaches the goal of 200 MB
        a.spawn(work(), 'w')
        w.run()
        stats = w.memory_stats('a')
        self.assertEqual(len(stats['cycles']), 2)
        self.assertEqual((stats['live'], stats['heap']), (40 * MB, 40 * MB))

    def test_small_heaps_collect_at_the_four_megabyte_floor(self):
        # goal = max(live * (1 + GOGC/100), 4 MB * GOGC/100). With 1 MB live the goal is 4 MB, so
        # allocations of 0.5 MB collect at the 6th, 12th and 18th, leaving 1 + 2 * 0.5 MB. A floor
        # applied before the multiplier (8 MB) would collect at the 6th and 20th only.
        w, a = host(scan_rate=1e12)

        async def work():
            a.retain(1 * MB)
            for _ in range(20):
                await a.sleep(0.001)  # apart in time, so no allocation lands inside a mark phase
                await a.compute(0.0, alloc=0.5 * MB)
        a.spawn(work(), 'w')
        w.run()
        stats = w.memory_stats('a')
        self.assertEqual((len(stats['cycles']), stats['heap']), (3, 2 * MB))

    def test_no_memory_configured_means_no_collector(self):
        w = World(seed=1)
        a = w.node('a')

        async def work():
            a.retain(10 ** 12)
            await a.compute(0.0, alloc=10 ** 12)
            a.release(10 ** 12)
        a.spawn(work(), 'w')
        w.run()
        self.assertEqual((w.memory_stats('a'), w.ooms, w.errors), (None, [], []))


class OutOfMemory(unittest.TestCase):
    def churn(self, **memory):
        w, a = host(scan_rate=1e12, limit=200 * MB, **memory)

        async def work():
            a.retain(120 * MB)
            for _ in range(100):
                await a.sleep(0.1)
                await a.compute(0.0, alloc=10 * MB)
        a.spawn(work(), 'w')
        w.run()
        return w

    def test_gogc_headroom_past_the_container_limit_is_killed(self):
        # live 120 MB fits in 200 MB, but GOGC=100 lets the heap grow to 240 MB before collecting
        w = self.churn()
        self.assertEqual([(round(t, 9), n) for t, n in w.ooms], [(0.9, 'a')])
        self.assertFalse(w.nodes['a'].alive)

    def test_a_memory_limit_below_the_container_limit_prevents_it(self):
        w = self.churn(memlimit=180 * MB)
        self.assertEqual(w.ooms, [])
        self.assertGreater(len(w.memory_stats('a')['cycles']), 10)

    def test_an_oom_kill_resets_the_callers(self):
        w, a = host(scan_rate=1e12, limit=100 * MB)
        b = w.node('b')
        out = []

        async def hog(caller, payload):
            a.retain(200 * MB)
            await a.sleep(10)
            return {}
        a.serve('hog', hog)

        async def call():
            try:
                await b.rpc('a', 'hog', {}, 5.0)
            except (RpcTimeout, RpcUnavailable) as e:
                out.append(type(e).__name__)
        b.spawn(call(), 'c')
        w.run()
        self.assertEqual(out, ['RpcUnavailable'])
        self.assertEqual(len(w.ooms), 1)

    def test_a_restarted_process_starts_with_an_empty_heap(self):
        w, a = host(scan_rate=1e12, limit=100 * MB)
        a.retain(200 * MB)
        w.run()
        rt = w.restart('a', lambda rt: _idle(rt))
        w.run()
        self.assertTrue(rt.alive)
        self.assertEqual(w.memory_stats('a')['live'], 10 * MB)  # its own, not the 200 MB of the killed process

    def test_a_dead_process_stops_marking(self):
        # a mark of 1 GB at 1 GB per CPU-second on one core runs 4 s; the process dies at 1 s. Its
        # successor's work must get the whole core, not three quarters of it
        w, a = host(cores=1.0, scan_rate=1e9)
        a.retain(1e9)
        w.run(until=1.0)
        w.crash('a')
        done = []

        async def main(rt):
            await rt.compute(1.0)
            done.append(w.now())
        w.restart('a', main)
        w.run()
        self.assertEqual([round(t, 9) for t in done], [2.0])


async def _idle(rt):
    rt.retain(10 * MB)


if __name__ == '__main__':
    unittest.main()
