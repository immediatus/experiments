"""The anomalies and rankers of Milestone 9 (T14) on simulated fault runs of Cairn v6, and their forked runs.
Simulation tests (experiment.json).

Run: python3 -m unittest discover -s tests -p test_rca_runs.py
"""
import gc
import os
import unittest

import model_path  # noqa: F401
from incidence.rca import fault_run, fault_runs


class ForkTest(unittest.TestCase):
    def test_the_heap_is_frozen_when_each_child_is_forked_and_thawed_after(self):
        seen, real = [], os.fork

        def fork():
            seen.append(gc.get_freeze_count())
            return real()
        os.fork = fork
        try:
            fault_runs(1, ('none',), at=120.0, duration=30.0, baseline=60.0)
        finally:
            os.fork = real
        self.assertTrue(seen and all(n > 0 for n in seen), seen)
        self.assertEqual(gc.get_freeze_count(), 0)

    def test_a_child_s_error_reaches_the_parent(self):
        with self.assertRaisesRegex(RuntimeError, 'unknown fault'):
            fault_runs(1, ('no-such-fault',), at=120.0, duration=30.0, baseline=60.0)


class FaultRunTest(unittest.TestCase):
    def test_a_quiet_run_is_undetected_and_reports_no_ranking(self):
        r = fault_run('none', 1, at=1200.0, duration=300.0, baseline=600.0)
        self.assertFalse(r['detected'])
        self.assertEqual((r['walk'], r['magnitude'], r['register_rule']), ([], [], []))

    def test_a_fault_run_reports_every_ranker_and_the_target(self):
        r = fault_run('log', 1, at=1200.0, duration=300.0, baseline=600.0)
        self.assertEqual(r['target'], 'topic:ingest')
        self.assertTrue(r['detected'])
        self.assertIn('topic:ingest', r['register'])
        self.assertEqual(len(r['register_rule']), 3)
        self.assertEqual(r['walk_is_party'], r['walk'][0] in r['register']['topic:ingest'])

    def test_a_forked_fault_run_equals_a_straight_one(self):
        straight = [fault_run(f, 1, at=1200.0, duration=300.0, baseline=600.0) for f in ('log', 'none')]
        forked = fault_runs(1, ('log', 'none'), at=1200.0, duration=300.0, baseline=600.0)
        self.assertEqual(forked, straight)


if __name__ == '__main__':
    unittest.main()
