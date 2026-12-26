"""Two clocks per host (audit C1): the clock medium as production has it.

A host's oscillator has a frequency error that wanders (a random walk per poll interval). A time daemon
polls the time source every `poll` seconds while it is reachable. Each poll it measures the wall offset
(with measurement noise), slews toward zero at no more than `maxslew`, and learns the oscillator's
frequency. When the source is lost the learned frequency stays and the error grows with the wander.
`monotonic` runs at the disciplined rate and is never stepped; `wall` adds the boot offset and steps.
Sleeps and timeouts use monotonic seconds; timestamps others read use wall time.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from tally.rt.sim import World


def wall_errors(seed, hours, lose_source_at=None, level=2, hosts=10):
    """|wall - true| for each host, sampled hourly after the first hour."""
    w = World(seed=seed)
    w.drivers.set('clock', level)
    nodes = [w.node('h%d' % i) for i in range(hosts)]
    if lose_source_at is not None:
        for rt in nodes:
            w.time_source(rt.name, reachable=False, at=lose_source_at)
    errors = []
    for hour in range(1, hours + 1):
        w.run(until=3600.0 * hour)
        errors.append([abs(rt.wall() - w.now()) for rt in nodes])
    return errors


class Discipline(unittest.TestCase):
    def test_reachable_source_keeps_offset_within_the_noise_band(self):
        params = World(seed=0).drivers.catalog_entry('clock').levels[2]
        band = 5 * params['noise'] + 1e-4
        samples = [e for seed in range(30) for row in wall_errors(seed, 24)[1:] for e in row]
        outside = sum(e > band for e in samples) / len(samples)
        self.assertLess(outside, 0.01, (outside, band))

    def test_lost_source_lets_the_offset_grow(self):
        held, lost = [], []
        for seed in range(30):
            held.extend(wall_errors(seed, 12)[-1])
            lost.extend(wall_errors(seed, 12, lose_source_at=3600.0)[-1])
        mean = lambda xs: sum(xs) / len(xs)  # noqa: E731
        self.assertGreater(mean(lost), 10 * mean(held))
        grow6 = mean([e for s in range(30) for e in wall_errors(s, 6, lose_source_at=3600.0)[-1]])
        self.assertGreater(mean(lost), grow6)  # 11 hours without a source is worse than 5


class Structure(unittest.TestCase):
    def test_a_step_moves_wall_and_never_monotonic(self):
        w = World(seed=1)
        a = w.node('a')
        w.run(until=10)
        before = (a.wall(), a.monotonic())
        w.clock_step('a', 2.5)
        after = (a.wall(), a.monotonic())
        self.assertAlmostEqual(after[0] - before[0], 2.5, places=9)
        self.assertEqual(after[1], before[1])

    def test_no_clock_driver_means_true_time_and_no_draws(self):
        w = World(seed=1)
        a = w.node('a')
        w.run(until=123.0)
        self.assertEqual((a.wall(), a.monotonic()), (123.0, 123.0))
        self.assertEqual(w.drivers.streams_used(), [])

    def test_sleep_and_timeouts_run_in_monotonic_seconds(self):
        w = World(seed=1)
        a = w.node('a')
        w.set_clock('a', offset=10.0, drift=0.5)  # a fast clock: 1.5 monotonic seconds per true second
        out = []

        async def nap():
            start = a.monotonic()
            await a.sleep(3.0)
            out.append((a.monotonic() - start, w.now()))
        a.spawn(nap(), 'nap')
        w.run()
        self.assertAlmostEqual(out[0][0], 3.0, places=9)
        self.assertAlmostEqual(out[0][1], 2.0, places=9)

    def test_heartbeat_age_judged_across_wall_clocks(self):
        # the clock medium's time-scale mode: both parties correct, the judgement wrong
        w = World(seed=1)
        a, b = w.node('a'), w.node('b')
        w.set_clock('b', offset=70.0, drift=0.0)
        ages = []

        async def judge(caller, payload):
            ages.append(b.wall() - payload['heartbeat'])
            return {}
        b.serve('hb', judge)

        async def beat():
            await a.rpc('b', 'hb', {'heartbeat': a.wall()}, 1.0)
        a.spawn(beat(), 'beat')
        w.run()
        self.assertGreater(ages[0], 60.0)
        self.assertLess(w.now(), 0.01)

    def test_spans_and_metrics_carry_wall_time(self):
        w = World(seed=1)
        a = w.node('a')
        w.set_clock('a', offset=100.0, drift=0.0)

        async def work():
            with a.span('s'):
                await a.sleep(1)
            a.metric('m', 1)
        a.spawn(work(), 'w')
        w.run()
        span = w.recorder.spans[0]
        self.assertEqual((span['start'], span['end']), (100.0, 101.0))
        self.assertEqual(w.recorder.metrics[0][0], 101.0)

    def test_clock_replays_per_seed(self):
        self.assertEqual(wall_errors(3, 3), wall_errors(3, 3))


if __name__ == '__main__':
    unittest.main()
