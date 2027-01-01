"""Cairn's realised incidence from a run's recorded calls: media by server and key, roles by method."""
import ast
import os
import unittest

import model_path  # noqa: F401
from incidence import cairn
from incidence.cairn import DIAGRAM_NAMES, coverage_config, incidence_from_run, replicas
from incidence.mermaid import read_flowchart

ROLES = {'ing1': 'ingester', 'ing2': 'ingester', 'dist1': 'distributor', 'q1': 'querier', 'sg1': 'store-gateway',
         'qf1': 'query-frontend', 'qs1': 'query-scheduler', 'consul': 'consensus', 's3': 'bucket',
         's3-rules': 'bucket', 'metadata-cache1': 'metadata-cache', 'metadata-cache2': 'metadata-cache',
         'ruler1': 'ruler', 'writer1': 'writer', 'rules-loader': 'rules-loader'}
CALLS = [
    (1.0, 'writer1', 'dist1', 'push'),
    (1.0, 'dist1', 'ing1', 'ingester_push'),
    (2.0, 'ing1', 'consul', 'kv_cas'),
    (2.0, 'ing2', 'consul', 'kv_get'),
    (3.0, 'sg1', 'consul', 'kv_cas'),
    (3.0, 'q1', 'consul', 'kv_get'),
    (4.0, 'ing1', 's3', 'put'),
    (4.0, 'q1', 's3', 'get'),
    (5.0, 'ruler1', 's3-rules', 'list'),
    (5.0, 'rules-loader', 's3-rules', 'put'),
    (6.0, 'q1', 'metadata-cache1', 'get_multi'),
    (6.0, 'ruler1', 'metadata-cache2', 'set'),
    (7.0, 'qf1', 'qs1', 'enqueue'),
    (7.0, 'q1', 'qs1', 'querier_loop'),
    (7.0, 'qs1', 'q1', 'process'),
    (8.0, 'qf1', 'qs1', 'ping'),
]
KEYS = [(2.0, 'ing1', 'consul', 'kv_cas', 'collectors/ring'), (2.0, 'ing2', 'consul', 'kv_get', 'collectors/ring'),
        (3.0, 'sg1', 'consul', 'kv_cas', 'store-gateway'), (3.0, 'q1', 'consul', 'kv_get', 'store-gateway'),
        (6.0, 'ruler1', 'metadata-cache2', 'set', 'ruler:iter:rules')]


class FromRun(unittest.TestCase):
    def setUp(self):
        self.r = incidence_from_run(CALLS, KEYS, ROLES)
        self.inc = self.r['incidence']

    def test_a_call_between_components_is_an_interface(self):
        self.assertIn(('distributor', 'ingester', 'ingester_push'), self.r['interfaces'])
        self.assertIn(('query-scheduler', 'querier', 'process'), self.r['interfaces'])
        self.assertNotIn('ingester', {m for _, m in self.inc})

    def test_session_calls_to_the_scheduler_are_interfaces(self):
        self.assertIn(('query-frontend', 'query-scheduler', 'ping'), self.r['interfaces'])

    def test_a_cache_cluster_is_one_medium_and_two_buckets_are_two(self):
        self.assertEqual(self.inc[('querier', 'cache:metadata-cache')], {'read': {''}})
        self.assertIn(('ruler', 'cache:metadata-cache'), self.inc)
        self.assertIn(('querier', 'bucket:s3'), self.inc)
        self.assertIn(('ruler', 'bucket:s3-rules'), self.inc)

    def test_one_kv_server_holds_one_medium_per_key(self):
        self.assertEqual(self.inc[('ingester', 'kv:collectors/ring')], {'write': {'cas'}, 'read': {''}})
        self.assertEqual(self.inc[('querier', 'kv:store-gateway')], {'read': {''}})
        self.assertNotIn(('querier', 'kv:collectors/ring'), self.inc)

    def test_the_scheduler_queue_is_a_medium_its_host_does_not_call(self):
        self.assertEqual(self.inc[('query-frontend', 'queue:query-scheduler')], {'write': {'enqueue'}})
        self.assertEqual(self.inc[('querier', 'queue:query-scheduler')], {'read': {''}, 'write': {'dequeue'}})

    def test_control_is_never_inferred(self):
        self.assertFalse(any('control' in roles for roles in self.inc.values()))

    def test_actors_touch_media_but_are_not_parties(self):
        self.assertNotIn(('rules-loader', 'bucket:s3-rules'), self.inc)
        self.assertEqual(self.r['actor_incidence'][('rules-loader', 'bucket:s3-rules')], {'write': {'put'}})

    def test_calls_are_counted_per_party_and_medium(self):
        self.assertEqual(self.r['counts'][('querier', 'queue:query-scheduler')], 1)

    def test_an_unknown_method_on_a_medium_is_an_error(self):
        with self.assertRaises(KeyError):
            incidence_from_run([(1.0, 'q1', 's3', 'copy')], [], ROLES)

    def test_a_kv_call_without_its_key_is_an_error(self):
        with self.assertRaises(ValueError):
            incidence_from_run([(1.0, 'q1', 'consul', 'kv_get')], [], ROLES)




class Versions(unittest.TestCase):
    CFG = {'nodes': {'r1': {'role': 'reader', 'params': {'interval': 60.0, 'range_s': 3600.0}},
                     'r2': {'role': 'reader'}, 'q1': {'role': 'querier', 'params': {'x': 1}},
                     'q2': {'role': 'querier'}, 's3': {'role': 'bucket'}, 'mc1': {'role': 'metadata-cache'},
                     'consul': {'role': 'consensus'}, 'w1': {'role': 'writer'}}}

    def test_coverage_time_shifts_the_last_reader_only(self):
        out = coverage_config(self.CFG, 13 * 3600.0)
        self.assertEqual(out['nodes']['r2']['params'], {'end_offset_s': 13 * 3600.0})
        self.assertEqual(out['nodes']['r1'], self.CFG['nodes']['r1'])
        self.assertEqual(out['nodes']['q1'], self.CFG['nodes']['q1'])
        self.assertNotIn('params', self.CFG['nodes']['r2'])

    def test_coverage_needs_two_readers(self):
        cfg = {'nodes': {k: v for k, v in self.CFG['nodes'].items() if k != 'r1'}}
        with self.assertRaises(ValueError):
            coverage_config(cfg, 13 * 3600.0)

    def test_replicas_count_components_only(self):
        self.assertEqual(replicas(self.CFG), {'querier': 2})

    def test_every_version_names_every_diagram_node(self):
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'diagrams')
        for v in (1, 2, 3, 4):
            with open(os.path.join(here, 'v%d.mmd' % v), encoding='utf-8') as f:
                read_flowchart(f.read(), DIAGRAM_NAMES[v])


class Section(unittest.TestCase):
    """T2's runs are long enough to see every writer of the blocks bucket and the compactor's deletes (Review Focus 5)."""

    def test_each_version_sees_the_bucket_writers(self):
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'expected', 'results.txt')
        with open(here, encoding='utf-8') as f:
            text = f.read()
        block = text[text.index('\nT2 '):text.index('\nT3 ')]
        versions = block.split('\n  v')[1:]
        self.assertEqual(len(versions), 4)
        for i, v in enumerate(versions, 1):
            lines = v.split('\n')
            parties = next(lines[j + 1] for j, line in enumerate(lines) if line.strip().startswith('bucket:s3 '))
            self.assertIn('ingester:', parties)
            self.assertRegex(parties, r'ingester:[^ ]*w\(put\)')
            if i >= 2:  # deletes come after the 12 h deletion delay that follows the first 12 h compaction
                self.assertRegex(parties, r'compactor:[^ ]*w\(delete,put\)')


class Roles(unittest.TestCase):
    """Who is an outside actor, a media server or a component is written once, in incidence.cairn."""

    def test_components_are_neither_actors_nor_media_servers(self):
        self.assertEqual([r for r in ('ingester', 'querier', 'writer', 'reader', 'rules-loader', 'bucket', 'log-broker',
                                      'consensus', 'metadata-cache', None) if cairn.component(r)], ['ingester', 'querier'])
        self.assertEqual([r for r in ('bucket', 'log-broker', 'consensus', 'metadata-cache', 'ingester')
                          if cairn.media_server(r)], ['bucket', 'log-broker', 'consensus', 'metadata-cache'])

    def test_no_other_module_defines_them(self):
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model', 'incidence')
        found = []
        for name in sorted(os.listdir(folder)):
            if name.endswith('.py') and name != 'cairn.py':
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    tree = ast.parse(f.read())
                found += ['%s:%s' % (name, n.name) for n in tree.body if isinstance(n, ast.FunctionDef)
                          and n.name in ('_server', '_servers', '_component', 'component', 'media_server')]
                found += ['%s:%s' % (name, t.id) for n in tree.body if isinstance(n, ast.Assign)
                          for t in n.targets if isinstance(t, ast.Name) and t.id in ('ACTORS', 'SERVERS')]
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
