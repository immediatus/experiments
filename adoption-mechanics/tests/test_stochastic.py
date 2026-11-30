"""Checks the stochastic members of Part 1 (Proposition 2 (ii)): members who choose by logit, quantal response
with an error rate at a margin of one signal, and a public belief updated by the exact likelihood of each noisy
action. The public belief is calibrated, noise makes wrong cascades self-correct, and without noise they persist.

Run: python3 -m unittest discover -s tests
"""
import math
import os
import random
import sys
import unittest

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

from stochastic import action_likelihood, logit_blind, logit_rate, logit_runs, logit_sequence


class Rate(unittest.TestCase):
    """The logit precision is read from an error rate at a margin of one signal."""

    def test_the_error_rate_is_reproduced_at_one_signal(self):
        q, e = 0.7, 0.2
        lam = logit_rate(e, q)
        self.assertAlmostEqual(1.0 / (1.0 + math.exp(lam * (2 * q - 1))), e)

    def test_an_informative_action_at_every_finite_belief(self):
        lam = logit_rate(0.2, 0.7)
        for x in (-6.0, -1.0, 0.0, 0.85, 3.0, 9.0):
            plus, minus = action_likelihood(x, 0.7, lam)
            self.assertGreater(plus, minus)


class Sequence(unittest.TestCase):
    """A run of noisy members and its public belief."""

    def test_the_public_belief_is_calibrated(self):
        rng = random.Random(3)
        lam, q = logit_rate(0.2, 0.7), 0.7
        bins: dict[int, list[float]] = {}
        for _ in range(20000):
            state = 1 if rng.random() < 0.5 else -1
            signals = [state if rng.random() < q else -state for _ in range(8)]
            _, belief = logit_sequence(signals, q, lam, rng)
            cell = bins.setdefault(round(belief[-1]), [0.0, 0.0, 0])
            cell[0] += state == 1
            cell[1] += 1.0 / (1.0 + math.exp(-belief[-1]))
            cell[2] += 1
        for x, (hits, predicted, n) in bins.items():
            if n >= 2000:
                self.assertAlmostEqual(hits / n, predicted / n, delta=0.025, msg='bin %d' % x)

    def test_noise_makes_wrong_cascades_self_correct_slowly(self):
        shares = [logit_runs(n, 0.7, 0.2, 3000, 1)['belief_wrong'] for n in (30, 100, 400)]
        self.assertTrue(shares[0] > shares[1] > shares[2])
        self.assertLess(shares[2], 0.06)
        self.assertGreater(shares[2], 0.01)

    def test_without_noise_a_wrong_cascade_persists(self):
        self.assertGreater(logit_runs(400, 0.7, 1e-6, 3000, 1)['belief_wrong'], 0.1)



class BlindAndCapture(unittest.TestCase):
    """A blind vote under the same noise, and a shared verdict heard first (Proposition 7 under noise)."""

    def test_a_blind_vote_of_independent_members_is_binomial(self):
        n, q, e = 15, 0.7, 0.2
        right = q * (1 - e) + (1 - q) * e
        exact = math.fsum(math.comb(n, k) * (1 - right) ** k * right ** (n - k) for k in range(n // 2 + 1, n + 1))
        got = logit_blind(n, q, e, 40000, 2)['majority_wrong']
        self.assertAlmostEqual(got, exact, delta=4 * math.sqrt(exact * (1 - exact) / 40000))

    def test_without_noise_a_verdict_heard_first_captures_the_panel(self):
        r = logit_blind(15, 0.7, 1e-6, 20000, 3, verdict=0.9)
        self.assertAlmostEqual(r['majority_wrong'], 0.1, delta=0.01)

    def test_capture_by_a_sharper_verdict_survives_noise_in_either_order(self):
        for e in (0.1, 0.3):
            self.assertAlmostEqual(logit_runs(15, 0.7, e, 20000, 4, verdict=0.9)['majority_wrong'], 0.1, delta=0.01)
            self.assertAlmostEqual(logit_blind(15, 0.7, e, 20000, 4, verdict=0.9)['majority_wrong'], 0.1, delta=0.01)

    def test_a_verdict_weaker_than_one_signal_does_not_capture(self):
        steered = logit_runs(15, 0.7, 0.2, 20000, 4, verdict=0.6)['majority_wrong']
        self.assertLess(steered, 0.4 - 0.1)


if __name__ == '__main__':
    unittest.main()
