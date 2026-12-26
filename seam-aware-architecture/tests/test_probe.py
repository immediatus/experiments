"""Part 3: Definition 9 on a single-server medium. A square-wave probe of amplitude u on a medium at utilization rho0:
the steady-state rise in delay, the bias of the slope it implies, and seeded runs that measure precision and risk."""
import math
import unittest

import model_path  # noqa: F401
from incidence.probe import probe_runs, run_square_wave, signal, slope, slope_bias


class Exact(unittest.TestCase):

    def test_the_rise_in_mean_delay_is_the_difference_of_the_two_steady_states(self):
        self.assertAlmostEqual(signal(0.6, 0.2), 1 / 0.2 - 1 / 0.4, places=12)

    def test_the_local_slope_is_one_over_the_square_of_the_spare_share(self):
        self.assertAlmostEqual(slope(0.6), 1 / 0.16, places=12)

    def test_the_bias_is_the_implied_slope_less_the_local_slope_and_grows_to_the_knee(self):
        self.assertAlmostEqual(slope_bias(0.6, 0.2), signal(0.6, 0.2) / 0.2 - slope(0.6), places=12)
        self.assertAlmostEqual(slope_bias(0.6, 0.2), 0.2 / (0.16 * 0.2), places=12)
        biases = [slope_bias(0.6, u / 100) for u in range(1, 40)]
        self.assertEqual(biases, sorted(biases))

    def test_a_probe_to_or_past_saturation_is_refused(self):
        with self.assertRaises(ValueError):
            signal(0.6, 0.4)


class SquareWave(unittest.TestCase):

    def test_without_a_probe_both_halves_wait_as_the_steady_state_says(self):
        run = run_square_wave(0.5, 0.0, period=200.0, cycles=400, seed=1)
        on = sum(c['on'] for c in run) / len(run)
        off = sum(c['off'] for c in run) / len(run)
        self.assertAlmostEqual(on, 2.0, delta=0.15)
        self.assertAlmostEqual(off, 2.0, delta=0.15)

    def test_a_probe_raises_the_on_half(self):
        run = run_square_wave(0.5, 0.2, period=400.0, cycles=200, seed=1)
        diff = sum(c['on'] - c['off'] for c in run) / len(run)
        self.assertGreater(diff, 0.5)
        self.assertLess(diff, signal(0.5, 0.2) + 0.3)

    def test_the_warm_up_periods_are_dropped_and_the_clock_runs_on(self):
        cold = run_square_wave(0.7, 0.1, 50.0, 3, seed=5, warm=0)
        warm = run_square_wave(0.7, 0.1, 50.0, 2, seed=5, warm=1)
        self.assertEqual(warm, cold[1:])

    def test_runs_are_seeded(self):
        self.assertEqual(run_square_wave(0.5, 0.1, 100.0, 5, 3), run_square_wave(0.5, 0.1, 100.0, 5, 3))
        self.assertNotEqual(run_square_wave(0.5, 0.1, 100.0, 5, 3), run_square_wave(0.5, 0.1, 100.0, 5, 4))


class Runs(unittest.TestCase):

    def test_precision_and_risk_from_replicated_probes(self):
        r = probe_runs(0.6, 0.1, period=200.0, cycles=10, limit=10.0, runs=60, seed=1)
        self.assertEqual(set(r), {'mean_slope', 'rmse', 'risk', 'mean_rise', 'detected'})
        self.assertGreater(r['rmse'], 0)
        self.assertTrue(0 <= r['risk'] <= 1)

    def test_the_summary_is_built_from_the_seeded_runs(self):
        rho0, u, limit = 0.7, 0.15, 6.0
        runs = [run_square_wave(rho0, u, 100.0, 4, 2 * 100003 + i) for i in range(3)]
        rises = [sum(c['on'] - c['off'] for c in r) / 4 for r in runs]
        slopes = [x / u for x in rises]
        over = sum(c['on'] > limit for r in runs for c in r)
        want = {'mean_slope': sum(slopes) / 3, 'mean_rise': sum(rises) / 3, 'risk': over / 12,
                'rmse': math.sqrt(sum((x - slope(rho0)) ** 2 for x in slopes) / 3)}
        detected = 0
        for r, rise in zip(runs, rises, strict=True):
            diffs = [c['on'] - c['off'] for c in r]
            sd = math.sqrt(sum((d - rise) ** 2 for d in diffs) / 3)
            detected += rise > 2 * sd / 2
        want['detected'] = detected / 3
        got = probe_runs(rho0, u, 100.0, 4, limit, 3, seed=2)
        for key, value in want.items():
            self.assertAlmostEqual(got[key], value, places=12, msg=key)
        self.assertNotEqual(over, sum(c['off'] > limit for r in runs for c in r))

    def test_a_probe_is_detected_when_its_rise_clears_two_standard_errors_of_its_cycles(self):
        rho0, u, cycles, runs = 0.6, 0.08, 6, 40
        detected = 0
        for i in range(runs):
            diffs = [c['on'] - c['off'] for c in run_square_wave(rho0, u, 200.0, cycles, 7 * 100003 + i)]
            mean = sum(diffs) / cycles
            sd = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (cycles - 1))
            detected += mean > 2 * sd / math.sqrt(cycles)
        self.assertTrue(0 < detected < runs)
        self.assertAlmostEqual(probe_runs(rho0, u, 200.0, cycles, 10.0, runs, seed=7)['detected'], detected / runs)

    def test_a_larger_probe_is_detected_more_often(self):
        small = probe_runs(0.6, 0.02, 200.0, 10, 10.0, 60, seed=1)
        large = probe_runs(0.6, 0.2, 200.0, 10, 10.0, 60, seed=1)
        self.assertLess(small['detected'], large['detected'])

    def test_a_larger_probe_takes_more_risk(self):
        small = probe_runs(0.6, 0.05, 200.0, 10, 10.0, 60, seed=1)
        large = probe_runs(0.6, 0.3, 200.0, 10, 10.0, 60, seed=1)
        self.assertLess(small['risk'], large['risk'])


if __name__ == '__main__':
    unittest.main()
