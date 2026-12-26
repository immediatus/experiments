"""The Part 2 charts read from sections T11 and T12: the copied lookback and decoupling converts."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures'), os.path.join(HERE, '..', '..', 'tools')]
from figspec import decoupling_rows, fig_decoupling, fig_lookback, lookback_rows  # noqa: E402

TEXT = """T11 the copied lookback: v6 small topology, partition 3 INACTIVE 1 h into the run, the hour before it asked of a querier every hour from 10 h to 26 h after; seed 1, one run per arm
  defaults             acked 23500; missing at hours 10 to 26: 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0; failed -; partition left no
  lookback_raised      acked 23500; missing at hours 10 to 26: 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0; failed -; partition left no
  store_after_raised   acked 23500; missing at hours 10 to 26: 0 0 0 5399 5399 5399 5399 23500 23500 23500 23500 23500 23500 23500 0 0 0; failed -; partition left no
  copied               acked 23500; missing at hours 10 to 26: 0 0 0 0 5399 5399 5399 23500 23500 23500 23500 23500 23500 23500 0 0 0; failed -; partition left no
  copied_and_retained  acked 23500; missing at hours 10 to 26: 0 0 0 0 5399 5399 5399 5399 5399 5399 5399 5399 5399 5399 0 0 0; failed -; partition left no
  ingesters_raised     acked 23500; missing at hours 10 to 26: 0 0 0 0 5399 5399 5399 5399 5399 5399 5399 5399 5399 5399 0 0 0; failed -; partition left no
  all_raised           acked 23500; missing at hours 10 to 26: 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0; failed -; partition left no
  all_but_idle_timeout acked 23500; missing at hours 10 to 26: 0 0 0 0 5399 5399 5399 5399 5399 5399 5399 5399 5399 5399 0 0 0; failed -; partition left no
T12 heavy queries against v5 and v6: 32 tenants writing, extra readers 0,32,64 from 600 s, seeds 1,2,3,4,5
  v5 readers=0  busiest ingester 0.582 [0.540, 0.585] push p99 s 0.1743 [0.1113, 0.2532] strong wait p99 s - probe p50 s 0.047 [0.047, 0.053] heavy answered 0 [0, 0] failed 0 [0, 0]
  v5 readers=32 busiest ingester 0.997 [0.985, 1.000] push p99 s 0.5751 [0.4126, 0.9441] strong wait p99 s - probe p50 s 0.676 [0.505, 0.829] heavy answered 7733 [5471, 8179] failed 1639 [1190, 3897]
  v5 readers=64 busiest ingester 0.999 [0.991, 1.000] push p99 s 0.5876 [0.4103, 0.9480] strong wait p99 s - probe p50 s 0.704 [0.548, 0.890] heavy answered 7827 [5472, 8281] failed 11141 [10687, 13498]
  v6 readers=0  busiest ingester 0.530 [0.525, 0.531] push p99 s 0.0081 [0.0081, 0.0081] strong wait p99 s 2.610 [2.043, 2.724] probe p50 s 1.190 [1.098, 1.385] heavy answered 0 [0, 0] failed 0 [0, 0]
  v6 readers=32 busiest ingester 0.719 [0.699, 0.771] push p99 s 0.0081 [0.0081, 0.0081] strong wait p99 s 3.036 [2.942, 3.623] probe p50 s 1.426 [1.329, 1.808] heavy answered 9586 [9584, 9596] failed 0 [0, 0]
  v6 readers=64 busiest ingester 0.904 [0.864, 0.970] push p99 s 0.0081 [0.0081, 0.0081] strong wait p99 s 4.656 [4.265, 6.489] probe p50 s 2.624 [2.154, 2.840] heavy answered 19085 [17988, 19138] failed 0 [0, 984]
  v5 push p99 at 64 readers over twice that at 0 in 5 of 5 seeds; v6 strong wait p99 rising 0 < 32 < 64 in 5 of 5
"""


class Lookback(unittest.TestCase):
    def test_reads_every_arm_with_its_missing_samples_hour_by_hour(self):
        rows = lookback_rows(TEXT)
        self.assertEqual(len(rows), 8)
        acked, missing = rows['store_after_raised']
        self.assertEqual(acked, 23500)
        self.assertEqual(missing[13], 5399)
        self.assertEqual(missing[17], 23500)
        self.assertEqual(sorted(missing), list(range(10, 27)))

    def test_one_band_per_outcome_in_the_order_the_settings_are_raised(self):
        f = fig_lookback(TEXT)
        labels = [e['s'] for e in f.spec['els'] if e['t'] == 'txt' and e.get('row')]
        self.assertEqual(len(labels), 6)
        self.assertTrue(labels[0].startswith('defaults'))
        self.assertTrue(labels[-1].startswith('all seven'))

    def test_every_missing_hour_is_drawn_and_no_complete_hour_is(self):
        f = fig_lookback(TEXT)
        rects = [e for e in f.spec['els'] if e['t'] == 'rect']
        covered = sum(round(e['x1'] - e['x0']) for e in rects)
        # store cut-off 11 hours, copied 10, retained 10, all but the idle timeout 10
        self.assertEqual(covered, 11 + 10 + 10 + 10)
        self.assertEqual({e['c'] for e in rects}, {'b', 'a'})

    def test_a_band_merges_only_arms_with_the_same_outcome(self):
        broken = TEXT.replace('ingesters_raised     acked 23500; missing at hours 10 to 26: 0 0 0 0 5399',
                              'ingesters_raised     acked 23500; missing at hours 10 to 26: 0 0 0 0 0')
        with self.assertRaises(AssertionError):
            fig_lookback(broken)

    def test_the_text_has_no_semicolons(self):
        f = fig_lookback(TEXT)
        self.assertNotIn(';', f.aria + f.caption)


class Decoupling(unittest.TestCase):
    def test_reads_medians_and_spans_per_version_and_load(self):
        rows = decoupling_rows(TEXT)
        self.assertEqual(rows[5, 64]['push'], (0.5876, 0.4103, 0.948))
        self.assertEqual(rows[6, 32]['wait'], (3.036, 2.942, 3.623))
        self.assertIsNone(rows[5, 0]['wait'])

    def test_three_series_on_one_logarithmic_axis_in_seconds(self):
        f = fig_decoupling(TEXT)
        self.assertTrue(f.spec['Y']['log'])
        lines = [e for e in f.spec['els'] if e['t'] == 'line' and len(e['pts']) == 3]
        self.assertEqual(len(lines), 3)
        self.assertEqual([p[0] for p in lines[0]['pts']], [0, 32, 64])

    def test_every_point_carries_its_spread_over_the_seeds(self):
        f = fig_decoupling(TEXT)
        whiskers = [e for e in f.spec['els'] if e['t'] == 'line' and len(e['pts']) == 2]
        self.assertEqual(len(whiskers), 9)

    def test_every_series_is_labelled(self):
        f = fig_decoupling(TEXT)
        labels = ' '.join(e['s'] for e in f.spec['els'] if e['t'] == 'txt')
        for name in ('version 5', 'version 6', 'wait'):
            self.assertIn(name, labels)
        self.assertNotIn(';', f.aria + f.caption)


if __name__ == '__main__':
    unittest.main()
