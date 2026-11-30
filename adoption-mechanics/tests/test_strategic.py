"""Checks strategic voting at unanimous gates (Part 1): common-value approvers with binary signals under unanimity,
voting sincerely, in the symmetric equilibrium of Feddersen and Pesendorfer, and by logit (quantal response).

Run: python3 -m unittest discover -s tests
"""
import math
import os
import sys
import unittest

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

from stochastic import logit_rate
from strategic import logit_unanimity, pivotal_posterior, sincere_unanimity, strategic_unanimity


class Sincere(unittest.TestCase):
    def test_every_gate_must_see_a_good_signal(self):
        better, worse = sincere_unanimity(3, 0.7)
        self.assertAlmostEqual(better, 0.343)
        self.assertAlmostEqual(worse, 0.027)


class Strategic(unittest.TestCase):
    """The symmetric equilibrium in which an approver with a bad signal approves with some probability."""

    def test_two_gates_vote_their_signals(self):
        self.assertEqual(strategic_unanimity(2, 0.7)[0], 0.0)

    def test_a_bad_signal_is_indifferent_when_pivotal(self):
        for g in (3, 5, 7):
            mix = strategic_unanimity(g, 0.7)[0]
            self.assertAlmostEqual(pivotal_posterior(g, 0.7, -1, 1.0, mix), 0.5)

    def test_worse_designs_pass_more_often_as_gates_are_added(self):
        worse = [strategic_unanimity(g, 0.7)[2] for g in range(3, 8)]
        self.assertTrue(all(b > a for a, b in zip(worse, worse[1:])))


class Logit(unittest.TestCase):
    """Logit choice at the gates: the laboratory's group-level pattern."""

    def test_the_choices_are_a_fixed_point(self):
        lam = logit_rate(0.1, 0.7)
        good, bad, _, _ = logit_unanimity(4, 0.7, lam)
        for s, p in ((1, good), (-1, bad)):
            posterior = pivotal_posterior(4, 0.7, s, good, bad)
            self.assertAlmostEqual(p, 1.0 / (1.0 + math.exp(-lam * (2 * posterior - 1))), places=9)

    def test_worse_designs_pass_less_often_as_gates_are_added(self):
        lam = logit_rate(0.1, 0.7)
        worse = [logit_unanimity(g, 0.7, lam)[3] for g in range(2, 8)]
        self.assertTrue(all(b < a for a, b in zip(worse, worse[1:])))


if __name__ == '__main__':
    unittest.main()
