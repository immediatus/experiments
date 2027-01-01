"""Part 1's closed forms for the inside of a medium and the register's coverage of a drawing.

The trap: a medium whose overflow returns to its writers as retries stays full after a trigger exactly when the
amplified first attempts of its copies reach what it serves while full (Demand Is Not Debt's Trap Condition, summed
over copies); its seam size is the fewest copies that get there. The skew: n copies that reread a medium on
independent timers of one period pick up a change at n uniform moments, so they disagree for the range of n uniform
draws, whose mean is period (n - 1) / (n + 1). Coverage: the share of a seam's parties a drawing joins to it as a node.
"""
import unittest

import model_path  # noqa: F401
from datafiles import path
from incidence.inside import (
    coverage,
    last_pickup,
    order_outcomes,
    phase_spread,
    retry_queue,
    shard_overlap,
    simulated_edit_means,
    simulated_shard_overlap,
    simulated_skew,
    skew_window,
    switch_moments,
    trap_seam_size,
    trapped,
)
from incidence.mimir import realise


class Trap(unittest.TestCase):
    def test_ten_copies_at_four_percent_with_two_retries_need_nine(self):
        self.assertEqual(trap_seam_size([0.04] * 10, 3, 1.0), 9)

    def test_more_amplification_needs_fewer_copies(self):
        self.assertEqual(trap_seam_size([0.04] * 10, 4, 1.0), 7)

    def test_too_little_amplification_never_traps(self):
        self.assertIsNone(trap_seam_size([0.04] * 10, 2, 1.0))

    def test_the_largest_copies_count_first(self):
        self.assertEqual(trap_seam_size([0.01, 0.3, 0.05, 0.2], 2, 1.0), 2)

    def test_trapped_is_the_summed_condition(self):
        self.assertTrue(trapped([0.04] * 10, 3, 1.0))
        self.assertFalse(trapped([0.04] * 8, 3, 1.0))


class Skew(unittest.TestCase):
    def test_closed_forms_for_mimirs_overrides(self):
        self.assertAlmostEqual(skew_window(31, 10.0), 9.375)
        self.assertAlmostEqual(last_pickup(31, 10.0), 310 / 32)

    def test_one_reader_never_disagrees_with_itself(self):
        self.assertEqual(skew_window(1, 10.0), 0.0)

    def test_the_seeded_simulation_matches_the_closed_form(self):
        for n in (2, 5, 31):
            self.assertAlmostEqual(simulated_skew(n, 10.0, 20000, seed=1), skew_window(n, 10.0), delta=0.06)

    def test_with_phases_fixed_the_mean_over_edits_varies_by_the_phase_arrangement(self):
        # between restarts each copy keeps its timer phase, so edits sample one arrangement; the mean over many
        # edits is T - sum(gaps^2) / T, whose spread over arrangements has a closed form (Dirichlet gaps)
        self.assertAlmostEqual(phase_spread(31, 10.0), 10.0 * (4 * 30 / (32 ** 2 * 33 * 34)) ** 0.5)
        self.assertEqual(phase_spread(1, 10.0), 0.0)
        many = simulated_edit_means(31, 10.0, edits=400, trials=3000, seed=1)
        mean = sum(many) / len(many)
        sd = (sum((x - mean) ** 2 for x in many) / len(many)) ** 0.5
        self.assertAlmostEqual(mean, skew_window(31, 10.0), delta=0.02)
        self.assertAlmostEqual(sd, phase_spread(31, 10.0), delta=0.012)
        fifty = simulated_edit_means(31, 10.0, edits=50, trials=3000, seed=2)
        m50 = sum(fifty) / len(fifty)
        sd50 = (sum((x - m50) ** 2 for x in fifty) / len(fifty)) ** 0.5
        self.assertGreater(sd50, phase_spread(31, 10.0))  # the edits' own scatter adds to the arrangement's
        self.assertLess(sd50, 0.14)

    def test_the_simulation_is_reproducible(self):
        self.assertEqual(simulated_skew(7, 10.0, 500, seed=3), simulated_skew(7, 10.0, 500, seed=3))


class Coverage(unittest.TestCase):
    def setUp(self):
        self.cov = coverage(realise(path)['compare'])

    def test_the_bucket_node_joins_three_of_five_parties(self):
        self.assertEqual(self.cov['media']['bucket:blocks-bucket'], (3, 5))

    def test_a_medium_drawn_as_arrows_has_no_node_and_no_coverage(self):
        self.assertEqual(self.cov['media']['queue:query-scheduler'], (0, 3))

    def test_the_drawings_join_five_of_sixty_three_seam_parties(self):
        self.assertEqual((self.cov['drawn'], self.cov['parties'], self.cov['seams']), (5, 63, 21))


class Shards(unittest.TestCase):
    def test_mimirs_published_overlaps_for_four_of_fifty(self):
        got = [round(100 * p, 4) for p in shard_overlap(50, 4)]
        self.assertEqual([round(got[0]), round(got[1]), round(got[2], 1), round(got[3], 2), round(got[4], 4)],
                         [71, 26, 2.7, 0.08, 0.0004])

    def test_the_overlaps_are_a_distribution_with_mean_s_squared_over_q(self):
        p = shard_overlap(50, 4)
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertAlmostEqual(sum(j * x for j, x in enumerate(p)), 16 / 50)

    def test_a_shard_of_every_querier_is_one_shared_medium(self):
        self.assertEqual(shard_overlap(6, 6), [0, 0, 0, 0, 0, 0, 1.0])




class SimulatedShards(unittest.TestCase):
    def test_seeded_draws_agree_with_the_hypergeometric_closed_form(self):
        got = simulated_shard_overlap(50, 4, 200_000, seed=1)
        for j, p in enumerate(shard_overlap(50, 4)):
            self.assertAlmostEqual(got[j], p, delta=0.004)


class OrderInterleavings(unittest.TestCase):
    """Two copies apply plans, an old one and a new one, each checking freshness and then writing; the copy with the
    new plan then cleans up plans many generations older. Every interleaving is enumerated."""

    def test_check_then_write_empties_the_endpoint_in_two_orders_and_leaves_the_old_plan_in_two(self):
        self.assertEqual(order_outcomes(conditional=False), (10, 2, 2))

    def test_a_write_and_a_clean_up_that_test_the_record_itself_end_with_the_new_plan_in_every_order(self):
        self.assertEqual(order_outcomes(conditional=True), (10, 0, 0))


class RetryQueue(unittest.TestCase):
    """A single server with client timeouts and retries, after a trigger has filled it with stale work."""

    def test_eight_copies_at_four_percent_with_three_attempts_recover(self):
        got = retry_queue({'all': 8 * 0.04}, attempts=3, seed=1)
        self.assertGreater(got['all'], 0.9)

    def test_nine_copies_stay_trapped(self):
        got = retry_queue({'all': 9 * 0.04}, attempts=3, seed=1)
        self.assertLess(got['all'], 0.1)

    def test_one_shared_fifo_queue_traps_quiet_tenants_with_a_bursting_one(self):
        got = retry_queue({'noisy': 0.40, 'quiet-1': 0.05, 'quiet-2': 0.05}, attempts=3, seed=1, discipline='fifo')
        self.assertTrue(all(v < 0.1 for v in got.values()), got)

    def test_round_robin_shares_free_the_quiet_tenants_and_keep_the_noisy_one_trapped(self):
        got = retry_queue({'noisy': 0.40, 'quiet-1': 0.05, 'quiet-2': 0.05}, attempts=3, seed=1,
                          discipline='round-robin')
        self.assertLess(got['noisy'], 0.1)
        self.assertGreater(min(got['quiet-1'], got['quiet-2']), 0.9)


class ActivationTime(unittest.TestCase):
    """Copies that pick up a change on their own reload timers, against copies that switch at one stamped moment by
    their own clocks."""

    def test_switch_moments_fall_in_the_reload_period_and_at_the_stamped_moment_within_the_clock_spread(self):
        reload, stamped = switch_moments(31, period=10.0, lead=12.0, clock_spread=0.010, seed=1)
        self.assertEqual((len(reload), len(stamped)), (31, 31))
        self.assertTrue(all(0.0 <= t < 10.0 for t in reload))
        self.assertTrue(all(12.0 <= t < 12.010 for t in stamped))
        self.assertEqual((reload, stamped), switch_moments(31, period=10.0, lead=12.0, clock_spread=0.010, seed=1))

    def test_the_stamped_window_follows_the_same_order_statistics_with_the_clock_spread_for_the_period(self):
        self.assertAlmostEqual(skew_window(31, 0.010), 0.009375)
        self.assertAlmostEqual(simulated_skew(31, 0.010, 20_000, seed=1), 0.009375, delta=0.0002)

    def test_a_lead_shorter_than_the_reload_period_is_refused(self):
        with self.assertRaises(ValueError):
            switch_moments(31, period=10.0, lead=9.0, clock_spread=0.010, seed=1)


if __name__ == '__main__':
    unittest.main()
