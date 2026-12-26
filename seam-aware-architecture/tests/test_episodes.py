"""Episodes an independence test needs before FCI keeps a medium's parties joined (Part 3, T23)."""
import math
import random
import statistics
import unittest
from statistics import NormalDist

import model_path  # noqa: F401
from incidence.episodes import (
    correlations,
    draw_episodes,
    episodes_needed,
    fisher_power,
    model_correlations,
    partial_correlation,
    simulate_edge,
    skeleton_rejects,
)

PHI = NormalDist()


class FisherPowerTest(unittest.TestCase):
    def test_level_at_zero_correlation(self):
        # with no dependence the test rejects at its level, whatever the episodes
        for n in (10, 100, 1000):
            self.assertAlmostEqual(fisher_power(0.0, n), 0.05, places=12)

    def test_closed_form_both_tails(self):
        rho, n, k, alpha = 0.2, 150, 1, 0.01
        a = math.atanh(rho) * math.sqrt(n - k - 3)
        z = PHI.inv_cdf(1 - alpha / 2)
        self.assertAlmostEqual(fisher_power(rho, n, k, alpha), PHI.cdf(a - z) + PHI.cdf(-a - z), places=12)

    def test_sign_of_the_correlation_does_not_matter(self):
        self.assertAlmostEqual(fisher_power(-0.3, 60), fisher_power(0.3, 60), places=12)

    def test_more_episodes_more_power(self):
        self.assertLess(fisher_power(0.1, 200), fisher_power(0.1, 400))

    def test_each_conditioning_variable_costs_one_episode(self):
        self.assertAlmostEqual(fisher_power(0.25, 80, k=2), fisher_power(0.25, 78, k=0), places=12)

    def test_too_few_episodes_refused(self):
        with self.assertRaises(ValueError):
            fisher_power(0.3, 4, k=1)


class EpisodesNeededTest(unittest.TestCase):
    def test_textbook_value(self):
        # ((1.95996 + 0.84162) / atanh(0.1))^2 + 3 = 782.65, so 783 episodes
        self.assertEqual(episodes_needed(0.1), 783)

    def test_conditioning_adds_its_size(self):
        self.assertEqual(episodes_needed(0.3, k=2), episodes_needed(0.3) + 2)

    def test_power_reached_at_the_count(self):
        for rho in (0.1, 0.2, 0.3, 0.5):
            n = episodes_needed(rho)
            self.assertGreaterEqual(fisher_power(rho, n), 0.8)
            self.assertLess(fisher_power(rho, n - 1), 0.8)

    def test_stronger_dependence_fewer_episodes(self):
        self.assertEqual(episodes_needed(0.5), 30)
        self.assertLess(episodes_needed(0.5), episodes_needed(0.3))


class ModelCorrelationsTest(unittest.TestCase):
    def test_marginal_equals_the_share(self):
        corr = model_correlations(0.2, 0.3)
        self.assertAlmostEqual(corr[()], 0.2, places=12)

    def test_conditioning_on_loads_removes_their_variance(self):
        corr = model_correlations(0.2, 0.3)
        self.assertAlmostEqual(corr[('li',)], 0.2 / math.sqrt(0.7), places=12)
        self.assertAlmostEqual(corr[('lj',)], 0.2 / math.sqrt(0.7), places=12)
        self.assertAlmostEqual(corr[('li', 'lj')], 0.2 / 0.7, places=12)

    def test_marginal_is_the_weakest(self):
        corr = model_correlations(0.1, 0.4)
        self.assertEqual(min(corr, key=corr.get), ())

    def test_shares_must_fit_in_the_variance(self):
        with self.assertRaises(ValueError):
            model_correlations(0.6, 0.5)


class PartialCorrelationTest(unittest.TestCase):
    def test_first_order_formula(self):
        r = {('a', 'b'): 0.5, ('a', 'c'): 0.4, ('b', 'c'): 0.3}
        want = (0.5 - 0.4 * 0.3) / math.sqrt((1 - 0.16) * (1 - 0.09))
        self.assertAlmostEqual(partial_correlation(r, 'a', 'b', ('c',)), want, places=12)

    def test_no_conditioning_is_the_correlation(self):
        r = {('a', 'b'): -0.25}
        self.assertEqual(partial_correlation(r, 'b', 'a', ()), -0.25)

    def test_second_order_matches_the_model(self):
        share, load = 0.2, 0.3
        r = {('ai', 'aj'): share, ('ai', 'li'): math.sqrt(load), ('aj', 'lj'): math.sqrt(load),
             ('ai', 'lj'): 0.0, ('aj', 'li'): 0.0, ('li', 'lj'): 0.0}
        corr = model_correlations(share, load)
        self.assertAlmostEqual(partial_correlation(r, 'ai', 'aj', ('li', 'lj')), corr[('li', 'lj')], places=12)
        self.assertAlmostEqual(partial_correlation(r, 'ai', 'aj', ('li',)), corr[('li',)], places=12)


class EpisodeSampleTest(unittest.TestCase):
    def test_correlations_center_each_variable(self):
        rows = [(3.0, 1.0, 10.0, -2.0), (4.5, 0.0, 11.0, -1.0), (2.0, 2.5, 9.5, -3.5), (5.0, 1.5, 12.0, 0.5),
                (3.5, -0.5, 10.5, -2.5)]
        r = correlations(rows)
        cols = list(zip(*rows))
        names = ('ai', 'aj', 'li', 'lj')
        for p in range(4):
            for q in range(p + 1, 4):
                self.assertAlmostEqual(r[(names[p], names[q])], statistics.correlation(cols[p], cols[q]), places=12)

    def test_draws_carry_the_model(self):
        rows = draw_episodes(random.Random(4), 0.3, 0.2, 20000)
        r = correlations(rows)
        self.assertAlmostEqual(r[('ai', 'aj')], 0.3, delta=0.03)
        self.assertAlmostEqual(r[('ai', 'li')], math.sqrt(0.2), delta=0.03)
        self.assertAlmostEqual(r[('aj', 'li')], 0.0, delta=0.03)
        self.assertAlmostEqual(statistics.pvariance([row[0] for row in rows]), 1.0, delta=0.05)


class SkeletonRejectsTest(unittest.TestCase):
    def test_each_set_loses_its_degrees_of_freedom(self):
        # one correlation of 0.585 between the anomalies, none elsewhere: every partial correlation is 0.585, and
        # with 12 episodes the statistic is sqrt(9) = 3, sqrt(8), sqrt(8), sqrt(7) times atanh(0.585) = 0.670,
        # so only the marginal test clears 1.96
        r = {('ai', 'aj'): 0.585, ('ai', 'li'): 0.0, ('ai', 'lj'): 0.0, ('aj', 'li'): 0.0, ('aj', 'lj'): 0.0,
             ('li', 'lj'): 0.0}
        z = NormalDist().inv_cdf(0.975)
        want = [math.sqrt(12 - k - 3) * math.atanh(0.585) > z for k in (0, 1, 1, 2)]
        self.assertEqual(want, [True, False, False, False])
        self.assertEqual(skeleton_rejects(r, 12), want)

    def test_threshold_is_the_normal_quantile(self):
        # statistics half a percent either side of z_0.975 with 12 episodes: the marginal test rejects only above
        z = NormalDist().inv_cdf(0.975)
        for factor, want in ((1.005, True), (0.995, False)):
            rho = math.tanh(factor * z / 3)
            r = {('ai', 'aj'): rho, ('ai', 'li'): 0.0, ('ai', 'lj'): 0.0, ('aj', 'li'): 0.0, ('aj', 'lj'): 0.0,
                 ('li', 'lj'): 0.0}
            self.assertEqual(skeleton_rejects(r, 12)[0], want)

    def test_level_moves_the_threshold(self):
        r = {('ai', 'aj'): 0.3, ('ai', 'li'): 0.0, ('ai', 'lj'): 0.0, ('aj', 'li'): 0.0, ('aj', 'lj'): 0.0,
             ('li', 'lj'): 0.0}
        self.assertEqual(skeleton_rejects(r, 60, alpha=0.05), [True] * 4)
        self.assertEqual(skeleton_rejects(r, 60, alpha=0.001), [False] * 4)


class SimulateEdgeTest(unittest.TestCase):
    def test_seeded_runs_repeat(self):
        self.assertEqual(simulate_edge(0.3, 0.3, 40, 50, seed=7), simulate_edge(0.3, 0.3, 40, 50, seed=7))

    def test_kept_needs_every_test(self):
        marginal, kept = simulate_edge(0.2, 0.3, 120, 400, seed=3)
        self.assertLessEqual(kept, marginal)

    def test_marginal_share_follows_the_closed_form(self):
        n, runs = 85, 2000
        marginal, _ = simulate_edge(0.3, 0.3, n, runs, seed=11)
        want = fisher_power(0.3, n)
        se = math.sqrt(want * (1 - want) / runs)
        self.assertLess(abs(marginal - want), 4 * se)

    def test_no_medium_rejects_at_the_level(self):
        marginal, kept = simulate_edge(0.0, 0.3, 60, 4000, seed=5)
        self.assertLess(abs(marginal - 0.05), 4 * math.sqrt(0.05 * 0.95 / 4000))
        self.assertLess(kept, marginal)

    def test_strong_medium_always_kept(self):
        self.assertEqual(simulate_edge(0.8, 0.1, 200, 100, seed=2), (1.0, 1.0))


if __name__ == '__main__':
    unittest.main()
