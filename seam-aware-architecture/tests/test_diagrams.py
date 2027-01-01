"""Part 1's three diagrams: each draws a structure the model has, and the Mimir one draws the measured incidence.

The triangle draws Proposition 1's second item: two incidences, one projection. The record draws the copies and the
inside an arrow cannot carry. The bucket draws one register entry of Mimir 3.2.7 beside the parties a request-flow
view needs. Each block is a canvas, its script and its caption, with no blank line inside the script (Zola would
wrap one in a paragraph).
"""
import itertools
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures')]

import model_path  # noqa: F401
from datafiles import path  # noqa: E402
from diagrams import DIAGRAMS, ENGINE, block  # noqa: E402
from incidence.mimir import realise  # noqa: E402
from incidence.zoom import coarsen, levels, projection  # noqa: E402


def panel(name, i):
    return DIAGRAMS[name]['panels'][i]


def as_media(p):
    """A panel's media as by_medium-shaped dicts: each medium node with the component nodes joined to it."""
    kinds = {n['id']: n['k'] for n in p['nodes']}
    names = {n['id']: n['label'] for n in p['nodes']}
    out = {}
    for e in p['edges']:
        a, b = e['a'], e['b']
        if kinds[a] == 'med':
            a, b = b, a
        if kinds[b] == 'med':
            out.setdefault(b, {'parties': {}})['parties'][names[a]] = {}
    return out


def drawn_pairs(p):
    names = {n['id']: n['label'] for n in p['nodes']}
    return {frozenset((names[e['a']], names[e['b']])) for e in p['edges']}



BRITISH = re.compile(r'\b(behaviour|labell|modell|centre|recognis|synchronis|visualis|neighbour|licence|grey\b|favour|defence|colour|organis|optimis)', re.I)


class Spelling(unittest.TestCase):
    def test_diagram_text_uses_american_spelling(self):
        for name, d in DIAGRAMS.items():
            self.assertFalse(BRITISH.findall(json.dumps(d)), name)

class Triangle(unittest.TestCase):
    def test_the_services_sit_in_the_same_place_in_every_panel(self):
        places = [{n['label']: (n['x'], n['y']) for n in p['nodes'] if n['k'] == 'comp'}
                  for p in DIAGRAMS['triangle']['panels']]
        self.assertEqual(len(places), 3)
        self.assertEqual(places[0], places[1])
        self.assertEqual(places[1], places[2])

    def test_three_pairwise_queues_and_one_shared_queue(self):
        pairs, shared = as_media(panel('triangle', 0)), as_media(panel('triangle', 1))
        self.assertEqual(sorted(len(m['parties']) for m in pairs.values()), [2, 2, 2])
        self.assertEqual([len(m['parties']) for m in shared.values()], [3])

    def test_the_arrows_panel_is_the_projection_of_both(self):
        arrows = drawn_pairs(panel('triangle', 2))
        self.assertEqual(projection(as_media(panel('triangle', 0))), arrows)
        self.assertEqual(projection(as_media(panel('triangle', 1))), arrows)
        self.assertFalse([n for n in panel('triangle', 2)['nodes'] if n['k'] == 'med'])


class Record(unittest.TestCase):
    def test_the_usual_drawing_has_three_boxes_and_two_calls(self):
        p = panel('record', 0)
        self.assertEqual([n['label'] for n in p['nodes']], ['DNS Planner', 'DNS Enactor', 'Route53'])
        self.assertEqual(len(p['edges']), 2)

    def test_three_copies_check_then_write_one_record(self):
        p = panel('record', 1)
        meds = [n['id'] for n in p['nodes'] if n['k'] == 'med']
        self.assertEqual(len(meds), 1)
        writes = [e for e in p['edges'] if e['b'] == meds[0]]
        self.assertEqual(len(writes), 3)
        self.assertEqual({e['label'] for e in writes}, {'check, then write'})

    def test_route53_reads_the_record_so_it_has_two_components(self):
        p = panel('record', 1)
        names = {n['id']: n['label'] for n in p['nodes']}
        med = [n['id'] for n in p['nodes'] if n['k'] == 'med'][0]
        readers = [names[e['b']] for e in p['edges'] if e['a'] == med]
        self.assertEqual(readers, ['Route53'])
        writers = {names[e['a']].split()[0] for e in p['edges'] if e['b'] == med}
        self.assertEqual(writers | set(readers), {'Enactor', 'Route53'})


class Bucket(unittest.TestCase):
    def setUp(self):
        r = realise(path)
        self.bucket = r['media']['bucket:blocks-bucket']
        self.copies = {c: v['replicas'] for c, v in r['components'].items()}
        self.entry = panel('bucket', 1)

    def test_the_register_panel_has_every_party_with_its_copies(self):
        parties = {n['party']: n for n in self.entry['nodes'] if n['k'] == 'comp'}
        self.assertEqual(set(parties), set(self.bucket['parties']))
        for c, n in parties.items():
            want = self.copies[c]
            self.assertEqual(n['l2'], '%d cop%s' % (want, 'y' if want == 1 else 'ies'), c)

    def test_the_register_panel_states_the_arities(self):
        med = [n for n in self.entry['nodes'] if n['k'] == 'med'][0]
        self.assertEqual(med['l2'], '%d components, %d processes' % (self.bucket['logical'], self.bucket['instance']))

    def test_each_role_on_an_edge_is_a_measured_role(self):
        roles = {c: set(r) for c, r in self.bucket['parties'].items()}
        party = {n['id']: n.get('party') for n in self.entry['nodes']}
        for e in self.entry['edges']:
            c = party[e['a']] or party[e['b']]
            for role in e['roles']:
                self.assertIn(role, roles[c], (c, e['label']))

    def test_the_request_flow_panel_draws_the_three_parties_the_official_view_draws(self):
        flow = panel('bucket', 0)
        self.assertEqual(sorted(n['party'] for n in flow['nodes'] if n['k'] == 'comp'),
                         ['compactor', 'ingester', 'store-gateway'])


def _mimir():
    return realise(path)


def _cairn_v4_parties():
    """medium -> parties of Cairn v4, read from the frozen results (T2)."""
    with open(os.path.join(HERE, '..', 'expected', 'results.txt'), encoding='utf-8') as fh:
        lines = fh.read().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith('  v4 seed'))
    out, cur = {}, None
    for line in lines[start + 1:]:
        if not line.startswith('    '):
            break
        if line.startswith('        parties'):
            out[cur] = {tok.split(':')[0] for tok in line.split()[1:]}
        elif not line.startswith('        '):
            cur = line.split()[0]
    return out


def edges_of(p, node_id):
    return [e for e in p['edges'] if node_id in (e['a'], e['b'])]


class Masking(unittest.TestCase):
    def test_the_incidence_with_or_without_the_bucket_projects_to_the_drawing_of_arrows(self):
        media, arrows = as_media(panel('masking', 0)), drawn_pairs(panel('masking', 1))
        self.assertEqual(len(media), 2)
        self.assertEqual(len(arrows), 6)
        self.assertEqual(projection(media), arrows)
        self.assertEqual(projection({m: v for m, v in media.items() if m != 'bk'}), arrows)

    def test_the_bucket_parties_are_all_parties_of_the_overrides_and_the_bucket_says_it_is_masked(self):
        media = as_media(panel('masking', 0))
        self.assertLess(set(media['bk']['parties']), set(media['ov']['parties']))
        bucket = next(n for n in panel('masking', 0)['nodes'] if n['id'] == 'bk')
        self.assertIn('masked', bucket['l2'])

    def test_every_drawn_party_is_a_measured_party_of_its_medium(self):
        media = _mimir()['media']
        p = panel('masking', 0)
        party = {n['id']: n.get('party') for n in p['nodes']}
        med = {n['id']: n.get('medium') for n in p['nodes'] if n['k'] == 'med'}
        for e in p['edges']:
            m = med.get(e['b']) or med.get(e['a'])
            c = party[e['a']] or party[e['b']]
            self.assertIn(c, media[m]['parties'], (m, c))


class Copies(unittest.TestCase):
    def test_one_more_querier_adds_one_process_to_each_of_its_media(self):
        r = _mimir()
        mine = {m: v for m, v in r['media'].items() if 'querier' in v['parties']}
        p = panel('copies', 0)
        meds = {n['medium']: n for n in p['nodes'] if n['k'] == 'med'}
        self.assertEqual(set(meds), set(mine))
        # the subtitle says the numbers are processes, so each medium's second line fits a phone's width
        self.assertIn('processes', p['sub'])
        for m, n in meds.items():
            self.assertEqual(n['l2'], '%d to %d' % (mine[m]['instance'], mine[m]['instance'] + 1), m)
        q = [n for n in p['nodes'] if n['k'] == 'comp'][0]
        want = r['components']['querier']['replicas']
        self.assertEqual(q['l2'], '%d to %d copies' % (want, want + 1))
        self.assertEqual(len(edges_of(p, q['id'])), len(mine))


class Grain(unittest.TestCase):
    def test_the_four_copies_only_media_join_read_and_backend(self):
        r = _mimir()
        with open(path('mimir_readwrite.json'), encoding='utf-8') as f:
            groups = json.load(f)['groups']
        group = levels(r['components'], groups)['read-write']
        seams = {m: v for m, v in r['media'].items() if v['instance'] >= 2}
        two = {m: v for m, v in coarsen(seams, group).items() if v['logical'] == 2}
        p = panel('grain', 0)
        meds = {n['medium']: n for n in p['nodes'] if n['k'] == 'med'}
        self.assertEqual(set(meds), set(two))
        names = {n['id']: n['label'] for n in p['nodes']}
        for m, n in meds.items():
            self.assertEqual({names[e['a']] if e['b'] == n['id'] else names[e['b']] for e in edges_of(p, n['id'])},
                             {'Read', 'Backend'})
            self.assertTrue(all(x.get('l2') == 'group' for x in p['nodes'] if x['k'] == 'comp'))  # a group, not a verb
            self.assertEqual(n['l2'], '%d processes' % two[m]['instance'])
        arrow = panel('grain', 1)['edges']
        self.assertEqual(len(arrow), 1)
        # the one line also carries every seam that joins all three boxes, so it stands for each seam with
        # parties in both read and backend, and for the distinct processes of their components
        line = [m for m, v in coarsen(seams, group).items() if {'read', 'backend'} <= set(v['parties'])]
        procs = sum(r['components'][c]['replicas'] for c in set().union(*(set(seams[m]['parties']) for m in line)))
        self.assertEqual(arrow[0]['label'].replace('|', ' '), '%d media, %d processes' % (len(line), procs))  # | breaks the line


class Wired(unittest.TestCase):
    def test_solid_edges_are_the_rulers_measured_media_and_the_dashed_one_is_the_unread_bucket(self):
        v4 = _cairn_v4_parties()
        used = {m for m, ps in v4.items() if 'ruler' in ps}
        p = panel('wired', 0)
        med = {n['id']: n['medium'] for n in p['nodes'] if n['k'] == 'med'}
        solid = {med[e['b']] if e['b'] in med else med[e['a']] for e in p['edges'] if e['k'] != 'dash'}
        dashed = {med[e['b']] if e['b'] in med else med[e['a']] for e in p['edges'] if e['k'] == 'dash'}
        self.assertEqual(solid, used)
        self.assertEqual(dashed, {'bucket:s3'})
        self.assertNotIn('ruler', v4['bucket:s3'])

    def test_each_solid_medium_states_the_rulers_measured_roles(self):
        with open(os.path.join(HERE, '..', 'expected', 'results.txt'), encoding='utf-8') as fh:
            lines = fh.read().splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith('  v4 seed'))
        roles, cur = {}, None
        for line in lines[start + 1:]:
            if not line.startswith('    '):
                break
            if line.startswith('        parties'):
                for tok in line.split()[1:]:
                    if tok.startswith('ruler:'):
                        r = tok.split(':')[1].split('[')[0]
                        kinds = {part[0] for part in r.split('+')}  # 'r+w(add,set)' -> {'r', 'w'}
                        roles[cur] = ', '.join(word for k, word in (('r', 'read'), ('w', 'write')) if k in kinds)
            elif not line.startswith('        '):
                cur = line.split()[0]
        p = panel('wired', 0)
        for n in p['nodes']:
            if n['k'] == 'med' and n['medium'] in roles:
                self.assertEqual(n['l2'], roles[n['medium']], n['medium'])


class Medium(unittest.TestCase):
    def test_each_copy_sees_and_writes_the_one_stock(self):
        p = panel('medium', 0)
        stock = [n['id'] for n in p['nodes'] if n['k'] == 'med' and n['id'] == 'x'][0]
        copies = [n['id'] for n in p['nodes'] if n['label'].startswith('Copy')]
        self.assertEqual(len(copies), 3)
        for c in copies:
            self.assertEqual([e['k'] for e in edges_of(p, c)], ['both'])
        self.assertTrue([e for e in p['edges'] if e['a'] == stock and e['b'] == 'o'])
        self.assertTrue([e for e in p['edges'] if e['a'] == stock and e['b'] == 'mu'])


class Order(unittest.TestCase):
    def test_three_designs_with_the_copies_in_the_same_place(self):
        ps = DIAGRAMS['order']['panels']
        self.assertEqual(len(ps), 3)
        places = [{n['label'] + n.get('l2', ''): (n['x'], n['y']) for n in p['nodes'] if n['label'] == 'Copy'}
                  for p in ps]
        self.assertTrue(all(pl == places[0] for pl in places))

    def test_only_the_first_design_has_a_delayed_view_between_check_and_write(self):
        ps = DIAGRAMS['order']['panels']
        self.assertTrue([e for e in ps[0]['edges'] if e['k'] == 'dash'])
        for p in ps[1:]:
            self.assertFalse([e for e in p['edges'] if e['k'] == 'dash'])

    def test_the_sequencer_carries_every_write(self):
        p = DIAGRAMS['order']['panels'][1]
        rec = [n['id'] for n in p['nodes'] if n['k'] == 'med'][0]
        into = [e['a'] for e in p['edges'] if e['b'] == rec]
        self.assertEqual(into, ['s'])

    def test_in_the_third_design_both_copies_write_and_the_record_holds_the_rule(self):
        p = DIAGRAMS['order']['panels'][2]
        rec = [n for n in p['nodes'] if n['k'] == 'med'][0]
        # each write is tested by the record and its outcome returns, so the edge has two heads
        self.assertEqual(sorted(e['a'] for e in p['edges'] if e['b'] == rec['id'] and e['k'] == 'both'), ['c1', 'c2'])
        # the rule is inside the record, so no third box stands between the copies and the record
        self.assertEqual(sorted(n['id'] for n in p['nodes']), sorted(['c1', 'c2', rec['id']]))
        self.assertIn('merge', rec['l2'])
        self.assertIn('compare-and-swap', rec['l2'])

    def test_the_record_keeps_one_place_in_every_design(self):
        places = {(n['x'], n['y']) for p in DIAGRAMS['order']['panels'] for n in p['nodes'] if n['k'] == 'med'}
        self.assertEqual(len(places), 1)

class Bulkhead(unittest.TestCase):
    def test_one_stock_then_one_share_per_tenant(self):
        shared, split, _ = DIAGRAMS['bulkhead']['panels']
        self.assertEqual(len([n for n in shared['nodes'] if n['k'] == 'med']), 1)
        shares = [n['id'] for n in split['nodes'] if n['k'] == 'med']
        self.assertEqual(len(shares), 3)
        for sh in shares:
            self.assertEqual(len([e for e in split['edges'] if e['b'] == sh]), 1)

    def test_shuffle_shards_give_each_pair_of_tenants_at_most_one_querier_in_common(self):
        p = DIAGRAMS['bulkhead']['panels'][2]
        tenants = [n['id'] for n in p['nodes'] if n['label'].startswith('Tenant')]
        shard = {t: {e['b'] for e in p['edges'] if e['a'] == t} for t in tenants}
        self.assertEqual(len(tenants), 3)
        self.assertTrue(all(len(v) == 2 for v in shard.values()))
        for i, a in enumerate(tenants):
            for b in tenants[i + 1:]:
                self.assertLessEqual(len(shard[a] & shard[b]), 1)
        self.assertEqual(len(set().union(*shard.values())), 4)


class Blocks(unittest.TestCase):
    def test_each_block_is_a_canvas_a_script_and_a_caption_with_no_blank_line_in_the_script(self):
        for name in DIAGRAMS:
            html = block(name)
            self.assertIn('<canvas id="diagram-%s"' % name, html)
            self.assertIn('<figcaption>', html)
            script = html.split('<script>')[1].split('</script>')[0]
            self.assertNotIn('\n\n', script)
            self.assertNotIn('<p>', script)




def _elements(p):
    """A panel's structure: its nodes by id and kind, and its edges by the unordered pair and kind. Labels, second
    lines and crossings are left out, since a panel that differs only in them draws the same structure."""
    nodes = {('node', n['id'], n['k']) for n in p['nodes']}
    edges = {('edge', frozenset((e['a'], e['b'])), e['k']) for e in p['edges']}
    return nodes | edges


def _isomorphic(a, b):
    """True when some renaming of a's nodes onto b's keeps every node's kind and every edge with its kind."""
    if sorted(n['k'] for n in a['nodes']) != sorted(n['k'] for n in b['nodes']) or len(a['edges']) != len(b['edges']):
        return False
    ka, kb = {n['id']: n['k'] for n in a['nodes']}, {n['id']: n['k'] for n in b['nodes']}
    target = {(frozenset((e['a'], e['b'])), e['k'], e['k'] in ('arrow',) and e['b']) for e in b['edges']}
    for perm in itertools.permutations(kb):
        m = dict(zip(ka, perm))
        if any(ka[x] != kb[m[x]] for x in ka):
            continue
        mapped = {(frozenset((m[e['a']], m[e['b']])), e['k'], e['k'] in ('arrow',) and m[e['b']]) for e in a['edges']}
        if mapped == target:
            return True
    return False


class DistinctPanels(unittest.TestCase):
    """No diagram shows the same drawing twice: two panels that draw the same nodes joined by the same pairs, or
    that share most of their structure, say one thing with different numbers and belong in one panel or in text."""

    def test_no_two_panels_draw_the_same_nodes_joined_by_the_same_pairs(self):
        for name, d in DIAGRAMS.items():
            ps = d['panels']
            for i in range(len(ps)):
                for j in range(i + 1, len(ps)):
                    a, b = ps[i], ps[j]
                    same_nodes = {n['id'] for n in a['nodes']} == {n['id'] for n in b['nodes']}
                    same_pairs = ({frozenset((e['a'], e['b'])) for e in a['edges']}
                                  == {frozenset((e['a'], e['b'])) for e in b['edges']})
                    with self.subTest(diagram=name, panels=(i, j)):
                        self.assertFalse(same_nodes and same_pairs)

    def test_no_two_panels_are_one_drawing_relabeled(self):
        for name, d in DIAGRAMS.items():
            ps = d['panels']
            for i in range(len(ps)):
                for j in range(i + 1, len(ps)):
                    with self.subTest(diagram=name, panels=(i, j)):
                        self.assertFalse(_isomorphic(ps[i], ps[j]))

    def test_no_two_panels_share_most_of_their_structure(self):
        for name, d in DIAGRAMS.items():
            ps = d['panels']
            for i in range(len(ps)):
                for j in range(i + 1, len(ps)):
                    a, b = _elements(ps[i]), _elements(ps[j])
                    with self.subTest(diagram=name, panels=(i, j)):
                        self.assertLess(len(a & b) / len(a | b), 0.6)


class Engine(unittest.TestCase):
    def test_a_column_divider_starts_at_the_top_of_its_own_row(self):
        self.assertIn('ctx.fillRect(Math.round(px-gap/2),py+8,1,ph-8)', ENGINE)
        self.assertNotIn('ctx.fillRect(Math.round(px-gap/2),8,1,ph-8)', ENGINE)


class CrossedOut(unittest.TestCase):
    """A crossed-out node is removed or absent. Something that still writes, reads or acts is drawn solid."""

    def test_no_crossed_out_node_carries_a_solid_edge(self):
        acting = []
        for name, d in DIAGRAMS.items():
            for i, p in enumerate(d['panels']):
                off = {x['id'] for x in p['nodes'] if x.get('off')}
                acting += ['%s P%d %s-%s' % (name, i, e['a'], e['b']) for e in p['edges']
                           if e['k'] != 'dash' and off & {e['a'], e['b']}]
        self.assertEqual(acting, [])

    def test_settings_left_unchanged_are_not_crossed_out(self):
        p = DIAGRAMS['lookback_places']['panels'][1]
        self.assertFalse([x for x in p['nodes'] if x.get('off')])


class EdgeLegend(unittest.TestCase):
    """A dashed or two-headed edge means something different in each diagram, so each diagram says what in its legend."""

    def test_the_legend_draws_an_edge_kind_as_a_line_sample(self):
        self.assertIn("var ek={line:1,dash:1,arrow:1,both:1}[it[0]]?it[0]:null;", ENGINE)
        self.assertIn("ctx.setLineDash(ek==='dash'?[5,4]:[]);ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+22,y);", ENGINE)

    def test_every_dashed_or_two_headed_edge_kind_a_diagram_draws_is_in_its_legend(self):
        missing = []
        for name, d in DIAGRAMS.items():
            used = {e['k'] for p in d['panels'] for e in p['edges']} & {'dash', 'both'}
            missing += ['%s: %s' % (name, k) for k in sorted(used - {it[0] for it in d['legend']})]
        self.assertEqual(missing, [])


class Descriptions(unittest.TestCase):
    def test_every_description_names_the_number_of_panels_it_describes(self):
        words = {1: 'One panel', 2: 'Two panels', 3: 'Three panels', 4: 'Four panels', 5: 'Five panels',
                 6: 'Six panels', 7: 'Seven panels', 8: 'Eight panels'}
        for name, d in DIAGRAMS.items():
            self.assertTrue(d['aria'].startswith(words[len(d['panels'])]), name)


if __name__ == '__main__':
    unittest.main()
