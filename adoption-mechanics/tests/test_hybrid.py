"""Checks the surprisingly-popular rule (Prelec, Seung and McCoy 2017) in mixed panels. The rule picks the
answer whose actual share exceeds the share members predicted. It recovers the truth against a wrong majority
when some members hold information the rest lack; with no informed member it fails as the majority does, and
with noise but no information it is no better than a coin. In the large-panel limit, the unweighted threshold rule's
adoption follows the closed form of Proposition 5 (common-mode dilution).

Run: python3 -m unittest discover -s tests
"""
import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

import math
import unittest
from statistics import NormalDist

from hybrid import dilution_bound, dilution_limit, panel_run, surprisingly_popular


class Rule(unittest.TestCase):
    """Two world case; no surprise keeps the majority answer."""

    def test_two_world_case(self):
        # a third know the answer is 1 and predict that most will say 0; the rest say 0 and predict 0
        votes = [1, 1, 0, 0, 0, 0]
        predictions = [0.3, 0.3, 0.1, 0.1, 0.1, 0.1]
        self.assertEqual(surprisingly_popular(votes, predictions), 1)

    def test_no_surprise_keeps_the_majority_answer(self):
        self.assertEqual(surprisingly_popular([0, 0, 0, 1], [0.5, 0.5, 0.5, 0.5]), 0)


class Panels(unittest.TestCase):
    """No informed member both rules fail; noise without information is chance; informed human minority turns the
    rule."""

    def test_no_informed_member_both_rules_fail(self):
        r = panel_run(0, 20, people_private=0.0, agent_rho=0.6, agent_predicts_crowd=True, trials=4000, seed=1,
                      agent_error=1.0)
        self.assertEqual(r['majority'], 0.0)
        self.assertEqual(r['surprisingly_popular'], 0.0)

    def test_noise_without_information_is_chance(self):
        r = panel_run(0, 20, people_private=0.0, agent_rho=0.3, agent_predicts_crowd=True, trials=8000, seed=2,
                      agent_error=0.7)
        self.assertLessEqual(r['surprisingly_popular'], 0.52)     # no better than a coin

    def test_informed_human_minority_turns_the_rule(self):
        r = panel_run(5, 20, people_private=0.4, agent_rho=0.6, agent_predicts_crowd=True, trials=8000, seed=3,
                      agent_error=0.7)
        self.assertLess(r['majority'], 0.3)
        self.assertGreater(r['surprisingly_popular'], r['majority'] + 0.1)


class BothStates(unittest.TestCase):
    """Reports false adoption; informed people separate states; no people cannot separate."""

    def test_reports_false_adoption(self):
        r = panel_run(5, 20, 0.4, 0.6, True, 4000, 3, truth=0)
        self.assertIn('threshold', r)
        self.assertGreaterEqual(r['surprisingly_popular'], 0.0)

    def test_informed_people_separate_states(self):
        yes = panel_run(10, 20, 0.4, 0.3, True, 4000, 3, truth=1)
        no = panel_run(10, 20, 0.4, 0.3, True, 4000, 3, truth=0)
        self.assertGreater(yes['surprisingly_popular'], no['surprisingly_popular'] + 0.1)

    def test_no_people_cannot_separate(self):
        yes = panel_run(0, 20, 0.0, 0.6, True, 4000, 3, truth=1)
        no = panel_run(0, 20, 0.0, 0.6, True, 4000, 3, truth=0)
        self.assertAlmostEqual(yes['surprisingly_popular'], no['surprisingly_popular'], delta=0.03)


class Dilution(unittest.TestCase):
    """People alone separate better than mixed rules; no people means no people vote."""

    def test_people_alone_separate_better_than_mixed_rules(self):
        yes = panel_run(5, 20, 0.4, 0.6, True, 4000, 3, truth=1)
        no = panel_run(5, 20, 0.4, 0.6, True, 4000, 3, truth=0)
        people_gap = yes['people'] - no['people']
        self.assertGreater(people_gap, yes['surprisingly_popular'] - no['surprisingly_popular'] + 0.2)

    def test_no_people_means_no_people_vote(self):
        self.assertEqual(panel_run(0, 20, 0.0, 0.6, True, 500, 3)['people'], 0.0)


class InformedAgents(unittest.TestCase):
    """Zero information matches blind spot; informative agents help the midpoint rule."""

    def test_zero_information_matches_blind_spot(self):
        a = panel_run(5, 20, 0.4, 0.6, True, 2000, 3, truth=1)
        b = panel_run(5, 20, 0.4, 0.6, True, 2000, 3, truth=1, agent_info=0.0)
        self.assertEqual(a, b)

    def test_informative_agents_help_the_midpoint_rule(self):
        def gap(info):
            y = panel_run(5, 20, 0.4, 0.3, True, 4000, 3, truth=1, agent_info=info)
            n = panel_run(5, 20, 0.4, 0.3, True, 4000, 3, truth=0, agent_info=info)
            return y['midpoint'] - n['midpoint'], y['people'] - n['people']
        low, people = gap(0.0)
        high, _ = gap(0.4)
        self.assertLess(low, people)
        self.assertGreater(high, people)


class ConditionalPredictions(unittest.TestCase):
    """Rule differs from static threshold with correlated agents; blind spotted agents still dilute the people."""

    def test_rule_differs_from_static_threshold_with_correlated_agents(self):
        r = panel_run(5, 20, 0.4, 0.6, True, 4000, 3, truth=0)
        self.assertNotAlmostEqual(r['surprisingly_popular'], r['threshold'], places=3)

    def test_blind_spotted_agents_still_dilute_the_people(self):
        yes = panel_run(5, 20, 0.4, 0.6, True, 4000, 3, truth=1)
        no = panel_run(5, 20, 0.4, 0.6, True, 4000, 3, truth=0)
        self.assertLess(yes['surprisingly_popular'] - no['surprisingly_popular'], yes['people'] - no['people'] - 0.2)




class CommonModeDilution(unittest.TestCase):
    """Matches a large simulated panel; worse adoption ignores the people; worse adoption lies between the base
    rate and a half; the bound holds; no informed people cannot discriminate; enough informed people adopt every
    better design; correlation must lie strictly between zero and one."""

    def test_matches_a_large_simulated_panel(self):
        plus, minus = dilution_limit(0.3, 0.6, 0.25, 0.4)
        sim = [panel_run(250, 1000, 0.4, 0.6, True, 1500, 5, truth=t)['threshold'] for t in (1, 0)]
        self.assertAlmostEqual(plus, sim[0], delta=0.04)
        self.assertAlmostEqual(minus, sim[1], delta=0.04)

    def test_worse_adoption_ignores_the_people(self):
        ref = dilution_limit(0.3, 0.6, 0.25, 0.4)[1]
        for ratio, informed in ((0.1, 0.9), (1.0, 0.1), (3.0, 0.5)):
            self.assertAlmostEqual(dilution_limit(0.3, 0.6, ratio, informed)[1], ref, places=12)

    def test_worse_adoption_lies_between_the_base_rate_and_a_half(self):
        prev = 1.0
        for rho in (0.05, 0.3, 0.6, 0.9, 0.99):
            minus = dilution_limit(0.3, rho, 0.25, 0.4)[1]
            self.assertTrue(0.3 < minus < 0.5)
            self.assertLess(minus, prev)
            prev = minus

    def test_the_bound_holds(self):
        for rho in (0.1, 0.3, 0.6, 0.9):
            for ratio, informed in ((0.25, 0.4), (0.1, 0.9), (0.5, 0.2)):
                plus, minus = dilution_limit(0.3, rho, ratio, informed)
                self.assertLessEqual(plus - minus, dilution_bound(0.3, rho, ratio, informed) + 1e-12)

    def test_no_informed_people_cannot_discriminate(self):
        plus, minus = dilution_limit(0.3, 0.6, 0.25, 0.0)
        self.assertAlmostEqual(plus, minus, places=12)

    def test_enough_informed_people_adopt_every_better_design(self):
        self.assertEqual(dilution_limit(0.3, 0.6, 1.0, 0.4)[0], 1.0)

    def test_correlation_must_lie_strictly_between_zero_and_one(self):
        for rho in (0.0, 1.0):
            with self.assertRaises(ValueError):
                dilution_limit(0.3, rho, 0.25, 0.4)


if __name__ == '__main__':
    unittest.main()


class MidpointRule(unittest.TestCase):
    """Proposition 5 (iv): the large-panel law under a threshold midway between the two worlds' expected shares, and
    the people alone judged by the same rules as the panel."""

    def test_world0_rule_is_unchanged(self):
        self.assertEqual(dilution_limit(0.3, 0.6, 0.25, 0.4), dilution_limit(0.3, 0.6, 0.25, 0.4, rule='world0'))

    def test_midpoint_thresholds_sit_half_the_people_weight_either_side(self):
        n = NormalDist()
        plus, minus = dilution_limit(0.3, 0.6, 0.25, 0.4, rule='midpoint')

        def adopt(c):
            return n.cdf((n.inv_cdf(0.3) - math.sqrt(0.4) * n.inv_cdf(c)) / math.sqrt(0.6))
        self.assertAlmostEqual(plus, adopt(0.25), places=12)
        self.assertAlmostEqual(minus, adopt(0.35), places=12)

    def test_midpoint_worse_adoption_falls_with_informed_people(self):
        values = [dilution_limit(0.3, 0.6, r, 0.4, rule='midpoint')[1] for r in (0.0, 0.25, 0.5, 1.0)]
        self.assertTrue(all(a > b for a, b in zip(values, values[1:])))
        self.assertEqual(dilution_limit(0.3, 0.6, 4.0, 0.4, rule='midpoint')[1], 0.0)

    def test_midpoint_bound_holds(self):
        for rho in (0.3, 0.6, 0.9):
            plus, minus = dilution_limit(0.3, rho, 0.25, 0.4, rule='midpoint')
            self.assertLessEqual(plus - minus, dilution_bound(0.3, rho, 0.25, 0.4, rule='midpoint') + 1e-12)

    def test_people_alone_under_the_panel_rules(self):
        no = panel_run(5, 0, 0.4, 0.6, True, 40000, 3, truth=0)
        yes = panel_run(5, 0, 0.4, 0.6, True, 40000, 3, truth=1)
        self.assertAlmostEqual(no['people_threshold'], 1 - 0.88 ** 5, delta=0.01)
        self.assertAlmostEqual(yes['people_threshold'], 1 - 0.48 ** 5, delta=0.01)
        b2 = 1 - (0.88 ** 5 + 5 * 0.12 * 0.88 ** 4)
        self.assertAlmostEqual(no['people_midpoint'], b2, delta=0.01)

