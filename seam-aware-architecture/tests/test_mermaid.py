"""A frozen Mermaid flowchart read into the transcription form track 1 uses."""
import unittest

import model_path  # noqa: F401
from incidence.mermaid import read_flowchart

TEXT = '''%% a comment
flowchart LR
    writers["Tenant writers"] -->|push| distributor["Distributor"]
    distributor -->|"write, replicated x3"| ingester["Ingester"]
    ingester -->|"upload blocks"| bucket[("Object storage")]
    frontend["Query-frontend"] -->|enqueue| scheduler["Query-scheduler"]
    querier["Querier"] --> ingester
'''
NAMES = {'writers': {'actor': True}, 'distributor': {'component': 'distributor'},
         'ingester': {'component': 'ingester', 'copies': True, 'copies_by': 'edge label'},
         'bucket': {'medium': 'bucket:s3'}, 'frontend': {'component': 'query-frontend'},
         'scheduler': {'component': 'query-scheduler', 'medium': 'queue:query-scheduler'},
         'querier': {'component': 'querier'}}


class Flowchart(unittest.TestCase):
    def setUp(self):
        self.d = read_flowchart(TEXT, NAMES)
        self.nodes = {n['id']: n for n in self.d['nodes']}

    def test_nodes_carry_their_label_and_mapping(self):
        self.assertEqual(self.nodes['bucket']['label'], 'Object storage')
        self.assertTrue(self.nodes['bucket']['cylinder'])
        self.assertEqual(self.nodes['bucket']['medium'], 'bucket:s3')
        self.assertTrue(self.nodes['writers']['actor'])
        self.assertTrue(self.nodes['ingester']['copies'])

    def test_a_host_box_is_a_component_and_a_medium(self):
        self.assertEqual((self.nodes['scheduler']['component'], self.nodes['scheduler']['medium']),
                         ('query-scheduler', 'queue:query-scheduler'))

    def test_labelled_and_plain_edges(self):
        edges = {(e['from'], e['to']): e['label'] for e in self.d['edges']}
        self.assertEqual(edges[('distributor', 'ingester')], 'write, replicated x3')
        self.assertEqual(edges[('writers', 'distributor')], 'push')
        self.assertEqual(edges[('querier', 'ingester')], '')
        self.assertEqual(len(self.d['edges']), 5)

    def test_a_node_without_a_name_is_an_error(self):
        with self.assertRaises(KeyError):
            read_flowchart(TEXT, {k: v for k, v in NAMES.items() if k != 'querier'})

    def test_a_line_that_is_not_an_edge_is_an_error(self):
        with self.assertRaises(ValueError):
            read_flowchart('flowchart LR\n    a ==> b\n', {'a': {'actor': True}, 'b': {'actor': True}})


if __name__ == '__main__':
    unittest.main()
