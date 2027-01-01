"""Real mode's process manager: the library in model/cairn/supervisor.py starts the versions a test deploys whole on
the real runtime, v1 whole and the part of v6 its test deploys, and refuses the others by name, and its command line lives in realmode/supervise.py, outside
model/, whose files are libraries.

Run: python3 -m unittest discover -s tests
"""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

import model_path  # noqa: F401
from cairn import supervisor

HERE = os.path.dirname(os.path.abspath(__file__))
ENTRY = os.path.join(HERE, '..', 'realmode', 'supervise.py')


class Versions(unittest.TestCase):

    def test_real_mode_starts_the_versions_a_real_mode_test_deploys(self):
        # test_v1.RealTest deploys v1 on the real runtime, and test_v6.RealTest the part of v6 its REAL_ROLES name. v2
        # to v4 have a start(), the building block v6's start reuses, but nothing deploys them in real mode, so real
        # mode refuses them.
        self.assertEqual(sorted(supervisor.VERSIONS), [1, 6])
        for v, module in supervisor.VERSIONS.items():
            self.assertIs(module, importlib.import_module('cairn.versions.v%d' % v))
            self.assertTrue(hasattr(module, 'start'))

    def test_a_version_without_real_mode_is_refused_by_name(self):
        smallest = {'version': 6, 'kv': 'consul', 'rings': {'store': 'consul'}, 'nodes': {'consul': {'role': 'consensus'}}}
        self.assertIs(supervisor.real_version(smallest), supervisor.VERSIONS[6])
        for v in (2, 3, 4, 5):
            with self.subTest(version=v), self.assertRaises(ValueError) as err:
                supervisor.real_version({'version': v})
            self.assertIn('version %d runs in the simulation only' % v, str(err.exception))


class CommandLine(unittest.TestCase):

    def test_the_command_line_names_its_usage_and_refuses_anything_else(self):
        for argv in ([], ['only-one'], ['--node', 'n'], ['--chekc', 'a', 'b']):
            with self.subTest(argv=argv):
                r = subprocess.run([sys.executable, ENTRY] + argv, capture_output=True, text=True, timeout=30)
                self.assertEqual(r.returncode, 2)
                self.assertIn('supervise.py CONFIG BASE', r.stderr)

    def test_a_simulation_only_version_exits_2_before_starting_anything(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'v5.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'version': 5, 'nodes': {}}, f)
            r = subprocess.run([sys.executable, ENTRY, path, os.path.join(d, 'run')], capture_output=True, text=True,
                               timeout=30)
            self.assertEqual((r.returncode, r.stderr), (2, 'version 5 runs in the simulation only; real mode starts '
                                                           'versions 1, 6\n'))
            self.assertFalse(os.path.exists(os.path.join(d, 'run')))

    def test_nodes_are_started_through_the_same_entry_point(self):
        self.assertEqual(supervisor.node_command('/x/supervise.py', 'n1', 'c.json', 'b'),
                         [sys.executable, '/x/supervise.py', '--node', 'n1', 'c.json', 'b'])


if __name__ == '__main__':
    unittest.main()
