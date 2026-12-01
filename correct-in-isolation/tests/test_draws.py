"""Checks the random draws every simulation shares (model/draws.py): a Pareto draw above its minimum, with the
tail its exponent sets, reproducible from the seed.

Run: python3 -m unittest discover -s tests
"""
import math
import os
import random
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

import unittest

from draws import pareto_draw


class Pareto(unittest.TestCase):
    """At or above the minimum; survival x^-alpha; the same seed gives the same draws."""

    def test_draws_lie_at_or_above_the_minimum(self):
        rng = random.Random(1)
        self.assertGreaterEqual(min(pareto_draw(rng, 1.5, 2.0) for _ in range(10000)), 2.0)

    def test_survival_follows_the_exponent(self):
        rng = random.Random(2)
        xs = [pareto_draw(rng, 2.0) for _ in range(40000)]
        self.assertAlmostEqual(sum(1 for x in xs if x > 3.0) / len(xs), 3.0 ** -2.0, delta=0.01)

    def test_one_seed_one_sequence(self):
        a, b = random.Random(3), random.Random(3)
        self.assertEqual([pareto_draw(a, 1.2, 5.0) for _ in range(5)], [pareto_draw(b, 1.2, 5.0) for _ in range(5)])

    def test_inverse_transform_of_one_uniform(self):
        rng, ref = random.Random(4), random.Random(4)
        self.assertEqual(pareto_draw(rng, 1.5, 2.0), 2.0 * (1.0 - ref.random()) ** (-1.0 / 1.5))
        self.assertTrue(math.isfinite(pareto_draw(rng, 0.5)))


if __name__ == '__main__':
    unittest.main()
