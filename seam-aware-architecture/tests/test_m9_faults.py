"""The media faults of Milestone 9 (ruling M9-h): every fault names the medium it changes. Fast: no run.

Run: python3 -m unittest discover -s tests -p test_m9_faults.py
"""
import unittest

import model_path  # noqa: F401
from cairn.scenario.faults import FAULTS


class FaultTest(unittest.TestCase):

    def test_every_fault_names_its_medium(self):
        self.assertEqual(set(FAULTS), {'bucket', 'cache', 'overrides', 'gossip', 'log', 'cpu'})
        self.assertEqual(FAULTS['cpu'][0], 'ingester')


if __name__ == '__main__':
    unittest.main()
