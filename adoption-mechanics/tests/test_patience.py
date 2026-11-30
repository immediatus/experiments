"""Checks the two clocks a review can run against: a hard deadline and patience that runs out at a random,
memoryless moment. Under patience the chance of settling n disagreements in turn is the Laplace transform of one
settlement, at one over the mean patience, to the power n, for any settlement law; under a deadline the chance
collapses faster than any geometric. Also checks the likelihood fit Part 1 uses on the IESG's ballots.

Run: python3 -m unittest discover -s tests
"""
import math
import os
import random
import sys
import unittest

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

from calibration import (
    bernoulli_fit,
    chi_square_tail,
    deviance_bootstrap,
    saturated_loglik,
    slower_share,
    slower_share_interval,
)
from pipeline import (
    bikeshed,
    empirical_deadline,
    laplace_empirical,
    laplace_exponential,
    patience_survival,
    settle_in_time,
)


class Patience(unittest.TestCase):
    """Proposition 8: memoryless patience against a hard deadline."""

    def test_the_closed_form_matches_a_simulation_for_exponential_settlements(self):
        rng = random.Random(7)
        n, mean, patience, trials = 4, 1.0, 6.0, 200000
        hits = sum(math.fsum(rng.expovariate(1 / mean) for _ in range(n)) < rng.expovariate(1 / patience)
                   for _ in range(trials))
        expect = patience_survival(n, patience, laplace_exponential(mean))
        self.assertAlmostEqual(hits / trials, expect, delta=4 * math.sqrt(expect * (1 - expect) / trials))

    def test_the_closed_form_matches_a_simulation_for_any_settlement_law(self):
        samples = [0.1, 0.2, 0.5, 3.0, 9.0]
        rng = random.Random(11)
        n, patience, trials = 3, 8.0, 200000
        hits = sum(math.fsum(rng.choice(samples) for _ in range(n)) < rng.expovariate(1 / patience) for _ in range(trials))
        expect = patience_survival(n, patience, laplace_empirical(samples))
        self.assertAlmostEqual(hits / trials, expect, delta=4 * math.sqrt(expect * (1 - expect) / trials))

    def test_each_disagreement_costs_the_same_fraction_under_patience(self):
        phi = laplace_exponential(1.0)
        ratios = [patience_survival(n + 1, 13.0, phi) / patience_survival(n, 13.0, phi) for n in range(30)]
        for r in ratios:
            self.assertAlmostEqual(r, 1 / (1 + 1 / 13.0))

    def test_spread_raises_survival_at_the_same_mean(self):
        spread = laplace_empirical([0.05, 0.05, 0.05, 3.85])
        self.assertGreater(patience_survival(6, 13.0, spread), patience_survival(6, 13.0, laplace_exponential(1.0)))
        self.assertGreater(patience_survival(6, 13.0, laplace_exponential(1.0)), math.exp(-6 / 13.0))

    def test_a_deadline_collapses_faster_than_any_geometric(self):
        x = 13.0
        for n in range(1, 40):
            self.assertLessEqual(settle_in_time(n, x, 1.0), x ** n / math.factorial(n) + 1e-15)
        ratio = [settle_in_time(n + 1, x, 1.0) / settle_in_time(n, x, 1.0) for n in range(1, 40)]
        self.assertTrue(all(b < a for a, b in zip(ratio, ratio[1:])))
        self.assertLess(ratio[-1], 0.5)


class Timing(unittest.TestCase):
    """The stratified rank statistic that separates patience from independent vetoes: the chance that a review that
    died settled its disagreements more slowly than one that decided, among reviews with as many disagreements."""

    def test_every_dead_review_slower_gives_one_and_ties_count_half(self):
        self.assertEqual(slower_share({2: ([5.0], [1.0, 2.0])}), (1.0, 2))
        self.assertEqual(slower_share({2: ([1.0], [1.0])}), (0.5, 1))

    def test_strata_are_pooled_by_their_pairs(self):
        share, pairs = slower_share({1: ([3.0], [1.0]), 2: ([0.0], [1.0, 2.0, 4.0])})
        self.assertEqual(pairs, 4)
        self.assertAlmostEqual(share, 0.25)

    def test_an_empty_stratum_adds_nothing(self):
        self.assertEqual(slower_share({1: ([], [1.0]), 2: ([3.0], [1.0])}), (1.0, 1))


class Triviality(unittest.TestCase):
    """The law of triviality runs against either clock."""

    def test_unbounded_patience_always_decides(self):
        decides, _, _ = bikeshed(4, 500, 1, window=1e12, law='patience')
        self.assertAlmostEqual(decides, 1.0, places=6)

    def test_the_deadline_is_the_default(self):
        self.assertEqual(bikeshed(2, 500, 1), bikeshed(2, 500, 1, law='deadline'))

    def test_an_unknown_clock_is_refused(self):
        with self.assertRaises(ValueError):
            bikeshed(2, 10, 1, law='quarter')


class Likelihood(unittest.TestCase):
    """The Bernoulli maximum-likelihood fit recovers the law the data were drawn from."""

    def test_the_fit_recovers_a_geometric_law(self):
        rng = random.Random(3)
        ks = [rng.randrange(0, 8) for _ in range(40000)]
        ys = [rng.random() < 0.97 * 0.95 ** k for k in ks]
        _, base, q = bernoulli_fit(ks, ys, lambda k, q: q ** k, [0.90 + 0.002 * i for i in range(50)])
        self.assertAlmostEqual(q, 0.95, delta=0.004)
        self.assertAlmostEqual(base, 0.97, delta=0.006)

    def test_the_chi_square_tail_at_known_points(self):
        self.assertAlmostEqual(chi_square_tail(2.0, 2), math.exp(-1.0))
        self.assertAlmostEqual(chi_square_tail(3.841459, 1), 0.05, places=6)
        self.assertAlmostEqual(chi_square_tail(18.307038, 10), 0.05, places=6)
        self.assertAlmostEqual(chi_square_tail(0.0, 4), 1.0)

    def test_the_likelihood_is_the_sum_over_reviews(self):
        ll, base, _ = bernoulli_fit([0, 0, 0, 0], [True, True, True, False], lambda k, q: 1.0, [1.0])
        self.assertAlmostEqual(base, 0.75, places=2)
        self.assertAlmostEqual(ll, 3 * math.log(base) + math.log(1 - base))


if __name__ == '__main__':
    unittest.main()


class Bootstrap(unittest.TestCase):
    """Parametric bootstrap of the deviance, for sparse counts at many objections, and an interval for the timing
    share, for few ballots that died."""
    GEO = (lambda k, q: q ** k, [0.95 + 0.0025 * i for i in range(21)])

    @staticmethod
    def ballots(rate, seed, n=3000):
        rng = random.Random(seed)
        ks = [min(int(rng.expovariate(0.6)), 9) for _ in range(n)]
        return ks, [rng.random() < rate(k) for k in ks]

    def test_saturated_is_the_ceiling(self):
        ks, ys = self.ballots(lambda k: 0.98 * 0.99 ** k, 1)
        ll, _, _ = bernoulli_fit(ks, ys, *self.GEO)
        self.assertGreaterEqual(saturated_loglik(ks, ys), ll)

    def test_a_true_geometric_law_is_not_rejected(self):
        ks, ys = self.ballots(lambda k: 0.98 * 0.97 ** k, 2)
        dev, p = deviance_bootstrap(ks, ys, *self.GEO, boots=60, seed=3)
        self.assertGreater(p, 0.05)
        self.assertGreaterEqual(dev, 0.0)

    def test_a_cliff_rejects_the_geometric_law(self):
        ks, ys = self.ballots(lambda k: 0.98 if k < 3 else 0.5, 4)
        _, p = deviance_bootstrap(ks, ys, *self.GEO, boots=60, seed=5)
        self.assertLess(p, 0.05)

    def test_iterations_default_keeps_the_fit(self):
        ks, ys = self.ballots(lambda k: 0.98 * 0.99 ** k, 6)
        self.assertEqual(bernoulli_fit(ks, ys, *self.GEO), bernoulli_fit(ks, ys, *self.GEO, iterations=200))

    def test_interval_covers_one_half_when_speeds_match(self):
        rng = random.Random(7)
        covered = 0
        for rep in range(40):
            strata = {1: ([rng.random() for _ in range(30)], [rng.random() for _ in range(200)])}
            share, _ = slower_share(strata)
            lo, hi = slower_share_interval(strata, boots=200, seed=rep)
            self.assertLessEqual(lo, share)
            self.assertGreaterEqual(hi, share)
            covered += lo <= 0.5 <= hi
        self.assertGreaterEqual(covered, 34)

    def test_interval_sits_high_when_the_dead_are_slower(self):
        rng = random.Random(9)
        strata = {2: ([1.0 + rng.random() for _ in range(40)], [rng.random() for _ in range(400)])}
        lo, hi = slower_share_interval(strata, boots=200, seed=10)
        self.assertGreater(lo, 0.95)


class EmpiricalDeadline(unittest.TestCase):
    """A hard deadline against measured settlement times: P(S_K <= x) by convolving the binned empirical law."""

    def test_exponential_samples_give_the_erlang_tail(self):
        rng = random.Random(1)
        law = empirical_deadline([rng.expovariate(1.0) for _ in range(40000)], bin_width=0.05, cap=30.0)
        for k in (1, 3, 6):
            for x in (2.0, 5.0, 9.0):
                self.assertAlmostEqual(law(k, x), settle_in_time(k, x, 1.0), delta=0.02)

    def test_constant_times_give_a_step(self):
        law = empirical_deadline([10.0] * 50, bin_width=1.0, cap=200.0)
        self.assertEqual(law(3, 31.0), 1.0)
        self.assertEqual(law(3, 29.0), 0.0)
        self.assertEqual(law(0, 1.0), 1.0)

    def test_more_settlements_fit_less_often(self):
        rng = random.Random(2)
        law = empirical_deadline([rng.lognormvariate(2.5, 1.5) for _ in range(5000)], bin_width=1.0, cap=3000.0)
        vals = [law(k, 120.0) for k in range(6)]
        self.assertTrue(all(a >= b for a, b in zip(vals, vals[1:])))

