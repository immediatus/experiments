"""The CPU (audit B1): work costs processor time, so service slows as load rises.

Each node has a processor-sharing CPU with a number of cores and an optional CFS-style quota: at most
`quota` CPU-seconds in each `period`, after which every job on the node waits for the next period.
Validated against M/M/1 processor sharing, whose mean response time is E[S] / (1 - rho).

Run: python3 -m unittest discover -s tests
"""
import random
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World


def ps_mean_response(seed, rho, mean_work=0.1, jobs=3000):
    w = World(seed=seed)
    a = w.node('a')
    w.configure_cpu('a', cores=1.0)
    rng = random.Random(seed)
    rate = rho / mean_work
    times = []

    async def job(work):
        start = w.now()
        await a.compute(work)
        times.append(w.now() - start)

    async def arrivals():
        for _ in range(jobs):
            await a.sleep(rng.expovariate(rate))
            a.spawn(job(rng.expovariate(1 / mean_work)), 'job')
    a.spawn(arrivals(), 'arrivals')
    w.run()
    w.end()
    assert not w.errors, w.errors
    kept = times[jobs // 10:]  # drop the warm-up
    return sum(kept) / len(kept)


class ProcessorSharing(unittest.TestCase):
    def test_mm1_ps_mean_response_matches_theory(self):
        for rho in (0.5, 0.8):
            means = [ps_mean_response(seed, rho) for seed in range(30)]
            observed = sum(means) / len(means)
            expected = 0.1 / (1 - rho)
            self.assertLess(abs(observed - expected) / expected, 0.10, (rho, observed, expected))

    def test_jobs_share_the_cores(self):
        w = World(seed=1)
        a = w.node('a')
        w.configure_cpu('a', cores=2.0)
        done = {}

        async def job(name, work):
            await a.compute(work)
            done[name] = w.now()
        for i in range(4):
            a.spawn(job(i, 1.0), 'j%d' % i)
        w.run()
        # four equal jobs on two cores: each runs at half speed and all finish at 2 s
        self.assertEqual(sorted(round(t, 9) for t in done.values()), [2.0, 2.0, 2.0, 2.0])

    def test_a_cancelled_job_leaves_the_cpu_at_once(self):
        w = World(seed=1)
        a = w.node('a')
        w.configure_cpu('a', cores=1.0)
        done = []

        async def job(work):
            await a.compute(work)
            done.append(w.now())
        a.spawn(job(1.0), 'stays')
        leaver = a.spawn(job(5.0), 'leaves')
        w.run(until=0.5)
        leaver.cancel()
        w.run()
        w.end()
        # 0 to 0.5 s at half speed (0.25 done), then alone at full speed for the remaining 0.75
        self.assertEqual([round(t, 9) for t in done], [1.25])
        self.assertEqual([type(e).__name__ for _, e in w.errors], [])

    def test_quota_throttles_every_period(self):
        w = World(seed=1)
        a = w.node('a')
        w.configure_cpu('a', cores=2.0, quota=0.1, period=0.1)  # one core's worth on a two-core node
        done = []

        async def job():
            await a.compute(1.0)
            done.append(w.now())
        for i in range(4):
            a.spawn(job(), 'j%d' % i)
        w.run()
        stats = w.cpu_stats('a')
        # 4 CPU-seconds at a quota of 0.1 CPU-seconds per 0.1 s period. In each period the two cores use
        # the quota in its first 0.05 s and wait out the other 0.05 s. The 40th period finishes the work
        # at 3.9 + 0.05 s with no job left to throttle, so 39 periods were throttled.
        self.assertEqual([round(t, 6) for t in done], [3.95] * 4)
        self.assertAlmostEqual(stats['usage'], 4.0, places=6)
        self.assertEqual(stats['nr_throttled'], 39)
        self.assertAlmostEqual(stats['throttled_time'], 39 * 0.05, places=6)

    def test_no_cpu_configured_means_work_is_free(self):
        # a node without a configured CPU keeps Milestone 1's behaviour: compute costs no time
        w = World(seed=1)
        a = w.node('a')
        out = []

        async def job():
            await a.compute(3.0)
            out.append(w.now())
        a.spawn(job(), 'j')
        w.run()
        self.assertEqual(out, [0.0])



def overlap(episodes, start, end):
    return sum(max(0.0, min(e, end) - max(s, start)) for s, e, _ in episodes)


class Steal(unittest.TestCase):
    """cpu.steal: a noisy neighbour on the hypervisor takes a share of the host's cores in episodes."""

    def test_work_progresses_at_the_unstolen_capacity(self):
        for seed in range(10):
            w = World(seed=seed)
            w.drivers.set('cpu.steal', 3)
            a = w.node('a')
            w.configure_cpu('a', cores=1.0)
            done = []

            async def job():
                await a.compute(1800.0)
                done.append(w.now())
            a.spawn(job(), 'job')
            w.run()
            episodes = w.steal_episodes('a', done[0])
            share = w.drivers.params('cpu.steal')['share']
            stolen = share * overlap(episodes, 0.0, done[0])
            self.assertAlmostEqual(done[0] - stolen, 1800.0, places=6)
            if episodes:
                break
        else:
            self.fail('no steal episode in ten seeds')

    def test_long_run_capacity_matches_the_episode_share(self):
        # alternating renewal: the share of time in an episode is mean / (1 / rate + mean)
        params = World(seed=0).drivers.catalog_entry('cpu.steal').levels[2]
        busy = params['mean'] / (1 / params['rate'] + params['mean'])
        expected = 1.0 - params['share'] * busy
        horizon = 20 * 3600.0
        rates = []
        for seed in range(30):
            w = World(seed=seed)
            w.drivers.set('cpu.steal', 2)
            a = w.node('a')
            w.configure_cpu('a', cores=1.0)

            async def job():
                await a.compute(horizon)  # more than can finish: measure what was done by the horizon
            a.spawn(job(), 'job')
            w.run(until=horizon)
            rates.append(w.cpu_stats('a')['usage'] / horizon)
        observed = sum(rates) / len(rates)
        self.assertLess(abs(observed - expected) / (1 - expected), 0.10, (observed, expected))

    def test_level_zero_steals_nothing_and_draws_nothing(self):
        w = World(seed=1)
        a = w.node('a')
        w.configure_cpu('a', cores=1.0)
        a.spawn(_work(a, 5.0), 'job')
        w.run()
        self.assertEqual((w.now(), w.drivers.streams_used()), (5.0, []))


async def _work(a, cpu):
    await a.compute(cpu)


if __name__ == '__main__':
    unittest.main()
