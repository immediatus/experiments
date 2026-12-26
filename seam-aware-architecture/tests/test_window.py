"""Part 2: how long a simultaneous change of two parties keeps a failing configuration live, when every copy switches
at an independent uniform moment of a period T (independent timers, as in Part 1's view skew)."""
import math
import unittest

import model_path  # noqa: F401
from incidence.window import both_mean, exposure_mean, simulated_window


class ClosedForms(unittest.TestCase):

    def test_without_a_lifetime_the_exposure_is_the_view_skew_of_all_copies(self):
        for a, b in ((1, 1), (2, 3), (3, 8), (24, 8)):
            n = a + b
            self.assertAlmostEqual(exposure_mean(a, b, 60.0, 0.0), 60.0 * (n - 1) / (n + 1), places=9)

    def test_a_lifetime_longer_than_the_period_adds_itself_and_the_writers_last_switch(self):
        a, b, T, ell = 3, 8, 60.0, 600.0
        self.assertAlmostEqual(exposure_mean(a, b, T, ell), ell + T * (a / (a + 1) - 1 / (a + b + 1)), places=9)

    def test_the_exposure_grows_continuously_with_the_lifetime(self):
        a, b, T = 3, 3, 60.0
        values = [exposure_mean(a, b, T, ell) for ell in (0.0, 15.0, 30.0, 59.999, 60.0, 60.001)]
        self.assertEqual(values, sorted(values))
        self.assertAlmostEqual(values[3], values[4], delta=0.002)
        self.assertAlmostEqual(values[4], values[5], delta=0.002)

    def test_both_mixed_configurations_are_never_live_together_when_one_party_has_one_copy(self):
        self.assertAlmostEqual(both_mean(5, 1, 60.0), 0.0, places=12)
        self.assertAlmostEqual(both_mean(1, 1, 60.0), 0.0, places=12)

    def test_both_mixed_configurations_for_two_and_three_copies_each(self):
        self.assertAlmostEqual(both_mean(2, 2, 1.0), 2 / 15, places=12)
        self.assertAlmostEqual(both_mean(3, 3, 1.0), 0.3, places=12)

    def test_both_live_is_symmetric_and_below_the_exposure(self):
        for a, b in ((2, 5), (3, 8), (8, 24)):
            self.assertAlmostEqual(both_mean(a, b, 1.0), both_mean(b, a, 1.0), places=12)
            self.assertLess(both_mean(a, b, 1.0), exposure_mean(a, b, 1.0, 0.0))


class Simulation(unittest.TestCase):

    def test_seeded_draws_agree_with_the_closed_forms_within_four_standard_errors(self):
        for a, b, ell in ((3, 8, 0.0), (3, 3, 0.25), (2, 5, 2.0)):
            sim = simulated_window(a, b, 1.0, ell, trials=20000, seed=7)
            for key, exact in (('exposure', exposure_mean(a, b, 1.0, ell)), ('both', both_mean(a, b, 1.0) if ell == 0 else None)):
                if exact is None:
                    continue
                self.assertLess(abs(sim[key] - exact), 4 * sim[key + '_se'] + 1e-12, (a, b, ell, key))

    def test_the_draws_are_seeded(self):
        self.assertEqual(simulated_window(3, 3, 1.0, 0.0, 500, 3), simulated_window(3, 3, 1.0, 0.0, 500, 3))
        self.assertNotEqual(simulated_window(3, 3, 1.0, 0.0, 500, 3), simulated_window(3, 3, 1.0, 0.0, 500, 4))

    def test_the_standard_error_shrinks_with_the_trials(self):
        few = simulated_window(3, 3, 1.0, 0.0, 400, 1)['exposure_se']
        many = simulated_window(3, 3, 1.0, 0.0, 6400, 1)['exposure_se']
        self.assertTrue(math.isclose(few / many, 4.0, rel_tol=0.25))


if __name__ == '__main__':
    unittest.main()
