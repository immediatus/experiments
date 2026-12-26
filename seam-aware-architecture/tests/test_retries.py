"""Part 4: nested retries. A request passes k hops, hop j making up to a_j attempts on the hop below and retrying only
on failure; each attempt at the last hop fails independently with probability p."""
import math
import unittest

import model_path  # noqa: F401
from incidence.retries import budget_bound, expected_attempts, simulate_chain


class Exact(unittest.TestCase):

    def test_no_failures_mean_one_attempt_and_total_failure_the_product(self):
        self.assertEqual(expected_attempts(0.0, [4, 4, 4]), 1.0)
        self.assertEqual(expected_attempts(1.0, [4, 4, 4]), 64.0)

    def test_the_closed_form(self):
        self.assertAlmostEqual(expected_attempts(0.5, [4, 4, 4]), (1 - 0.5 ** 64) / 0.5, places=12)
        self.assertAlmostEqual(expected_attempts(0.9, [4, 4, 4]), (1 - 0.9 ** 64) / 0.1, places=12)

    def test_nested_hops_act_as_one_hop_with_the_product_of_their_attempts(self):
        self.assertAlmostEqual(expected_attempts(0.7, [2, 3]), expected_attempts(0.7, [6]), places=12)
        self.assertAlmostEqual(expected_attempts(0.7, [3, 2]), expected_attempts(0.7, [6]), places=12)

    def test_below_the_product_and_below_the_flat_limit(self):
        for p in (0.1, 0.5, 0.9, 0.99):
            value = expected_attempts(p, [4, 4, 4])
            self.assertLess(value, 64)
            self.assertLessEqual(value, 1 / (1 - p))  # strictly less, but p**64 is below float precision for small p

    def test_the_budget_bound(self):
        self.assertAlmostEqual(budget_bound(0.1, 3), 1.331, places=12)

    def test_a_probability_outside_zero_to_one_is_refused(self):
        with self.assertRaises(ValueError):
            expected_attempts(1.5, [2])


class Simulated(unittest.TestCase):

    def test_drawn_attempts_match_the_closed_form(self):
        sim = simulate_chain(0.9, [4, 4, 4], 20000, seed=1)
        self.assertLess(abs(sim['mean'] - expected_attempts(0.9, [4, 4, 4])), 4 * sim['se'])

    def test_total_failure_reaches_the_product_exactly(self):
        self.assertEqual(simulate_chain(1.0, [4, 4, 4], 50, seed=1)['mean'], 64.0)

    def test_a_budget_per_hop_holds_the_last_hop_under_its_bound_in_an_outage(self):
        sim = simulate_chain(1.0, [4, 4, 4], 5000, seed=1, budget=0.1)
        self.assertLessEqual(sim['mean'], budget_bound(0.1, 3))
        self.assertGreater(sim['mean'], 0.98 * budget_bound(0.1, 3))

    def test_successes_are_reported(self):
        sim = simulate_chain(0.5, [2], 4000, seed=2)
        self.assertAlmostEqual(sim['success'], 0.75, delta=0.03)
        self.assertEqual(math.floor(simulate_chain(1.0, [2], 10, seed=2)['success']), 0)

    def test_draws_are_seeded(self):
        self.assertEqual(simulate_chain(0.6, [3, 3], 200, 4), simulate_chain(0.6, [3, 3], 200, 4))
        self.assertNotEqual(simulate_chain(0.6, [3, 3], 200, 4), simulate_chain(0.6, [3, 3], 200, 5))


if __name__ == '__main__':
    unittest.main()
