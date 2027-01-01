"""Parts 3 and 4: the diagrams drawn for the service graph, the controls and the fixes that add a party.

The service graph's register panel draws Mimir 3.2.7's measured incidence for three components and three media; its
span panel and its eBPF panel draw what each instrument can see, as the instruments model reads them. The control
diagram draws GitHub's cluster with its writers and then with its three controls, each joined both ways (it reads the
medium and acts on it). The fix diagrams cross out the medium each fix leaves unseen, and the pooled limit's floor is
the commons run's floor over its largest number of copies.
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures'), os.path.join(HERE, '..'), os.path.join(HERE, '..', '..', 'tools')]

import model_path  # noqa: F401
from datafiles import path  # noqa: E402
from diagrams import DIAGRAMS  # noqa: E402
from incidence import instruments  # noqa: E402
from incidence.mimir import realise  # noqa: E402
from results import read  # noqa: E402

MEDIA = {'Kafka topic': 'topic:kafka/ingest', 'Blocks bucket': 'bucket:blocks-bucket',
         'Overrides file': 'overrides:/etc/mimir/overrides.yaml'}
NUMBERS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7}


def panel(name, i):
    return DIAGRAMS[name]['panels'][i]


def by_id(p):
    return {n['id']: n for n in p['nodes']}


def joined(p):
    """(component label, medium label) for every edge between a component and a medium."""
    n = by_id(p)
    out = set()
    for e in p['edges']:
        a, b = n[e['a']], n[e['b']]
        if a['k'] == 'med':
            a, b = b, a
        if a['k'] == 'comp' and b['k'] == 'med':
            out.add((a['label'], b['label']))
    return out


def first_number(text):
    return NUMBERS[re.match(r'(\w+)', text).group(1)]


class ServiceGraph(unittest.TestCase):
    def setUp(self):
        self.media = realise(path)['media']

    def test_the_span_panel_draws_the_calls_and_no_medium(self):
        p = panel('servicegraph', 0)
        n = by_id(p)
        self.assertFalse([x for x in p['nodes'] if x['k'] == 'med'])
        arrows = {(n[e['a']]['label'], n[e['b']]['label']) for e in p['edges'] if e['k'] == 'arrow'}
        self.assertIn(('Distributor', 'Ingester'), arrows)
        # in 3.2.7 the distributor never calls an ingester: the spans draw the topic as that arrow, so it says so
        labels = {(n[e['a']]['label'], n[e['b']]['label']): e.get('label', '') for e in p['edges']}
        self.assertIn('topic', labels[('Distributor', 'Ingester')])
        self.assertTrue(labels[('Querier', 'Ingester')])

    def test_the_register_panel_is_the_measured_incidence_of_its_components_and_media(self):
        p = panel('servicegraph', 1)
        comps = {n['label'] for n in p['nodes'] if n['k'] == 'comp'}
        measured = {(c, label) for label, m in MEDIA.items() for c in comps if c.lower() in self.media[m]['parties']}
        self.assertEqual(joined(p), measured)

    def test_solid_lines_are_the_media_behind_network_calls_and_dashed_ones_reach_the_file(self):
        self.assertTrue(instruments.media_server('bucket') and instruments.media_server('log-broker'))
        self.assertTrue(instruments.RUNTIME_CONFIG.startswith('/'))
        p = panel('servicegraph', 1)
        n = by_id(p)
        solid = {(n[e['a']]['label'], n[e['b']]['label']) for e in p['edges'] if e['k'] == 'line'}
        dashed = {(n[e['a']]['label'], n[e['b']]['label']) for e in p['edges'] if e['k'] == 'dash'}
        self.assertEqual({m for _, m in solid}, {'Kafka topic', 'Blocks bucket'})
        self.assertEqual({m for _, m in dashed}, {'Overrides file'})
        self.assertEqual({x['label'] for x in p['nodes'] if x.get('off')}, {'Overrides file'})
        self.assertEqual(p['result'], '%s of %s parties seen, the file by none' % (
            [k for k, v in NUMBERS.items() if v == len(solid)][0],
            [k for k, v in NUMBERS.items() if v == len(solid | dashed)][0]))


class Latent(unittest.TestCase):
    def test_the_state_drives_every_anomaly_and_no_anomaly_drives_another(self):
        p = panel('latent', 0)
        n = by_id(p)
        anomalies = {i for i, x in n.items() if x['label'].startswith('Anomaly')}
        self.assertEqual(len(anomalies), 3)
        self.assertEqual({e['b'] for e in p['edges'] if e['a'] == 'x'}, anomalies)
        self.assertFalse([e for e in p['edges'] if e['a'] in anomalies and e['b'] in anomalies])

    def test_fci_joins_every_pair_of_anomalies_both_ways_and_lacks_the_state(self):
        p = panel('latent', 1)
        n = by_id(p)
        anomalies = sorted(i for i, x in n.items() if x['label'].startswith('Anomaly'))
        both = {frozenset((e['a'], e['b'])) for e in p['edges'] if e['k'] == 'both'}
        self.assertEqual(both, {frozenset((a, b)) for k, a in enumerate(anomalies) for b in anomalies[k + 1:]})
        self.assertTrue(n['x'].get('off'))
        self.assertFalse([e for e in p['edges'] if 'x' in (e['a'], e['b'])])


class Loops(unittest.TestCase):
    def test_two_loops_close_through_the_one_stock(self):
        (p,) = DIAGRAMS['loops']['panels']
        stock = [x['id'] for x in p['nodes'] if x['k'] == 'med']
        self.assertEqual(len(stock), 1)
        nxt = {}
        for e in p['edges']:
            nxt.setdefault(e['a'], []).append(e['b'])
        loops = []

        def walk(at, seen):
            for b in nxt.get(at, []):
                if b == stock[0]:
                    loops.append(seen)
                elif b not in seen:
                    walk(b, seen + [b])
        walk(stock[0], [])
        self.assertEqual(len(loops), 2)


class Fixes3(unittest.TestCase):
    def test_one_panel_every_component_reached_and_the_medium_by_dashed_lines_only(self):
        (p,) = DIAGRAMS['fixes3']['panels']
        n = by_id(p)
        meds = [x for x in p['nodes'] if x['k'] == 'med']
        self.assertEqual(len(meds), 1)
        self.assertTrue(meds[0].get('off'))
        comps = {x['id'] for x in p['nodes'] if x['k'] == 'comp'}
        to_medium = [e for e in p['edges'] if meds[0]['id'] in (e['a'], e['b'])]
        self.assertTrue(all(e['k'] == 'dash' for e in to_medium))
        self.assertEqual({e['a'] for e in to_medium}, comps)
        self.assertTrue([e for e in p['edges'] if e['k'] == 'arrow' and n[e['a']]['k'] == n[e['b']]['k'] == 'comp'])


class Gauge(unittest.TestCase):
    def test_one_panel_with_the_gauge_on_the_file_and_health_on_the_components(self):
        (p,) = DIAGRAMS['gauge']['panels']
        n = by_id(p)
        self.assertEqual([(e['a'], e['k']) for e in p['edges'] if 'o' in (e['a'], e['b'])], [('f', 'dash')])
        self.assertTrue(all('health' in n[i]['l2'] for i in ('ch', 'job')))


class ControlParty(unittest.TestCase):
    def test_one_panel_with_three_controls_each_joined_both_ways(self):
        (p,) = DIAGRAMS['controlparty']['panels']
        both = [e['a'] for e in p['edges'] if e['k'] == 'both']
        self.assertEqual(len(both), 3)
        self.assertEqual({e['a'] for e in p['edges'] if e['k'] == 'arrow'}, {'g', 'a', 'w', 'x'})
        self.assertTrue(all(e['b'] == 'm' for e in p['edges']))

    def test_the_writers_are_services_the_account_names_and_the_medium_says_it_is_a_database(self):
        # GitHub's March 2022 account: "All write operations were unable to function during this outage, including git
        # operations, webhooks, pull requests, API requests, issues, GitHub Packages, GitHub Codespaces, GitHub
        # Actions, and GitHub Pages services." A bare "Git" box would read as the version-control tool.
        named = {'Git operations', 'Webhooks', 'Pull requests', 'API requests', 'Issues', 'Packages', 'Codespaces',
                 'Actions', 'Pages'}
        (p,) = DIAGRAMS['controlparty']['panels']
        nodes = {x['id']: x for x in p['nodes']}
        writers = {nodes[e['a']]['label'] for e in p['edges'] if e['k'] == 'arrow'}
        self.assertLessEqual(writers, named)
        self.assertIn('Git operations', writers)
        self.assertIn('Webhooks', writers)  # the throttle holds back webhook traffic, so its writer is drawn
        self.assertEqual(nodes['m']['l2'], 'MySQL cluster')
        self.assertIn('main MySQL cluster of GitHub.com', DIAGRAMS['controlparty']['caption'])

    def test_the_result_counts_the_parties_drawn(self):
        (p,) = DIAGRAMS['controlparty']['panels']
        parties = sum(1 for x in p['nodes'] if x['k'] == 'comp')
        self.assertEqual(first_number(p['result']), parties)
        self.assertIn('three of them controls', p['result'])


class Fixes4(unittest.TestCase):
    def test_the_pooled_copies_count_a_new_medium_and_still_enqueue(self):
        p = panel('fixes4', 0)
        e = {(x['a'], x['b']): x['k'] for x in p['edges']}
        self.assertEqual(e[('c', 'p')], 'both')
        self.assertEqual(e[('c', 'q')], 'arrow')
        self.assertIn('floor', by_id(p)['q']['l2'])

    def test_controls_read_and_act_and_parties_only_write(self):
        for i in (1, 2):
            p = panel('fixes4', i)
            n = by_id(p)
            for e in p['edges']:
                if e['k'] == 'dash':
                    continue
                want = 'arrow' if n[e['a']]['label'] == 'Parties' else 'both'
                self.assertEqual(e['k'], want, n[e['a']]['label'])

    def test_no_panel_names_the_specimen(self):
        for p in DIAGRAMS['fixes4']['panels']:
            self.assertFalse([x for x in p['nodes'] if x['label'] in ('mysql1', 'Query queue', 'Frontend copies')])


class OverflowArbiterAssertionWeakpoint(unittest.TestCase):
    def test_overflow_draws_one_stock_with_its_action_at_the_bound(self):
        (p,) = DIAGRAMS['overflow']['panels']
        meds = [x for x in p['nodes'] if x['k'] == 'med']
        self.assertEqual(len(meds), 1)
        self.assertTrue([e for e in p['edges'] if e['a'] == meds[0]['id'] and e['k'] == 'dash'])

    def test_arbiter_is_one_panel_with_one_decider_on_the_signal_and_the_copies_only_enqueue(self):
        (p,) = DIAGRAMS['arbiter']['panels']
        n = by_id(p)
        signal = [x['id'] for x in p['nodes'] if x['k'] == 'med']
        self.assertEqual(len(signal), 1)
        deciders = [e['a'] for e in p['edges'] if e['b'] == signal[0] and e['k'] == 'both']
        self.assertEqual(len(deciders), 1)
        copies = [i for i, x in n.items() if x['label'].startswith('Copy')]
        self.assertEqual(len(copies), 3)
        # the copies still run and send, so they are drawn solid: only their local limit is gone
        self.assertFalse([x for x in p['nodes'] if x.get('off')])
        self.assertTrue(all(e['k'] == 'arrow' for e in p['edges'] if e['a'] in copies))
        self.assertIn('no local cap', ' '.join(e.get('label', '') for e in p['edges'] if e['a'] in copies))

    def test_ledger_copies_send_retries_to_the_backend_and_draw_on_one_pooled_budget(self):
        # the budget is a count the copies draw on, not a hop the retries pass through
        (p,) = DIAGRAMS['ledger']['panels']
        n = by_id(p)
        copies = sorted(i for i, x in n.items() if x['label'].startswith('Copy'))
        (budget,) = [i for i, x in n.items() if x['label'] == 'Retry budget']
        (backend,) = [i for i, x in n.items() if x['label'] == 'Shared backend']
        self.assertEqual(sorted(e['a'] for e in p['edges'] if e['b'] == backend and e['k'] == 'arrow'), copies)
        self.assertEqual(sorted(e['a'] for e in p['edges'] if e['b'] == budget), copies)
        self.assertFalse([e for e in p['edges'] if budget in (e['a'], e['b']) and backend in (e['a'], e['b'])])
        self.assertIn('pooled', n[budget]['l2'])

    def test_assertion_is_one_panel_with_a_declared_condition_on_the_cut_off_copy(self):
        (p,) = DIAGRAMS['assertion']['panels']
        n = by_id(p)
        cut = [e for e in p['edges'] if e['k'] == 'dash']
        self.assertEqual(len(cut), 1)
        checks = [e for e in p['edges'] if e['k'] == 'arrow']
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]['b'], cut[0]['a'])
        self.assertIn('condition', n[checks[0]['a']]['label'])

    def test_weakpoint_chooses_the_place_with_a_throttle_in_front_of_one_party(self):
        (p,) = DIAGRAMS['weakpoint']['panels']
        n = by_id(p)
        limit = [x['id'] for x in p['nodes'] if x['k'] == 'med'][0]
        parties = [i for i, x in n.items() if x['label'].startswith('Party')]
        direct = {e['a'] for e in p['edges'] if e['b'] == limit and e['a'] in parties}
        (held,) = set(parties) - direct
        self.assertFalse(n[held].get('off'))  # throttled, still writing: not removed
        (throttle,) = [e['b'] for e in p['edges'] if e['a'] == held]
        self.assertEqual([e['b'] for e in p['edges'] if e['a'] == throttle], [limit])
        self.assertFalse([i for i in direct if n[i].get('off')])


class DiagramNumbers(unittest.TestCase):
    """Every decimal a diagram's labels carry is printed by the frozen section its pattern rests on."""

    SOURCES = {'overflow': 'T15', 'arbiter': 'T15', 'assertion': 'T16'}

    def test_each_decimal_in_a_label_is_a_frozen_result(self):
        blocks = read(os.path.join(HERE, '..', 'expected', 'results.txt'))
        for name, section in self.SOURCES.items():
            printed = blocks[section]
            labels = [str(v) for v in _strings(DIAGRAMS[name])]
            decimals = sorted({d for label in labels for d in re.findall(r'(?<![\d.])\d+\.\d+(?![\d.])', label)})
            self.assertTrue(decimals, name)
            for d in decimals:
                with self.subTest(diagram=name, value=d):
                    self.assertRegex(printed, r'(?<![\d.])%s(?![\d])' % re.escape(d))


class NoTemplateLeft(unittest.TestCase):
    """No text a diagram draws or describes keeps a format placeholder: a label left as 'Copy %s' draws those
    characters on the canvas."""

    def test_no_string_in_any_diagram_carries_a_format_placeholder(self):
        for name, spec in DIAGRAMS.items():
            for text in _strings(spec):
                with self.subTest(diagram=name, text=text):
                    self.assertNotRegex(text, r'%[sdfr]|\{\}')


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


if __name__ == '__main__':
    unittest.main()
