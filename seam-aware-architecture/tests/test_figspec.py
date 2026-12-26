"""Part 1's arity plane, built from the frozen T1 and T2 results."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures'), os.path.join(HERE, '..', '..', 'tools')]

from figspec import activation_rows, figures, media, skew_rows, trap_rows  # noqa: E402

BRITISH = re.compile(r'\b(behaviour|labell|modell|centre|recognis|synchronis|visualis|neighbour|licence|grey\b|analys(?:e|ed)\b|favour|defence|catalogue|colour|organis|optimis)', re.I)
RESULTS = os.path.join(HERE, '..', 'expected', 'results.txt')
SAMPLE = '''T1 Mimir header
  components 12
  ring:compactor                     |P|=1  n=1   no-seam missing=1 lost=-
  bucket:blocks-bucket               |P|=5  n=19  node   missing=2 lost=more ends,more copies
  queue:query-scheduler              |P|=3  n=10  edges  missing=1 lost=more ends,inside,more copies
T2 Tally header
  v1 seed 1, 10 calls: 1 media, 1 seams; drawn as node 0, as edges 0, absent 1
    kv:collectors/ring             |P|=3  n=10  absent  missing=3 lost=more ends,inside,more copies
        parties distributor:r[1] ingester:r+w(cas)[1] querier:r[1]
  v4 seed 1, 10 calls: 1 media, 1 seams; drawn as node 1, as edges 0, absent 0
    cache:metadata-cache           |P|=3  n=7   node    missing=0 lost=more copies
        parties querier:r[1]
'''


class Media(unittest.TestCase):
    def test_reads_t1_media_with_how_they_are_drawn(self):
        got = media(SAMPLE, 'T1')
        self.assertEqual(got, [('ring:compactor', 1, 1, 'no-seam'), ('bucket:blocks-bucket', 5, 19, 'node'),
                               ('queue:query-scheduler', 3, 10, 'edges')])

    def test_reads_one_tally_version(self):
        self.assertEqual(media(SAMPLE, 'T2', version=4), [('cache:metadata-cache', 3, 7, 'node')])
        self.assertEqual(media(SAMPLE, 'T2', version=1), [('kv:collectors/ring', 3, 10, 'absent')])


class Plane(unittest.TestCase):
    def setUp(self):
        self.figs = {f.name: f for f in figures(RESULTS) if f.name.startswith('arity-')}

    def points(self, name):
        return [e for e in self.figs[name].spec['els'] if e['t'] == 'pt' and e.get('r', 4) <= 5]

    def test_two_panels_one_per_system(self):
        self.assertEqual(sorted(self.figs), ['arity-mimir', 'arity-tally'])

    def test_every_medium_is_one_point(self):
        self.assertEqual(len(self.points('arity-mimir')), 22)
        self.assertEqual(len(self.points('arity-tally')), 10)

    def test_no_seam_sits_where_an_arrow_suffices(self):
        for name in self.figs:
            self.assertFalse([p for p in self.points(name) if round(p['x']) == 2 and p['y'] == 2])

    def test_marks_encode_how_the_drawing_shows_each_medium(self):
        mimir = self.points('arity-mimir')
        self.assertEqual(sum(1 for p in mimir if not p.get('open') and p['c'] == 'b'), 2)  # nodes
        self.assertEqual(sum(1 for p in mimir if p['c'] == 'a'), 1)  # drawn as arrows
        self.assertEqual(sum(1 for p in mimir if p.get('open')), 19)  # absent, the compactor ring included

    def test_the_aria_names_every_medium(self):
        self.assertIn('blocks-bucket', self.figs['arity-mimir'].aria)
        self.assertIn('kv:ruler', self.figs['arity-tally'].aria)

    def test_spread_points_stay_nearer_their_own_component_count(self):
        for name in self.figs:
            with open(RESULTS, encoding='utf-8') as fh:
                text = fh.read()
            rows = media(text, 'T1') if name == 'arity-mimir' else media(text, 'T2', 4)
            for p, r in zip(self.points(name), rows):
                self.assertLess(abs(p['x'] - r[1]), 0.36, (name, r[0], p['x']))

    def test_no_label_claims_an_arrow_suffices(self):
        for name in self.figs:
            texts = [e['s'] for e in self.figs[name].spec['els'] if e['t'] == 'txt']
            self.assertFalse([t for t in texts if 'arrow suffices' in t], name)
            self.assertTrue([t for t in texts if 'ends and copies' in t], name)

    def test_captions_lead_with_the_component_census(self):
        mimir = self.figs['arity-mimir'].caption
        self.assertIn('10 have a single component, 10 have three or more', mimir)
        self.assertIn('only one has exactly two', mimir)
        self.assertIn('labeled', mimir)
        tally = self.figs['arity-tally'].caption
        self.assertIn('5 have a single component, 4 have three or more', tally)
        self.assertIn('shows two components', tally)

    def test_the_aria_counts_agree_in_number(self):
        for name in self.figs:
            self.assertFalse(re.findall(r'\b1 (components|processes)\b', self.figs[name].aria), name)
            self.assertIn('1 component,', self.figs[name].aria)

    def test_the_tally_caption_states_what_its_instrument_cannot_see(self):
        # calls show reads and writes, never control, so the scheduler is not a party of its own queue; counted
        # as Mimir's extraction counts it, the queue has three components and no Tally v4 seam has two
        tally = self.figs['arity-tally'].caption
        self.assertIn('cannot see control', tally)
        self.assertIn('no seam has exactly two', tally)

    def test_the_queue_label_says_which_dot_is_drawn_as_arrows(self):
        texts = [e['s'] for e in self.figs['arity-mimir'].spec['els'] if e['t'] == 'txt']
        self.assertTrue([t for t in texts if 'scheduler queues' in t and 'red' in t])

    def test_the_tally_queue_label_carries_its_count_with_control(self):
        texts = [e['s'] for e in self.figs['arity-tally'].spec['els'] if e['t'] == 'txt']
        self.assertTrue([t for t in texts if t.startswith('scheduler queue') and '3 with its scheduler' in t])

    def test_figure_text_uses_american_spelling(self):
        for f in figures(RESULTS):
            text = ' '.join([f.caption, f.aria] + [e.get('s', '') for e in f.spec.get('els', [])])
            self.assertFalse(BRITISH.findall(text), f.name)

    def test_the_one_component_cluster_is_labelled(self):
        texts = [e['s'] for e in self.figs['arity-mimir'].spec['els'] if e['t'] == 'txt']
        self.assertTrue([t for t in texts if t.startswith('one component:')])


SAMPLE_INSIDE = """T5 trap on a shared medium: 10 copies at 0.04 of capacity each; amplified load of k copies, seam size
  A=2 loads 0.08 0.16 seam-size none
  A=3 loads 0.12 0.24 seam-size 9
T6 view skew: copies rereading every 10 s on independent timers; mean seconds of disagreement
  closed 1:0.000 2:3.333 31:9.375
  simulated 2:3.311 31:9.374
  stamped lead 12 s, clock spread 0.010 s
  stamped-closed 2:0.003333 31:0.009375
  stamped-simulated 2:0.003301 31:0.009371
  moments reload 0.512 9.871 4.200
  moments stamped 12.0004 12.0091 12.0050
"""


class Inside(unittest.TestCase):
    def setUp(self):
        self.figs = {f.name: f for f in figures(RESULTS)}

    def test_reads_the_trap_and_the_skew(self):
        self.assertEqual(trap_rows(SAMPLE_INSIDE), [(2, [0.08, 0.16], None), (3, [0.12, 0.24], 9)])
        self.assertEqual(skew_rows(SAMPLE_INSIDE), ([(1, 0.0), (2, 3.333), (31, 9.375)], [(2, 3.311), (31, 9.374)]))

    def test_the_trap_chart_has_one_line_per_amplification_and_marks_each_seam_size(self):
        f = self.figs['trap']
        lines = [e for e in f.spec['els'] if e['t'] == 'line']
        self.assertEqual(len(lines), 3)
        marks = [(e['x'], round(e['y'], 2)) for e in f.spec['els'] if e['t'] == 'pt']
        self.assertEqual(marks, [(9, 1.08), (7, 1.12)])
        self.assertTrue(f.caption.startswith('One copy never fills the medium'))

    def test_the_skew_chart_puts_the_seeded_draws_on_the_closed_form(self):
        f = self.figs['skew']
        curve = [e for e in f.spec['els'] if e['t'] == 'line' and not e.get('dash')][0]
        draws = [e for e in f.spec['els'] if e['t'] == 'pt' and e.get('open')]
        closed = dict((x, y) for x, y in curve['pts'])
        self.assertEqual(len(draws), 6)
        for d in draws:
            self.assertAlmostEqual(d['y'], closed[d['x']], delta=0.06)
        self.assertIn('31', f.caption)
        self.assertTrue(f.caption.startswith('The more copies read a medium'))

    def test_reads_the_stamped_moment_alongside_the_skew(self):
        a = activation_rows(SAMPLE_INSIDE)
        self.assertEqual((a['lead'], a['spread']), (12.0, 0.010))
        self.assertEqual(a['closed'], [(2, 0.003333), (31, 0.009375)])
        self.assertEqual(a['simulated'], [(2, 0.003301), (31, 0.009371)])
        self.assertEqual(a['reload'], [0.512, 9.871, 4.2])
        self.assertEqual(a['stamped'], [12.0004, 12.0091, 12.005])

    def test_the_activation_chart_shows_both_designs_for_the_same_copies_on_one_time_axis(self):
        f = self.figs['activation']
        rows = {}
        for e in f.spec['els']:
            if e['t'] == 'pt':
                rows.setdefault(e['y'], []).append(e['x'])
        self.assertEqual(sorted(len(v) for v in rows.values()), [31, 31])
        reload, stamped = rows[max(rows)], rows[min(rows)]
        self.assertGreater(max(reload) - min(reload), 9.0)
        self.assertLess(max(stamped) - min(stamped), 0.010)
        self.assertGreater(min(stamped), max(reload))
        self.assertTrue(f.caption.startswith('Stamping a change with the moment it takes effect'))
        self.assertTrue(f.aria.startswith('Strip chart.'))
        self.assertIn('chrony', f.caption)

    def test_figures_come_in_post_order(self):
        self.assertEqual([f.name for f in figures(RESULTS)],
                         ['arity-mimir', 'arity-tally', 'trap', 'skew', 'activation',  # Part 1
                          'lookback', 'census', 'decoupling',  # Part 2
                          'coverage', 'blame',  # Part 3
                          'commons', 'divided', 'inspection', 'frontier', 'nesting'])  # Part 4


if __name__ == '__main__':
    unittest.main()
