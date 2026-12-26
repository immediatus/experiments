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

from diagrams import DIAGRAMS, ENGINE, MIGRATIONS, PART2, block  # noqa: E402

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
    def test_three_panels_with_the_four_configurations_in_the_same_places(self):
        self.assertEqual(len(MIGRATIONS['panels']), 3)
        places = [{i: (nodes(p)[i]['x'], nodes(p)[i]['y']) for i in CORNERS} for p in MIGRATIONS['panels']]
        self.assertEqual(places[0], places[1])
        self.assertEqual(places[0], places[2])

    def test_crossed_out_corners_are_the_mixed_configurations_that_fail(self):
        crossed = [{i for i in CORNERS if nodes(p)[i].get('off')} for p in MIGRATIONS['panels']]
        self.assertEqual(crossed[0], {'no', 'on'})   # rings: two stores, two rings, both ways
        self.assertEqual(crossed[1], {'on'})         # shuffle sharding: readers on shards first fails
        self.assertEqual(crossed[2], {'no', 'on'})   # ingest storage: both fail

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

    def test_the_waits_on_the_schedules_are_the_lifetimes_of_the_post(self):
        labels = [' '.join(e['label'] for e in p['edges']) for p in MIGRATIONS['panels']]
        self.assertIn('13 h', labels[1])
        self.assertIn('12 h', labels[2])
        self.assertIn('not stated', labels[2])

    def test_the_block_draws_crossed_nodes_and_part_one_keeps_its_engine(self):
        html = block('migrations')
        self.assertIn('n.off', html)
        self.assertNotIn('n.off', ENGINE)
        for name in DIAGRAMS:
            if name in PART2:
                self.assertIn('n.off', block(name), name)
            else:
                self.assertIn(ENGINE, block(name), name)
        script = html.split('<script>')[1].split('</script>')[0]
        self.assertNotIn('\n\n', script)

    def test_the_description_names_three_panels(self):
        self.assertTrue(MIGRATIONS['aria'].startswith('Three panels'))


if __name__ == '__main__':
    unittest.main()
