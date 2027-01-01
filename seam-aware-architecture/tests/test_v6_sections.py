"""Two of v6's acceptance scenarios, checked on the sections reproduce.py freezes.

T11 (the copied lookback) and T12 (heavy queries against v5 and v6) are whole deployments run for up to 27 simulated
hours. reproduce.py --check reruns them and compares their output with expected/results.txt byte for byte, so these
tests read that file through the parsers the figures use (figures/figspec.py) and check the mechanism each section
shows, without running the simulation a second time.
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures'), os.path.join(HERE, '..', '..', 'tools')]
from figspec import closing_row, decoupling_rows, lookback_rows  # noqa: E402

with open(os.path.join(HERE, '..', 'expected', 'results.txt'), encoding='utf-8') as f:
    TEXT = f.read()


class CopiedLookback(unittest.TestCase):
    """T11: queriers ask the ingesters for 13 h by default; a setting raised alone leaves a window the ingesters no
    longer hold and the store is not yet asked for."""

    def setUp(self):
        self.arms = lookback_rows(TEXT)

    def test_every_arm_ran_with_samples_and_removed_the_partition(self):
        self.assertEqual(len(self.arms), 8)
        for arm, r in self.arms.items():
            self.assertGreater(r['acked'], 0, arm)
            self.assertFalse(r['left'], arm)  # deleted once INACTIVE for its delay and without owners
            self.assertEqual(r['failed'], '-', arm)

    def test_settings_raised_together_or_not_at_all_lose_nothing(self):
        for arm in ('defaults', 'lookback_raised', 'all_raised'):
            self.assertEqual(set(self.arms[arm]['missing'].values()), {0}, arm)

    def test_a_setting_raised_alone_loses_samples_between_the_ingesters_and_the_store(self):
        for arm in ('store_after_raised', 'copied', 'copied_and_retained', 'ingesters_raised', 'all_but_idle_timeout'):
            missing = self.arms[arm]['missing']  # asked of ingesters until 24 h, then of the store
            self.assertEqual({n for h, n in missing.items() if h < 13 or h >= 24}, {0}, arm)
            self.assertGreater(min(n for h, n in missing.items() if 15 <= h <= 23), 0, arm)

    def test_ingesters_that_keep_everything_lose_only_the_idle_partition(self):
        # the queriers stop asking the partition that stopped receiving samples after their own retention (13 h), and
        # without that its ingesters close its idle TSDB after -blocks-storage.tsdb.close-idle-tsdb-timeout (13 h)
        for arm in ('copied_and_retained', 'ingesters_raised', 'all_but_idle_timeout'):
            r = self.arms[arm]
            self.assertLess(max(r['missing'].values()), r['acked'], arm)


class HeavyQueries(unittest.TestCase):
    """T12: heavy queries slow writes only where writes and queries share the ingesters."""

    def setUp(self):
        self.cells, self.closing = decoupling_rows(TEXT), closing_row(TEXT, 'T12')

    def test_every_version_and_load_is_reported(self):
        self.assertEqual(sorted(self.cells), [(v, h) for v in (5, 6) for h in (0, 32, 64)])
        self.assertTrue(all(self.cells[5, h]['wait'] is None for h in (0, 32, 64)))  # v5 has no strong reads

    def test_a_v6_write_is_acknowledged_by_the_log_at_every_load(self):
        for h in (0, 32, 64):
            self.assertLess(self.cells[6, h]['push'][2], 0.05, h)  # the highest seed's push p99

    def test_v5_queries_slow_the_writes_in_every_seed(self):
        m = re.match(r'v5 push p99 at 64 readers over twice that at 0 in (\d+) of (\d+) seeds', self.closing)
        self.assertIsNotNone(m, self.closing)
        self.assertEqual(m.group(1), m.group(2))

    def test_v6_queries_slow_the_strong_reads_in_every_seed(self):
        # the lowest seed's wait at 64 readers lies above the highest seed's at none, so it rose in every seed
        self.assertGreater(self.cells[6, 64]['wait'][1], self.cells[6, 0]['wait'][2])


class Parsing(unittest.TestCase):
    """The parsers refuse rows they do not recognize, so a changed section fails here and not silently."""

    def test_a_t11_row_with_a_missing_hour_is_refused(self):
        with self.assertRaises(ValueError):
            lookback_rows(TEXT.replace(': 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0;', ': 0 0;', 1))

    def test_a_t12_row_in_another_shape_is_refused(self):
        with self.assertRaises(ValueError):
            decoupling_rows(TEXT.replace('push p99 s', 'push p95 s', 1))


if __name__ == '__main__':
    unittest.main()
