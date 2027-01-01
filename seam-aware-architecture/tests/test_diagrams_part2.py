"""Part 2's diagram: Mimir's three documented migrations drawn as one shape (Proposition 3).

Each panel is a change of two parties from (old, old) to (new, new): the four configurations of old and new values
sit in the same places in every panel, a mixed configuration is crossed out exactly where the post's reading of the
procedure says it breaks the medium's condition, and the schedule the procedure takes is the path of arrows. Part 1's
blocks keep their engine byte for byte.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures')]

from diagrams import CROSSING, DIAGRAMS, ENGINE, MIGRATIONS, SLOTS, block, engine  # noqa: E402

CORNERS = ('oo', 'no', 'on', 'nn')  # (first party, second party): old or new


def nodes(p):
    return {n['id']: n for n in p['nodes']}


def path_of(p):
    """The schedule: follow the arrows from the starting configuration to the goal."""
    nxt = {e['a']: e['b'] for e in p['edges'] if e['k'] == 'arrow'}
    walk, at = ['oo'], 'oo'
    while at in nxt and len(walk) < 10:
        at = nxt[at]
        walk.append(at)
    return walk


class Migrations(unittest.TestCase):
    def test_two_panels_with_the_four_configurations_in_the_same_places(self):
        self.assertEqual(len(MIGRATIONS['panels']), 2)
        places = [{i: (nodes(p)[i]['x'], nodes(p)[i]['y']) for i in CORNERS} for p in MIGRATIONS['panels']]
        self.assertEqual(places[0], places[1])

    def test_crossed_out_corners_are_the_mixed_configurations_that_fail(self):
        crossed = [{i for i in CORNERS if nodes(p)[i].get('off')} for p in MIGRATIONS['panels']]
        self.assertEqual(crossed[0], {'no', 'on'})   # rings and ingest storage: both mixed configurations fail
        self.assertEqual(crossed[1], {'on'})         # shuffle sharding: readers on shards first fails

    def test_every_schedule_reaches_the_goal_and_never_touches_a_crossed_configuration(self):
        for p in MIGRATIONS['panels']:
            walk = path_of(p)
            self.assertEqual(walk[-1], 'nn', p['title'])
            self.assertFalse([i for i in walk if nodes(p)[i].get('off')], p['title'])

    def test_a_third_value_appears_exactly_where_both_mixed_configurations_fail(self):
        for p in MIGRATIONS['panels']:
            both_fail = nodes(p)['no'].get('off') and nodes(p)['on'].get('off')
            third = [i for i in path_of(p) if i not in CORNERS]
            self.assertEqual(bool(third), bool(both_fail), p['title'])
            self.assertTrue(all(nodes(p)[i]['k'] == 'med' for i in third), p['title'])

    def test_each_shape_names_its_migrations_and_the_caption_keeps_their_waits(self):
        first, second = MIGRATIONS['panels']
        self.assertIn('rings', first['sub'])
        self.assertIn('ingest storage', first['sub'])
        self.assertIn('shuffle sharding', second['sub'])
        self.assertIn('lifetime', ' '.join(e['label'] for e in second['edges']))
        self.assertIn('13 hours', MIGRATIONS['caption'])
        self.assertIn('12-hour', MIGRATIONS['caption'])

    def test_the_block_draws_crossed_nodes_and_part_one_keeps_its_engine(self):
        html = block('migrations')
        self.assertIn('n.off', html)
        self.assertNotIn('n.off', ENGINE)
        for name in DIAGRAMS:
            if name in CROSSING:
                self.assertIn('n.off', block(name), name)
            else:
                self.assertIn(ENGINE, block(name), name)
        script = html.split('<script>')[1].split('</script>')[0]
        self.assertNotIn('\n\n', script)

    def test_both_engines_come_from_one_template_with_named_slots(self):
        # each slot holds Part 1's code or Part 2's crossing, so the two engines differ only where a slot says
        self.assertEqual(engine(crossing=False), ENGINE)
        self.assertEqual(sorted(SLOTS), ['legend_off', 'legend_stroke', 'node_cross', 'node_stroke'])
        for crossing in (False, True):
            self.assertNotIn('@@', engine(crossing=crossing))
        self.assertEqual(engine(crossing=True).count('off'), sum(crossed.count('off') for _, crossed in SLOTS.values()))


class Decouple(unittest.TestCase):
    def test_one_panel_with_the_log_between_writers_and_ingesters_and_the_cores_still_shared(self):
        (p,) = DIAGRAMS['decouple']['panels']
        e = {(x['a'], x['b']): x['k'] for x in p['edges']}
        self.assertEqual(e.get(('d', 'l')), 'arrow')
        self.assertEqual(e.get(('l', 'i')), 'arrow')
        self.assertNotIn(('d', 'i'), e)
        self.assertIn(('i', 'c'), e)
        self.assertEqual(e.get(('q', 'i')), 'arrow')


class Fixes2(unittest.TestCase):
    """The section has two dead ends, and the figure draws both: the queue and the test of one version."""

    def test_two_panels_one_per_dead_end(self):
        self.assertEqual([p['title'] for p in DIAGRAMS['fixes2']['panels']],
                         ['Decouple with a queue', 'Test the new version alone'])

    def test_the_queue_removes_the_calls_and_adds_one_medium_that_later_parties_join(self):
        p = DIAGRAMS['fixes2']['panels'][0]
        n = nodes(p)
        (q,) = [i for i, x in n.items() if x['k'] == 'med']
        self.assertTrue(n['calls'].get('off'))
        self.assertFalse([e for e in p['edges'] if 'calls' in (e['a'], e['b'])])
        e = {(x['a'], x['b']): x['k'] for x in p['edges']}
        self.assertEqual(e[('pr', q)], 'arrow')
        self.assertEqual(e[(q, 'co')], 'arrow')
        self.assertIn(('later', q), e)
        self.assertEqual(n[q]['l2'], 'stock, delay, order')

    def test_the_rollouts_live_set_with_what_the_test_lacks_crossed_out(self):
        p = DIAGRAMS['fixes2']['panels'][1]
        n = nodes(p)
        self.assertTrue(n['o'].get('off'))
        self.assertFalse(n['n'].get('off'))
        e = {(x['a'], x['b']): x['k'] for x in p['edges']}
        self.assertEqual(e[('n', 'st')], 'line')
        self.assertEqual(e[('o', 'st')], 'dash')
        self.assertIn('old', n['st']['l2'])


if __name__ == '__main__':
    unittest.main()
