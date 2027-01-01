"""Scoring the drawings of a simulated Cairn v6 run against its truth. Simulation tests (experiment.json).

Run: python3 -m unittest discover -s tests -p test_score_runs.py
"""
import unittest

import model_path  # noqa: F401
from incidence.score import media_of, run_v6, score


class RunTest(unittest.TestCase):
    def test_a_short_run_scores_every_instrument_against_its_truth(self):
        r = run_v6(0.1, 13 * 3600.0, step=120.0)
        self.assertEqual(set(r['drawings']), {'configuration', 'mimir', 'ebpf', 'placement'})
        media = media_of(r['truth'])
        self.assertIn('gossip:memberlist', media)
        self.assertEqual(score(media, [r['drawings']['configuration']])['drawn'], score(media, [])['parties'])
        mimir = score(media, [r['drawings']['mimir']])
        self.assertEqual({x['medium'] for x in mimir['rows'] if x['drawn'] == 'node'},
                         {'queue:query-scheduler', 'queue:ruler-query-scheduler'})
        self.assertEqual(score(media, [r['drawings']['placement']])['drawn'], 0)  # one process per host in Cairn


if __name__ == '__main__':
    unittest.main()
