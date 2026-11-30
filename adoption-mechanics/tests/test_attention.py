"""Checks the attention budget of Part 3 (Proposition 10): a member who buys information at a cost per nat answers
with the precision rational inattention gives, stops attending once the room is as sure as their own attention could
make them, and loses precision when a fixed attention is spread over more questions; with social loafing, a panel
has a best size.

Run: python3 -m unittest discover -s tests
"""
import math
import os
import random
import sys
import unittest

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

from attention import (
    attention_threshold,
    inattentive_runs,
    inattentive_sequence,
    information,
    loafing_panel,
    precision_from_cost,
    precision_from_information,
    ri_choice,
    ri_value,
)


class Precision(unittest.TestCase):
    """Precision and information in nats."""

    def test_information_and_precision_are_inverse(self):
        for q in (0.55, 0.7, 0.9, 0.99):
            self.assertAlmostEqual(precision_from_information(information(q)), q, places=9)

    def test_no_information_is_a_coin(self):
        self.assertAlmostEqual(precision_from_information(0.0), 0.5)
        self.assertAlmostEqual(information(0.5), 0.0)

    def test_precision_is_concave_in_information(self):
        qs = [precision_from_information(i * 0.01) for i in range(0, 60)]
        steps = [b - a for a, b in zip(qs, qs[1:])]
        self.assertTrue(all(b < a for a, b in zip(steps, steps[1:])))

    def test_the_cost_of_attention_sets_the_logit_precision(self):
        self.assertAlmostEqual(precision_from_cost(1 / math.log(7 / 3)), 0.7)


class Threshold(unittest.TestCase):
    """The rationally inattentive member, solved by brute force over every information strategy."""

    def brute(self, public, cost):
        """The best value over posteriors that answer + and - (a grid of symmetric-free strategies)."""
        best = None
        for i in range(0, 201):
            for j in range(0, 201):
                a, b = i / 200, j / 200   # chance of answering + when the truth is + and when it is -
                v = ri_value(public, cost, a, b)
                if best is None or v > best[0]:
                    best = (v, a, b)
        return best

    def test_the_member_stops_attending_exactly_at_the_threshold(self):
        cost = 1 / math.log(7 / 3)
        x = attention_threshold(0.7)
        self.assertAlmostEqual(x, math.log(7 / 3))
        _, a, b = self.brute(x + 0.15, cost)
        self.assertEqual((a, b), (1.0, 1.0))
        _, a, b = self.brute(x - 0.4, cost)
        self.assertGreater(a - b, 0.1)


class InattentiveSequence(unittest.TestCase):
    """Proposition 10 (iv): a sequence of rationally inattentive members, each updating on the earlier answers."""

    def test_the_choice_rule_matches_the_brute_force_optimum(self):
        cost = 1 / math.log(7 / 3)
        for x in (0.0, 0.4, -0.6):
            plus, minus = ri_choice(x, cost)
            best = max(((i / 200, j / 200) for i in range(201) for j in range(201)),
                       key=lambda ab: ri_value(x, cost, *ab))
            self.assertAlmostEqual(ri_value(x, cost, plus, minus), ri_value(x, cost, *best), places=4)

    def test_beyond_the_threshold_the_answer_carries_nothing(self):
        cost = 1 / math.log(7 / 3)
        plus, minus = ri_choice(attention_threshold(0.7) + 0.01, cost)
        self.assertEqual((plus, minus), (1.0, 1.0))

    def test_a_belief_that_reaches_the_threshold_never_leaves(self):
        rng = random.Random(8)
        cost = 1 / math.log(7 / 3)
        x_star = attention_threshold(0.7)
        for _ in range(300):
            beliefs = inattentive_sequence(40, cost, rng)
            hit = next((i for i, x in enumerate(beliefs) if abs(x) >= x_star - 1e-12), None)
            if hit is not None:
                self.assertTrue(all(b == beliefs[hit] for b in beliefs[hit:]))


class FirstSpeaker(unittest.TestCase):
    """Proposition 10 (iv): from an even start, the first answer reaches the threshold, so the room repeats it."""

    def test_the_first_answer_lands_exactly_on_the_threshold(self):
        cost = 1 / math.log(7 / 3)
        plus, minus = ri_choice(0.0, cost)
        self.assertAlmostEqual(plus, 0.7, places=9)
        self.assertAlmostEqual(math.log(plus / minus), attention_threshold(0.7), places=9)

    def test_the_room_is_as_good_as_its_first_speaker(self):
        wrong, attending = inattentive_runs(30, 0.7, 20000, 9)
        self.assertAlmostEqual(wrong, 0.3, delta=4 * math.sqrt(0.21 / 20000))
        self.assertEqual(attending, 1.0)


class Loafing(unittest.TestCase):
    """Attention that falls with the size of the room."""

    def test_without_loafing_more_reviewers_never_hurt(self):
        errors = [loafing_panel(n, 0.7, 0.25, 0.0) for n in (3, 7, 15, 31)]
        self.assertTrue(all(b <= a + 1e-9 for a, b in zip(errors, errors[1:])))

    def test_with_moderate_loafing_a_panel_has_a_best_size(self):
        sizes = list(range(1, 62, 2))
        errors = [loafing_panel(n, 0.7, 0.25, 0.25) for n in sizes]
        best = sizes[errors.index(min(errors))]
        self.assertTrue(5 < best < 31)

    def test_with_strong_loafing_one_reviewer_beats_any_panel(self):
        self.assertLess(loafing_panel(1, 0.7, 0.25, 0.5), loafing_panel(3, 0.7, 0.25, 0.5))


if __name__ == '__main__':
    unittest.main()
