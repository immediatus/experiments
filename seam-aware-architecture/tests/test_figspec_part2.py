"""The Part 2 charts read from sections T11 and T12: the copied lookback and decoupling converts."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures'), os.path.join(HERE, '..', '..', 'tools')]
from figspec import decoupling_rows, fig_decoupling, fig_lookback, fig_window, lookback_rows  # noqa: E402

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
  v6 readers=0  busiest ingester 0.530 [0.525, 0.531] push p99 s 0.0081 [0.0081, 0.0081] strong wait p99 s 2.610 [2.043, 2.724] probe p50 s 1.190 [1.079, 1.385] heavy answered 0 [0, 0] failed 0 [0, 0]
  v6 readers=32 busiest ingester 0.717 [0.699, 0.772] push p99 s 0.0081 [0.0081, 0.0081] strong wait p99 s 2.999 [2.703, 3.445] probe p50 s 1.477 [1.335, 1.774] heavy answered 9588 [9581, 9592] failed 0 [0, 0]
  v6 readers=64 busiest ingester 0.902 [0.864, 0.969] push p99 s 0.0081 [0.0081, 0.0081] strong wait p99 s 4.574 [4.376, 6.091] probe p50 s 2.583 [2.203, 3.139] heavy answered 19077 [18016, 19153] failed 0 [0, 961]
  v5 push p99 at 64 readers over twice that at 0 in 5 of 5 seeds; v6 strong wait p99 rising 0 < 32 < 64 in 4 of 5
"""


class Lookback(unittest.TestCase):
    def test_reads_every_arm_with_its_missing_samples_hour_by_hour(self):
        rows = lookback_rows(TEXT)
        self.assertEqual(len(rows), 8)
        arm = rows['store_after_raised']
        acked, missing = arm['acked'], arm['missing']
        self.assertEqual((acked, arm['failed'], arm['left']), (23500, '-', False))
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
        self.assertEqual(rows[6, 32]['wait'], (2.999, 2.703, 3.445))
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


class Window(unittest.TestCase):
    T18 = 'T18 window of a simultaneous change: copies switch at independent uniform moments of T; exposure and both live as a share of T, exact and from 20000 seeded draws (mean, standard error)\n  exact, a = b = 1 to 24: exposure 0.3333 0.6000 0.7143 0.7778 0.8182 0.8462 0.8667 0.8824 0.8947 0.9048 0.9130 0.9200 0.9259 0.9310 0.9355 0.9394 0.9429 0.9459 0.9487 0.9512 0.9535 0.9556 0.9574 0.9592\n  exact, a = b = 1 to 24: both 0.0000 0.1333 0.3000 0.4254 0.5159 0.5826 0.6334 0.6732 0.7053 0.7316 0.7536 0.7723 0.7884 0.8023 0.8145 0.8253 0.8349 0.8435 0.8513 0.8583 0.8647 0.8705 0.8759 0.8808\n  a=1  b=1  lifetime 0.0 T: exposure 0.3333, drawn 0.3353 (0.0017); both 0.0000, drawn 0.0000 (0.0000)\n  a=2  b=2  lifetime 0.0 T: exposure 0.6000, drawn 0.5991 (0.0014); both 0.1333, drawn 0.1313 (0.0011)\n  a=3  b=3  lifetime 0.0 T: exposure 0.7143, drawn 0.7126 (0.0011); both 0.3000, drawn 0.2999 (0.0015)\n  a=4  b=4  lifetime 0.0 T: exposure 0.7778, drawn 0.7783 (0.0009); both 0.4254, drawn 0.4252 (0.0014)\n  a=6  b=6  lifetime 0.0 T: exposure 0.8462, drawn 0.8464 (0.0007); both 0.5826, drawn 0.5818 (0.0012)\n  a=8  b=8  lifetime 0.0 T: exposure 0.8824, drawn 0.8822 (0.0005); both 0.6732, drawn 0.6718 (0.0010)\n  a=12 b=12 lifetime 0.0 T: exposure 0.9200, drawn 0.9202 (0.0004); both 0.7723, drawn 0.7730 (0.0007)\n  a=16 b=16 lifetime 0.0 T: exposure 0.9394, drawn 0.9395 (0.0003); both 0.8253, drawn 0.8254 (0.0006)\n  a=24 b=24 lifetime 0.0 T: exposure 0.9592, drawn 0.9590 (0.0002); both 0.8808, drawn 0.8810 (0.0004)\n  a=1  b=3  lifetime 0.0 T: exposure 0.6000, drawn 0.5988 (0.0014); both 0.0000, drawn 0.0000 (0.0000)\n  a=3  b=8  lifetime 0.0 T: exposure 0.8333, drawn 0.8325 (0.0007); both 0.4455, drawn 0.4447 (0.0015)\n  a=3  b=24 lifetime 0.0 T: exposure 0.9286, drawn 0.9282 (0.0003); both 0.4915, drawn 0.4911 (0.0016)\n  a=3  b=8  lifetime 0.5 T: exposure 1.1742, drawn 1.1760 (0.0013); both -, drawn 0.6055 (0.0014)\n  a=3  b=8  lifetime 1.0 T: exposure 1.6667, drawn 1.6659 (0.0014); both -, drawn 0.6100 (0.0014)\n  a=3  b=8  lifetime 4.0 T: exposure 4.6667, drawn 4.6663 (0.0014); both -, drawn 0.6119 (0.0014)\n'

    def test_the_aria_counts_one_copy_in_the_singular(self):
        aria = fig_window(self.T18).aria
        self.assertIn('1 copy: 0.33 and 0.00.', aria)
        self.assertNotIn('1 copies', aria)
        self.assertIn('2 copies: 0.60 and 0.13.', aria)


if __name__ == '__main__':
    unittest.main()
