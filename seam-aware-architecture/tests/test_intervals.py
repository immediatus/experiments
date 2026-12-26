"""Part 2: exact binomial intervals for the census counts and a seeded bootstrap interval for Cohen's kappa."""
import math
import unittest

import model_path  # noqa: F401
from incidence.intervals import binomial_tail, clopper_pearson, dispersion, kappa, kappa_draws, kappa_interval, poisson_interval, poisson_tail


class Binomial(unittest.TestCase):

    def test_the_upper_tail_at_zero_is_one_and_past_n_is_zero(self):
        self.assertEqual(binomial_tail(0, 10, 0.3), 1.0)
        self.assertEqual(binomial_tail(11, 10, 0.3), 0.0)

    def test_the_upper_tail_matches_a_hand_sum(self):
        n, p = 6, 0.4
        hand = sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(2, n + 1))
        self.assertAlmostEqual(binomial_tail(2, n, p), hand, places=12)


class ClopperPearson(unittest.TestCase):

    def test_zero_successes_give_the_rule_of_three_bound(self):
        lo, hi = clopper_pearson(0, 100)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 1 - 0.025 ** (1 / 100), places=9)

    def test_all_successes_mirror_zero(self):
        lo, hi = clopper_pearson(100, 100)
        self.assertAlmostEqual(lo, 0.025 ** (1 / 100), places=9)
        self.assertEqual(hi, 1.0)

    def test_the_ends_put_two_and_a_half_percent_in_each_tail(self):
        lo, hi = clopper_pearson(7, 40)
        self.assertAlmostEqual(binomial_tail(7, 40, lo), 0.025, places=9)
        self.assertAlmostEqual(1 - binomial_tail(8, 40, hi), 0.025, places=9)

    def test_the_interval_holds_the_estimate(self):
        lo, hi = clopper_pearson(1, 62)
        self.assertTrue(lo < 1 / 62 < hi)

    def test_bad_counts_are_refused(self):
        with self.assertRaises(ValueError):
            clopper_pearson(5, 4)


class Poisson(unittest.TestCase):

    def test_the_upper_tail_matches_a_hand_sum(self):
        self.assertAlmostEqual(poisson_tail(2, 1.5), 1 - math.exp(-1.5) * (1 + 1.5), places=12)
        self.assertEqual(poisson_tail(0, 4.0), 1.0)

    def test_zero_events_give_minus_log_of_the_tail(self):
        lo, hi = poisson_interval(0)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, -math.log(0.025), places=9)

    def test_the_ends_put_two_and_a_half_percent_in_each_tail(self):
        lo, hi = poisson_interval(53)
        self.assertAlmostEqual(poisson_tail(53, lo), 0.025, places=9)
        self.assertAlmostEqual(1 - poisson_tail(54, hi), 0.025, places=9)
        self.assertTrue(lo < 53 < hi)


class Dispersion(unittest.TestCase):

    def test_variance_over_mean(self):
        self.assertAlmostEqual(dispersion([1, 2, 3, 6]), (14 / 3) / 3, places=12)

    def test_equal_counts_have_no_dispersion(self):
        self.assertEqual(dispersion([4, 4, 4]), 0.0)
class Kappa(unittest.TestCase):

    def test_perfect_agreement_is_one_and_chance_agreement_is_zero(self):
        self.assertEqual(kappa([(True, True), (False, False)] * 5), 1.0)
        self.assertAlmostEqual(kappa([(True, True), (True, False), (False, True), (False, False)]), 0.0, places=12)

    def test_a_hand_example(self):
        pairs = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
        po, p1, p2 = 35 / 50, 25 / 50, 30 / 50
        pe = p1 * p2 + (1 - p1) * (1 - p2)
        self.assertAlmostEqual(kappa(pairs), (po - pe) / (1 - pe), places=12)

    def test_the_bootstrap_interval_holds_the_estimate_and_is_seeded(self):
        pairs = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
        lo, hi = kappa_interval(pairs, 2000, seed=1)
        self.assertTrue(lo < kappa(pairs) < hi)
        self.assertEqual((lo, hi), kappa_interval(pairs, 2000, seed=1))
        self.assertNotEqual((lo, hi), kappa_interval(pairs, 2000, seed=2))

    def test_more_pairs_narrow_the_interval(self):
        base = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
        lo1, hi1 = kappa_interval(base, 2000, seed=1)
        lo4, hi4 = kappa_interval(base * 4, 2000, seed=1)
        self.assertLess(hi4 - lo4, hi1 - lo1)


    def test_the_bootstrap_spread_matches_cohens_large_sample_error(self):
        pairs = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
        values = kappa_draws(pairs, 4000, seed=1)
        mean = sum(values) / len(values)
        sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
        cohen = math.sqrt(0.7 * 0.3 / (50 * 0.5 ** 2))  # sqrt(po (1 - po) / (n (1 - pe)^2)), about 0.130
        self.assertLess(abs(sd - cohen), 0.2 * cohen)

    def test_the_ends_are_the_two_and_a_half_percent_points_of_the_draws(self):
        pairs = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
        values = kappa_draws(pairs, 2000, seed=1)
        self.assertEqual(kappa_interval(pairs, 2000, seed=1), (values[50], values[1950]))


if __name__ == '__main__':
    unittest.main()
