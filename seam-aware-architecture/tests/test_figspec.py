"""Part 1's arity plane, built from the frozen T1 and T2 results."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures'), os.path.join(HERE, '..', '..', 'tools')]

from figspec import (  # noqa: E402
    activation_rows,
    episodes_rows,
    fig_census,
    fig_episodes,
    fig_frontier,
    fig_grains,
    fig_probe,
    fig_reach,
    fig_retries,
    figures,
    grains_rows,
    media,
    probe_rows,
    retries_rows,
    skew_rows,
    tick_label,
    trap_rows,
)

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
                         ['arity-mimir', 'arity-tally', 'grains', 'trap', 'skew', 'activation',  # Part 1
                          'window', 'lookback', 'census', 'decoupling',  # Part 2
                          'coverage', 'episodes', 'blame', 'reach', 'probe',  # Part 3
                          'commons', 'divided', 'inspection', 'frontier', 'nesting', 'retries'])  # Part 4


class Reach(unittest.TestCase):
    TEXT = ('T17 Mimir 3.2.7 causes by reach: 3 media and 2 components, 5 causes in 3 classes; 4 causes share a class '
            'with another; at most 3 of 5 named in every model (0.60)\n'
            '  bucket:b component:x ring:r    reach x\n'
            '  cache:a cache:c                reach x,y\n'
            'T18 next\n')

    def test_one_column_per_shared_cause_and_one_cell_per_component_it_reaches(self):
        fig = fig_reach(self.TEXT)
        cells = [e for e in fig.spec['els'] if e['t'] == 'rect']
        self.assertEqual(len(cells), 3 + 2 * 2)
        self.assertEqual(sorted({e['c'] for e in cells}), ['b', 'e'])
        self.assertIn('5 causes', fig.caption)
        self.assertIn('at most 3 of the 5', fig.caption)


class Probe(unittest.TestCase):
    TEXT = ('T21 probe region: M/M/1 medium at utilization 0.6, knee 0.90 (mean delay cap 10), local slope 6.25; square '
            'wave of period 400, 10 periods a probe, 1000 probes per amplitude\n'
            '  u=0.05: rise 0.1 (steady state 0.1); implied slope 6.00 (steady-state bias 0.10); rmse 9.00; detected 0.100; '
            'risk 0.0010\n'
            '  u=0.10: rise 0.7 (steady state 0.8); implied slope 7.00 (steady-state bias 2.08); rmse 4.00; detected 0.300; '
            'risk 0.0040\n'
            '  u=0.20: rise 1.9 (steady state 2.5); implied slope 9.00 (steady-state bias 6.00); rmse 6.00; detected 0.800; '
            'risk 0.0300\n'
            'T22 next\n')

    def test_the_rows_are_amplitude_error_detection_and_risk(self):
        head, rows = probe_rows(self.TEXT)
        self.assertEqual(head, {'rho0': 0.6, 'knee': 0.9, 'slope': 6.25})
        self.assertEqual([r['u'] for r in rows], [0.05, 0.10, 0.20])
        self.assertEqual(rows[1], {'u': 0.10, 'rmse': 4.0, 'detected': 0.3, 'risk': 0.004})

    def test_probes_past_the_least_error_are_drawn_open(self):
        f = fig_probe(self.TEXT)
        pts = [e for e in f.spec['els'] if e['t'] == 'pt' and e.get('ax', 'L') == 'L']
        self.assertEqual([bool(e.get('open')) for e in pts], [False, False, True])
        self.assertIn('0.10', f.caption)

class Retries(unittest.TestCase):
    TEXT = ('T22 nested retries: hops of 4/4/4 attempts, product 64; budget share 0.1 per hop, bound 1.331; 20000 '
            'requests per row\n'
            '  p=0.500: exact 2.000, one hop of 4 1.875; drawn 2.005 (0.010), success 1.000; with budget 1.331, success '
            '0.662\n'
            '  p=1.000: exact 64.000, one hop of 4 4.000; drawn 64.000 (0.000), success 0.000; with budget 1.331, '
            'success 0.000\n'
            '  curve, success share: 1 0.1 0.01\n'
            '  curve, nested: 1.000 9.988 47.440\n'
            '  curve, one hop: 1.000 3.439 3.940\n'
            'T23 next\n')

    def test_the_rows_curves_and_bound(self):
        head, rows, curves = retries_rows(self.TEXT)
        self.assertEqual(head, {'product': 64, 'budget': 0.1, 'bound': 1.331, 'requests': 20000})
        self.assertEqual(rows[0], {'p': 0.5, 'exact': 2.0, 'one': 1.875, 'drawn': 2.005, 'success': 1.0, 'held': 1.331,
                                   'held_success': 0.662})
        self.assertEqual(curves['share'], [1.0, 0.1, 0.01])
        self.assertEqual(curves['nested'], [1.0, 9.988, 47.44])

    def test_total_failure_has_no_place_on_a_log_axis_and_is_left_out(self):
        f = fig_retries(self.TEXT)
        xs = [e['x'] for e in f.spec['els'] if e['t'] == 'pt']
        self.assertEqual(xs, [0.5, 0.5])
        self.assertIn('64', f.caption)


class Grains(unittest.TestCase):
    TEXT = ('T3 Mimir 3.2.7 in arrows alone and at coarser grains: 12 components\n'
            '  grain microservices boxes 12 seams: ends-lost 10 copies-lost 1 arrow-suffices 0 one-component 10 no-seam 0\n'
            '  grain targets       boxes 9  seams: ends-lost 9 copies-lost 1 arrow-suffices 0 one-component 11 no-seam 0\n'
            '  grain read-write    boxes 3  seams: ends-lost 6 copies-lost 4 arrow-suffices 0 one-component 11 no-seam 0\n'
            '  grain monolithic    boxes 1  seams: ends-lost 0 copies-lost 0 arrow-suffices 0 one-component 21 no-seam 0\n'
            'T4 next\n')

    def test_reads_each_grain_finest_first(self):
        self.assertEqual(grains_rows(self.TEXT), [('microservices', 12, 10, 1, 10, 0), ('targets', 9, 9, 1, 11, 0),
                                                  ('read-write', 3, 6, 4, 11, 0), ('monolithic', 1, 0, 0, 21, 0)])

    def test_a_missing_section_is_an_error(self):
        with self.assertRaises(ValueError):
            grains_rows('T4 next\n')

    def test_each_bar_stacks_every_medium_once(self):
        fig = fig_grains(self.TEXT)
        rects = [e for e in fig.spec['els'] if e['t'] == 'rect']
        for k in (1, 2, 3, 4):
            bar = sorted((e for e in rects if e['x0'] < k < e['x1']), key=lambda e: e['y0'])
            self.assertEqual(bar[0]['y0'], 0)
            self.assertEqual(bar[-1]['y1'], 21)
            self.assertTrue(all(lo['y1'] == hi['y0'] for lo, hi in zip(bar, bar[1:])))

    def test_the_text_states_the_counts_and_that_none_turns_private(self):
        fig = fig_grains(self.TEXT)
        self.assertEqual(fig.spec['id'], 'chart-grains')
        for n in ('10', '21'):
            self.assertIn(n, fig.aria)
        self.assertIn('the same 21 seams', fig.aria)
        self.assertIn('No grouping puts a seam on the private point', fig.caption)
        self.assertNotRegex(fig.aria + fig.caption, '[;\u2013\u2014]')


class TickLabels(unittest.TestCase):
    def test_a_tick_label_prints_its_value_exactly(self):
        self.assertEqual([tick_label(v) for v in (0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5)],
                         ['0', '0.25', '0.5', '0.75', '1', '1.25', '1.5'])


class AriaWording(unittest.TestCase):
    T19 = ('T19 splitting frontier, exact: load 100 servers, target probability of waiting 0.2234 (square-root rule at beta 1); one cell per split simulated, 200000 arrivals, standard errors from batch means\n'
          '  spare, k = 1 to 25: exact 11.0 16.0 20.0 24.0 25.0 32.0 33.0 36.0 35.0 40.0 43.0 44.0 43.0 54.0 50.0 60.0 53.0 62.0 52.0 60.0 68.0 76.0 61.0 68.0 75.0\n'
          '  spare, k = 1 to 25: square root 10.0 14.1 17.3 20.0 22.4 24.5 26.5 28.3 30.0 31.6 33.2 34.6 36.1 37.4 38.7 40.0 41.2 42.4 43.6 44.7 45.8 46.9 48.0 49.0 50.0\n'
          '  k=1  share 100.0%: 111 servers per cell at load 100.0, spare exact 11.0, square root 10.0; Erlang C 0.1998; drawn exponential 0.2104 (0.0198) mean wait 0.024, lognormal 0.2004 (0.0183) mean wait 0.022\n'
          '  k=2  share  50.0%: 58 servers per cell at load 50.0, spare exact 16.0, square root 14.1; Erlang C 0.1944; drawn exponential 0.1882 (0.0081) mean wait 0.022, lognormal 0.1906 (0.0171) mean wait 0.035\n'
          '  k=4  share  25.0%: 31 servers per cell at load 25.0, spare exact 24.0, square root 20.0; Erlang C 0.1798; drawn exponential 0.1763 (0.0071) mean wait 0.028, lognormal 0.1985 (0.0101) mean wait 0.050\n'
          '  k=5  share  20.0%: 25 servers per cell at load 20.0, spare exact 25.0, square root 22.4; Erlang C 0.2091; drawn exponential 0.1969 (0.0082) mean wait 0.038, lognormal 0.2073 (0.0079) mean wait 0.057\n'
          '  k=10 share  10.0%: 14 servers per cell at load 10.0, spare exact 40.0, square root 31.6; Erlang C 0.1741; drawn exponential 0.1689 (0.0038) mean wait 0.041, lognormal 0.1836 (0.0056) mean wait 0.078\n'
          '  k=20 share   5.0%: 8 servers per cell at load 5.0, spare exact 60.0, square root 44.7; Erlang C 0.1673; drawn exponential 0.1661 (0.0032) mean wait 0.056, lognormal 0.1784 (0.0045) mean wait 0.107\n'
          '  k=25 share   4.0%: 7 servers per cell at load 4.0, spare exact 75.0, square root 50.0; Erlang C 0.1351; drawn exponential 0.1353 (0.0026) mean wait 0.045, lognormal 0.1466 (0.0038) mean wait 0.079\n'
          'T20 next\n')

    def test_the_census_names_what_its_release_groups_are(self):
        with open(RESULTS, encoding='utf-8') as f:
            aria = fig_census(f.read()).aria
        self.assertIn('22 release groups from 2.0.0 to 3.2.7: 2.0.0, the 20 minor releases after it and one group of '
                      'patch releases', aria)
        self.assertNotIn('a minor release over', aria)

    def test_the_frontier_counts_spare_servers_with_a_singular_for_one_cell(self):
        aria = fig_frontier(self.T19).aria
        self.assertIn('1 cell 11 spare, 2 cells 16 spare,', aria)
        self.assertNotRegex(aria, r'\b1 cells')

    def test_the_episodes_aria_places_the_kept_shares_where_the_run_puts_them(self):
        # T23 has kept shares above the closed-form curve by sampling error at large counts (0.986 against 0.979),
        # so 'on or under the curves' is false; the run shows them under the curves at few episodes and on them at many.
        aria = fig_episodes(Episodes.TEXT).aria
        self.assertNotIn('on or under', aria)
        self.assertIn('under the curves where the episodes are few and on them where they are many', aria)
        self.assertIn('cross it at 30 and 783 episodes', aria)


class Episodes(unittest.TestCase):
    TEXT = ('T23 episodes FCI needs to keep two parties of a medium joined: linear model, load share 0.3, two-sided '
            'Fisher z tests at 0.05, power 0.8; 2000 seeded samples per row\n'
            '  s=0.1: correlation given nothing 0.100, one load 0.120, both 0.143; episodes needed 783\n'
            '    n=196: closed 0.286; drawn marginal 0.293 (0.010), kept 0.204 (0.009)\n'
            '    n=783: closed 0.800; drawn marginal 0.806 (0.009), kept 0.785 (0.009)\n'
            '  s=0.5: correlation given nothing 0.500, one load 0.598, both 0.714; episodes needed 30\n'
            '    n=8: closed 0.233; drawn marginal 0.254 (0.010), kept 0.113 (0.007)\n'
            '  curve, episodes: 6 30 783\n'
            '  curve, s=0.1: 0.053 0.090 0.800\n'
            '  curve, s=0.5: 0.158 0.814 1.000\n'
            'T24 next\n')

    def test_the_shares_rows_and_curves(self):
        head, shares, curves = episodes_rows(self.TEXT)
        self.assertEqual(head, {'load': 0.3, 'alpha': 0.05, 'power': 0.8, 'runs': 2000})
        self.assertEqual(shares[0]['share'], 0.1)
        self.assertEqual(shares[0]['need'], 783)
        self.assertEqual(shares[0]['rows'][1], {'n': 783, 'closed': 0.8, 'marginal': 0.806, 'kept': 0.785})
        self.assertEqual(shares[1]['rows'], [{'n': 8, 'closed': 0.233, 'marginal': 0.254, 'kept': 0.113}])
        self.assertEqual(curves['n'], [6, 30, 783])
        self.assertEqual(curves[0.5], [0.158, 0.814, 1.0])

    def test_one_curve_and_its_kept_points_per_share(self):
        f = fig_episodes(self.TEXT)
        lines = [e for e in f.spec['els'] if e['t'] == 'line']
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]['pts'][-1], (783, 0.8))
        kept = sorted((e['x'], e['y']) for e in f.spec['els'] if e['t'] == 'pt')
        self.assertEqual(kept, [(8, 0.113), (196, 0.204), (783, 0.785)])
        self.assertTrue(f.spec['X']['log'])
        self.assertIn('783', f.caption)
        self.assertNotRegex(f.aria + f.caption, r'[;\u2014\u2013]')

    def test_missing_section_is_refused(self):
        with self.assertRaises(ValueError):
            episodes_rows('T22 other\n')

if __name__ == '__main__':
    unittest.main()
