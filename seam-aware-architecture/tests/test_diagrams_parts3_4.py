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

import model_path  # noqa: E402,F401
from datafiles import path  # noqa: E402
from diagrams import DIAGRAMS  # noqa: E402
from incidence import commons, instruments  # noqa: E402
from incidence.mimir import realise  # noqa: E402
from reproduce import T15_COPIES  # noqa: E402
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

    def test_the_register_panel_is_the_measured_incidence_of_its_components_and_media(self):
        p = panel('servicegraph', 0)
        comps = {n['label'] for n in p['nodes'] if n['k'] == 'comp'}
        measured = {(c, label) for label, m in MEDIA.items() for c in comps if c.lower() in self.media[m]['parties']}
        self.assertEqual(joined(p), measured)
        self.assertEqual(len(measured), first_number(p['result']))

    def test_the_span_panel_draws_no_medium_and_the_topic_as_a_call_from_producer_to_consumer(self):
        p = panel('servicegraph', 1)
        n = by_id(p)
        self.assertEqual(joined(p), set())
        self.assertTrue(all(x.get('off') for x in p['nodes'] if x['k'] == 'med'))
        arrows = {(n[e['a']]['label'], n[e['b']]['label']) for e in p['edges'] if e['k'] == 'arrow'}
        self.assertIn(('Distributor', 'Ingester'), arrows)

    def test_the_ebpf_panel_joins_the_media_behind_network_calls_and_leaves_the_file(self):
        self.assertTrue(instruments._server('bucket') and instruments._server('log-broker'))
        self.assertTrue(instruments.RUNTIME_CONFIG.startswith('/'))
        register, ebpf = joined(panel('servicegraph', 0)), joined(panel('servicegraph', 2))
        self.assertEqual(ebpf, {(c, m) for c, m in register if m != 'Overrides file'})
        off = {x['label'] for x in panel('servicegraph', 2)['nodes'] if x.get('off')}
        self.assertEqual(off, {'Overrides file'})
        self.assertEqual(panel('servicegraph', 2)['result'], '%s of %s parties joined' % (
            [k for k, v in NUMBERS.items() if v == len(ebpf)][0], [k for k, v in NUMBERS.items() if v == len(register)][0]))


class Fixes3(unittest.TestCase):
    def test_each_fix_leaves_one_medium_crossed_out_and_reaches_it_only_by_dashed_lines(self):
        for i in range(3):
            p = panel('fixes3', i)
            n = by_id(p)
            meds = [x for x in p['nodes'] if x['k'] == 'med']
            self.assertEqual(len(meds), 1)
            self.assertTrue(meds[0].get('off'))
            to_medium = [e for e in p['edges'] if meds[0]['id'] in (e['a'], e['b'])]
            self.assertTrue(to_medium)
            self.assertTrue(all(e['k'] == 'dash' for e in to_medium))
            self.assertTrue(all(n[e['a']]['k'] == 'comp' or n[e['b']]['k'] == 'comp' for e in to_medium))

    def test_the_cache_panels_join_every_component_to_the_cache(self):
        for i in (1, 2):
            p = panel('fixes3', i)
            comps = {x['id'] for x in p['nodes'] if x['k'] == 'comp'}
            self.assertEqual({e['a'] for e in p['edges'] if e['b'] == 'm'}, comps)


class ControlParty(unittest.TestCase):
    def test_the_second_panel_adds_three_controls_each_joined_both_ways(self):
        writers, controls = panel('controlparty', 0), panel('controlparty', 1)
        w = by_id(writers)
        c = by_id(controls)
        added = set(c) - set(w)
        self.assertEqual(len(added), 3)
        self.assertTrue(all(c[i]['k'] == 'comp' for i in added))
        for i in added:
            self.assertEqual([e['k'] for e in controls['edges'] if i in (e['a'], e['b'])], ['both'])

    def test_writers_only_write_in_both_panels(self):
        for i in (0, 1):
            p = panel('controlparty', i)
            writers = {'g', 'a', 'w', 'x'}
            self.assertEqual({e['a'] for e in p['edges'] if e['k'] == 'arrow'}, writers)
            self.assertTrue(all(e['b'] == 'm' for e in p['edges']))

    def test_the_results_count_the_parties_drawn(self):
        for i in (0, 1):
            p = panel('controlparty', i)
            parties = sum(1 for x in p['nodes'] if x['k'] == 'comp')
            self.assertEqual(first_number(p['result']), parties)
        controls = sum(1 for e in panel('controlparty', 1)['edges'] if e['k'] == 'both')
        self.assertIn('%s of them controls' % [k for k, v in NUMBERS.items() if v == controls][0],
                      panel('controlparty', 1)['result'])


class Fixes4(unittest.TestCase):
    def test_the_pooled_copies_hold_their_floors_in_the_queue(self):
        p = by_id(panel('fixes4', 0))
        k = max(T15_COPIES)
        self.assertEqual(p['c']['l2'], '%s, floor %d each' % ({8: 'eight'}[k], commons.FLOOR))
        self.assertEqual(p['q']['l2'], 'holds %d at least' % (k * commons.FLOOR))
        self.assertGreater(k * commons.FLOOR, commons.WORKERS)

    def test_controls_read_and_act_and_products_only_write(self):
        for i in (1, 2):
            p = panel('fixes4', i)
            n = by_id(p)
            for e in p['edges']:
                a = n[e['a']]
                want = 'arrow' if a['label'] == 'Products' else 'both'
                self.assertEqual(e['k'], want, a['label'])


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
