"""Checks the write-back loop: an organization that learns from stated reasons as if they were the causes
converges to phi * driver + (1 - phi) * story bias (a misspecified fixed point, Esponda and Pouzo 2016), while
one that knows the stories' bias and removes it converges to the true driver; with faithful reasons both
agree, and removing a bias needs that bias to be known.

Run: python3 -m unittest discover -s tests
"""
import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

import unittest

from writeback import cohort_learning, learn, naive_limit, pilot_threshold, reason_moments, selected_fixed_points


class WriteBack(unittest.TestCase):
    """Naive learning converges to the story mix; calibrated learning recovers the driver; faithful reasons need
    no correction; calibration needs a known bias."""

    def test_naive_learning_converges_to_the_story_mix(self):
        got = learn(2000, phi=0.3, true_driver=1.0, story_bias=-0.8, noise=0.3, naive=True, seed=5)
        self.assertAlmostEqual(got, naive_limit(0.3, 1.0, -0.8), delta=0.05)

    def test_calibrated_learning_recovers_the_driver(self):
        got = learn(2000, phi=0.3, true_driver=1.0, story_bias=-0.8, noise=0.3, naive=False, seed=5)
        self.assertAlmostEqual(got, 1.0, delta=0.1)

    def test_faithful_reasons_need_no_correction(self):
        a = learn(2000, phi=1.0, true_driver=1.0, story_bias=-0.8, noise=0.3, naive=True, seed=5)
        self.assertAlmostEqual(a, 1.0, delta=0.05)

    def test_calibration_needs_a_known_bias(self):
        with self.assertRaises(ValueError):
            learn(10, phi=0.3, true_driver=1.0, story_bias=None, noise=0.3, naive=False, seed=5)


class Identification(unittest.TestCase):
    """Reasons do not identify driver."""

    def test_reasons_do_not_identify_driver(self):
        mean, sd = reason_moments(0.3, 1.0, -0.8, 0.3)
        other_mean, other_sd = reason_moments(1.0, mean, 0.0, sd)
        self.assertAlmostEqual(mean, other_mean)
        self.assertAlmostEqual(sd, other_sd)


if __name__ == '__main__':
    unittest.main()


class Selection(unittest.TestCase):
    """Proposition 4 (iii): reasons recorded for every design, telemetry only for adopted ones."""
    M = 0.26 * 1.0 + 0.74 * -0.8

    def test_pilot_threshold_is_the_naive_limit_over_the_driver(self):
        self.assertAlmostEqual(pilot_threshold(0.26, 1.0, -0.8), -self.M)
        self.assertEqual(pilot_threshold(0.9, 1.0, -0.8), 0.0)

    def test_decisive_reviews_below_the_threshold_have_two_stable_beliefs(self):
        pts = selected_fixed_points(0.26, 1.0, -0.8, pilots=0.1, spread=0.01)
        stable = [b for b, ok in pts if ok]
        self.assertEqual(len(stable), 2)
        self.assertAlmostEqual(min(stable), (0.1 + self.M) / 1.1, places=3)
        self.assertAlmostEqual(max(stable), (1.0 + self.M) / 2.0, places=3)

    def test_pilots_above_the_threshold_leave_one_belief_of_the_right_sign(self):
        pts = selected_fixed_points(0.26, 1.0, -0.8, pilots=0.4, spread=0.01)
        stable = [b for b, ok in pts if ok]
        self.assertEqual(len(stable), 1)
        self.assertGreater(stable[0], 0.0)

    def test_a_negative_start_stays_negative_without_pilots(self):
        b, a = cohort_learning(rounds=60, cohort=20, phi=0.26, driver=1.0, bias=-0.8, pilots=0.0, spread=0.05,
                               noise=0.3, prior=-0.3, prior_weight=20, seed=1)
        self.assertLess(b, 0.0)
        self.assertLess(a, 0.05)

    def test_pilots_rescue_a_negative_start(self):
        b, a = cohort_learning(rounds=60, cohort=20, phi=0.26, driver=1.0, bias=-0.8, pilots=0.4, spread=0.05,
                               noise=0.3, prior=-0.3, prior_weight=20, seed=1)
        self.assertGreater(b, 0.0)
        self.assertGreater(a, 0.5)

    def test_every_design_run_gives_the_mean_of_driver_and_story(self):
        b, a = cohort_learning(rounds=200, cohort=50, phi=0.26, driver=1.0, bias=-0.8, pilots=1.0, spread=0.05,
                               noise=0.3, prior=0.0, prior_weight=1, seed=2)
        self.assertEqual(a, 1.0)
        self.assertAlmostEqual(b, (1.0 + self.M) / 2.0, places=2)

