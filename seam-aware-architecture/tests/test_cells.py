"""Part 4: the splitting frontier exactly, cells staffed by the Erlang C formula to a target probability of waiting,
against Halfin and Whitt's square-root rule, and a seeded many-server queue that checks the staffing."""
import math
import unittest

import model_path  # noqa: F401
from incidence.cells import erlang_c, halfin_whitt_wait, headroom, heavy_tail, servers_for, simulated_wait


class ErlangC(unittest.TestCase):

    def test_one_server_waits_with_the_load_and_two_servers_at_load_one_a_third(self):
        self.assertAlmostEqual(erlang_c(1, 0.6), 0.6, places=12)
        self.assertAlmostEqual(erlang_c(2, 1.0), 1 / 3, places=12)

    def test_more_servers_mean_less_waiting(self):
        values = [erlang_c(n, 8.0) for n in range(9, 20)]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_a_load_at_or_above_the_servers_always_waits(self):
        self.assertEqual(erlang_c(4, 4.0), 1.0)

    def test_the_square_root_rule_at_beta_one_targets_about_twenty_two_percent(self):
        self.assertAlmostEqual(halfin_whitt_wait(1.0), 1 / (1 + 1.0 * 0.5 * (1 + math.erf(1 / math.sqrt(2)))
                                                             / (math.exp(-0.5) / math.sqrt(2 * math.pi))), places=12)
        self.assertTrue(0.22 < halfin_whitt_wait(1.0) < 0.23)
        self.assertTrue(0.026 < halfin_whitt_wait(2.0) < 0.028)  # 1 / (1 + 2 * 0.97725 / 0.05399)


class Staffing(unittest.TestCase):

    def test_the_fewest_servers_that_meet_the_target(self):
        n = servers_for(100.0, 0.2)
        self.assertLessEqual(erlang_c(n, 100.0), 0.2)
        self.assertGreater(erlang_c(n - 1, 100.0), 0.2)

    def test_an_even_split_needs_more_spare_than_one_pool(self):
        spares = [headroom(100.0, k, 0.2234) for k in (1, 2, 4, 5, 10, 20, 25)]
        self.assertEqual(spares, sorted(spares))
        self.assertAlmostEqual(headroom(100.0, 1, 0.2), servers_for(100.0, 0.2) - 100.0, places=12)


class Simulation(unittest.TestCase):

    def test_exponential_service_waits_as_erlang_c_says(self):
        sim = simulated_wait(10, 8.0, 'exp', 40000, seed=3)
        self.assertLess(abs(sim['wait'] - erlang_c(10, 8.0)), 4 * sim['se'])

    def test_heavier_tailed_service_of_the_same_mean_makes_the_waits_longer(self):
        exp = simulated_wait(10, 8.0, 'exp', 40000, seed=3)
        heavy = simulated_wait(10, 8.0, 'lognormal', 40000, seed=3)
        self.assertGreater(heavy['mean_wait'], 1.5 * exp['mean_wait'])

    def test_the_draws_are_seeded(self):
        self.assertEqual(simulated_wait(5, 3.0, 'exp', 2000, 1), simulated_wait(5, 3.0, 'exp', 2000, 1))
        self.assertNotEqual(simulated_wait(5, 3.0, 'exp', 2000, 1), simulated_wait(5, 3.0, 'exp', 2000, 2))

    def test_the_heavy_tail_effect_pools_the_seeds(self):
        seeds = (1, 2, 3)
        runs = [(simulated_wait(10, 8.0, 'exp', 20000, s), simulated_wait(10, 8.0, 'lognormal', 20000, s)) for s in seeds]
        got = heavy_tail(10, 8.0, 20000, seeds)
        self.assertAlmostEqual(got['ratio'], sum(g['mean_wait'] for _, g in runs) / sum(e['mean_wait'] for e, _ in runs))
        ratios = sorted(g['mean_wait'] / e['mean_wait'] for e, g in runs)
        self.assertEqual((got['low'], got['high']), (ratios[0], ratios[-1]))
        self.assertAlmostEqual(got['rise'], sum(g['wait'] - e['wait'] for e, g in runs) / len(seeds))
        self.assertEqual(got['seeds'], 3)

    def test_an_unknown_service_law_is_refused(self):
        with self.assertRaises(ValueError):
            simulated_wait(5, 3.0, 'pareto', 100, 1)


if __name__ == '__main__':
    unittest.main()
