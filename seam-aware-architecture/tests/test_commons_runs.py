"""Part 4 on the query path's queue (the M10 design note): the copies' adaptive limits, a pooled limit and the queue owner's cap,
at the same offered load and a varying number of frontend copies.

Run: python3 -m unittest discover -s tests -p test_commons_runs.py
"""
import unittest

import model_path  # noqa: F401
from incidence.commons import commons_run


def median(r):
    lat = sorted(r['latencies'])
    return lat[len(lat) // 2]


class CommonsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {(p, k): commons_run(p, k, 1, duration=420.0) for p in ('copy', 'pooled', 'owner') for k in (1, 8)}

    def test_the_offered_load_is_the_same_at_every_k(self):
        for p in ('copy', 'pooled', 'owner'):
            a, b = self.runs[(p, 1)]['offered'], self.runs[(p, 8)]['offered']
            self.assertAlmostEqual(a, b, delta=0.02 * a)

    def test_more_copies_raise_the_delay_under_client_limits_pooled_or_not(self):
        for p in ('copy', 'pooled'):
            self.assertGreater(median(self.runs[(p, 8)]), 1.5 * median(self.runs[(p, 1)]), p)

    def test_the_owners_cap_holds_the_delay_whatever_the_copies(self):
        one, eight = median(self.runs[('owner', 1)]), median(self.runs[('owner', 8)])
        self.assertAlmostEqual(eight, one, delta=0.1 * one)
        for p in ('copy', 'pooled'):
            self.assertLess(eight, median(self.runs[(p, 1)]))

    def test_an_unknown_policy_is_refused(self):
        with self.assertRaises(ValueError):
            commons_run('fair', 1, 1)


if __name__ == '__main__':
    unittest.main()
