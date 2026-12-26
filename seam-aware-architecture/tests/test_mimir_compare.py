"""A drawing against the realised incidence, per medium: drawn as a node, as edges, or not at all; what it loses."""
import unittest

import model_path  # noqa: F401
from incidence.compare import by_medium, compare

INC = {
    ('compactor', 'bucket:b'): {'read': set(), 'write': {'delete'}},
    ('ingester', 'bucket:b'): {'write': {'append'}},
    ('querier', 'bucket:b'): {'read': set()},
    ('ruler-querier', 'bucket:b'): {'read': set()},
    ('store-gateway', 'bucket:b'): {'read': set()},
    ('query-frontend', 'queue:q'): {'write': {'enqueue'}},
    ('querier', 'queue:q'): {'read': set()},
    ('query-scheduler', 'queue:q'): {'control': set()},
    ('distributor', 'ring:d'): {'write': set(), 'read': set()},
}
REPLICAS = {'compactor': 1, 'ingester': 3, 'querier': 6, 'ruler-querier': 6, 'store-gateway': 3,
            'query-frontend': 2, 'query-scheduler': 2, 'distributor': 3}
DIAGRAMS = [{'name': 'overview', 'nodes': [
    {'id': 'sg', 'component': 'store-gateway', 'copies': True},
    {'id': 'ing', 'component': 'ingester', 'copies': True},
    {'id': 'qf', 'component': 'query-frontend', 'copies': True},
    {'id': 'q', 'component': 'querier', 'copies': True},
    {'id': 'obj', 'label': 'Object storage', 'medium': 'bucket:b'}],
    'edges': [{'from': 'sg', 'to': 'obj'}, {'from': 'ing', 'to': 'obj'},
              {'from': 'qf', 'to': 'q', 'stands_for': 'queue:q'}]}]


class Compare(unittest.TestCase):
    def setUp(self):
        self.rows = {r['medium']: r for r in compare(by_medium(INC, REPLICAS), DIAGRAMS)}

    def test_a_node_with_two_of_five_parties_reports_three_missing(self):
        r = self.rows['bucket:b']
        self.assertEqual(r['drawn'], 'node')
        self.assertEqual(r['parties_drawn'], ['ingester', 'store-gateway'])
        self.assertEqual(r['missing'], ['compactor', 'querier', 'ruler-querier'])
        self.assertIn('more ends', r['lost'])
        self.assertNotIn('inside', r['lost'])

    def test_an_arrow_between_two_parties_is_edges(self):
        r = self.rows['queue:q']
        self.assertEqual(r['drawn'], 'edges')
        self.assertEqual(r['missing'], ['query-scheduler'])
        self.assertIn('inside', r['lost'])
        self.assertIn('more ends', r['lost'])

    def test_an_absent_medium_misses_every_party(self):
        r = self.rows['ring:d']
        self.assertEqual((r['drawn'], r['missing']), ('absent', ['distributor']))

    def test_copies_without_a_second_component_are_lost_unless_drawn(self):
        self.assertIn('more copies', self.rows['ring:d']['lost'])
        self.assertEqual(self.rows['bucket:b']['copies_shown'], ['ingester', 'store-gateway'])

    def test_a_single_copy_party_drawn_plain_keeps_more_copies(self):
        inc = {('ingester', 'bucket:b'): {'write': set()}, ('compactor', 'bucket:b'): {'read': set()},
               ('store-gateway', 'bucket:b'): {'read': set()}}
        d = [{'name': 'x', 'nodes': DIAGRAMS[0]['nodes'] + [{'id': 'c', 'component': 'compactor', 'copies': False}],
              'edges': [{'from': 'sg', 'to': 'obj'}, {'from': 'ing', 'to': 'obj'}, {'from': 'obj', 'to': 'c'}]}]
        r = compare(by_medium(inc, REPLICAS), d)[0]
        self.assertEqual(r['lost'], [])

    def test_a_medium_with_one_copy_carries_no_seam_and_loses_nothing(self):
        r = compare(by_medium({('compactor', 'ring:c'): {'write': set()}}, REPLICAS), DIAGRAMS)[0]
        self.assertEqual((r['seam'], r['drawn'], r['lost']), (False, 'absent', []))
        self.assertTrue(self.rows['ring:d']['seam'])

    def test_no_drawing_shows_roles(self):
        self.assertFalse(any(r['roles_shown'] for r in self.rows.values()))

    def test_rows_are_sorted_by_instance_arity(self):
        rows = compare(by_medium(INC, REPLICAS), DIAGRAMS)
        self.assertEqual([r['medium'] for r in rows], ['bucket:b', 'queue:q', 'ring:d'])


if __name__ == '__main__':
    unittest.main()
