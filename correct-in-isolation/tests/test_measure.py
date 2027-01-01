"""Checks the measurement functions behind the series' public-data sections: surge sizes cut from a demand series,
the Pareto tail fit with its cutoff chosen by the Kolmogorov-Smirnov distance, the steady-load rest band read
for a usage ratio, and Kubernetes label-selector matching for the chart census.

Run: python3 -m unittest discover -s tests
"""
import os
import random
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

import unittest

from draws import pareto_draw
from measure import (
    band_rests,
    cluster_bootstrap,
    ks_distance,
    lognormal_compare,
    pareto_fit,
    pareto_gof,
    pareto_mle,
    rest_ratio_range,
    selector_matches,
    surges,
)


class Surges(unittest.TestCase):
    def test_one_step_is_one_surge_sized_by_its_peak(self):
        x = [10] * 60 + [30, 50, 40] + [10] * 60
        self.assertEqual(surges(x, window=60, floor=10, threshold=2.0), [5.0])

    def test_a_baseline_below_the_floor_is_not_a_surge(self):
        x = [1] * 60 + [50] + [1] * 10
        self.assertEqual(surges(x, window=60, floor=10, threshold=2.0), [])

    def test_a_rise_below_the_threshold_is_not_a_surge(self):
        x = [10] * 60 + [19] * 5
        self.assertEqual(surges(x, window=60, floor=10, threshold=2.0), [])

    def test_two_separate_excursions_are_two_surges(self):
        x = [10] * 60 + [40] + [10] * 60 + [30]
        self.assertEqual(len(surges(x, window=60, floor=10, threshold=2.0)), 2)


class ParetoTail(unittest.TestCase):
    def draw(self, a, n, xmin=2.0, seed=1):
        rng = random.Random(seed)
        return [pareto_draw(rng, a, xmin) for _ in range(n)]

    def test_mle_recovers_the_exponent(self):
        self.assertAlmostEqual(pareto_mle(self.draw(1.5, 40000), 2.0), 1.5, delta=0.03)

    def test_cutoff_search_finds_the_start_of_the_tail(self):
        rng = random.Random(2)
        body = [2 + 3 * rng.random() for _ in range(20000)]
        fit = pareto_fit(body + self.draw(1.3, 20000, xmin=5.0, seed=3))
        self.assertAlmostEqual(fit['a'], 1.3, delta=0.08)
        self.assertGreaterEqual(fit['xmin'], 4.5)

    def test_cluster_bootstrap_brackets_the_estimate(self):
        groups = [self.draw(1.5, 200, seed=s) for s in range(60)]
        lo, hi = cluster_bootstrap(groups, 2.0, resamples=60, seed=4)
        est = pareto_mle([k for g in groups for k in g], 2.0)
        self.assertLess(lo, est)
        self.assertGreater(hi, est)



class _Counted(float):
    """A cutoff that counts how often the law is evaluated at it."""
    calls = 0

    def __truediv__(self, other):
        _Counted.calls += 1
        return float(self) / other


class KSDistance(unittest.TestCase):
    """The KS distance of a tail with repeated sizes, from the two ends of each run of equal sizes."""

    @staticmethod
    def every_point(tail, xmin, a):
        m = len(tail)
        return max(abs((i + 1) / m - (1 - (xmin / k) ** a)) for i, k in enumerate(tail))

    def test_it_equals_the_maximum_over_every_point_bit_for_bit(self):
        rng = random.Random(7)
        for _ in range(200):
            tail = sorted(rng.choice([1.0, 2.0, 3.0, 5.0, 8.0, 13.0]) * rng.choice([1, 1, 1, 2]) for _ in range(rng.randint(1, 300)))
            xmin, a = tail[0], rng.uniform(0.5, 3.0)
            self.assertEqual(ks_distance(tail, xmin, a), self.every_point(tail, xmin, a))

    def test_it_evaluates_the_law_once_per_distinct_size(self):
        tail = [2.0] * 50_000 + [3.0] * 30_000 + [7.0] * 20_000
        _Counted.calls = 0
        ks_distance(tail, _Counted(2.0), 1.5)
        self.assertEqual(_Counted.calls, 3)


class TailTests(unittest.TestCase):
    def pareto(self, a, n, xmin=2.0, seed=1):
        rng = random.Random(seed)
        return [pareto_draw(rng, a, xmin) for _ in range(n)]

    def lognormal(self, n, seed=2):
        rng = random.Random(seed)
        return [x for x in (rng.lognormvariate(1.0, 0.6) for _ in range(n)) if x >= 2.0]

    def test_a_pareto_sample_passes_the_goodness_of_fit_test(self):
        self.assertGreater(pareto_gof(self.pareto(1.5, 3000), 2.0, resamples=100, seed=3), 0.05)

    def test_a_lognormal_sample_fails_it(self):
        self.assertLess(pareto_gof(self.lognormal(6000), 2.0, resamples=100, seed=3), 0.05)

    def test_a_lognormal_sample_is_told_apart(self):
        got = lognormal_compare(self.lognormal(8000), 2.0)
        self.assertLess(got['z'], -2)
        self.assertFalse(got['edge'])

    def test_on_a_pareto_sample_the_lognormal_runs_to_its_edge_and_the_test_cannot_decide(self):
        got = lognormal_compare(self.pareto(1.5, 4000), 2.0)
        self.assertTrue(got['edge'])
        self.assertLess(abs(got['z']), 2)


class RestBand(unittest.TestCase):
    def test_band_at_a_steady_load_matches_part_1(self):
        lo, hi = rest_ratio_range(0.5, margin=0.15, tol=0.1)
        # a 50% target rests for usage ratios q with 0.791 / q <= 0.5 <= 0.966 / q
        self.assertAlmostEqual(lo, 1 / (1.15 * 1.1 * 0.5), places=6)
        self.assertAlmostEqual(hi, 1 / (1.15 * 0.9 * 0.5), places=6)

    def test_band_rests(self):
        self.assertTrue(band_rests(0.8, 1.0))
        self.assertFalse(band_rests(0.5, 1.0))
        self.assertTrue(band_rests(0.5, 1.7))


class Selectors(unittest.TestCase):
    def test_empty_selector_matches_everything(self):
        self.assertTrue(selector_matches({}, {'a': 'b'}))

    def test_match_labels_and_expressions(self):
        sel = {'matchLabels': {'app': 'x'},
               'matchExpressions': [{'key': 'tier', 'operator': 'NotIn', 'values': ['system']},
                                    {'key': 'skip', 'operator': 'DoesNotExist'}]}
        self.assertTrue(selector_matches(sel, {'app': 'x', 'tier': 'web'}))
        self.assertFalse(selector_matches(sel, {'app': 'x', 'tier': 'system'}))
        self.assertFalse(selector_matches(sel, {'app': 'x', 'skip': '1'}))
        self.assertFalse(selector_matches(sel, {'app': 'y'}))

    def test_in_and_exists(self):
        sel = {'matchExpressions': [{'key': 'inject', 'operator': 'In', 'values': ['enabled']},
                                    {'key': 'rev', 'operator': 'Exists'}]}
        self.assertTrue(selector_matches(sel, {'inject': 'enabled', 'rev': '1'}))
        self.assertFalse(selector_matches(sel, {'inject': 'enabled'}))


if __name__ == '__main__':
    unittest.main()
