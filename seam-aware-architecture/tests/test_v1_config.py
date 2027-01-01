"""Cairn v1's configuration: one file names every node with its role and parameters (spec Section 2.3: six
ingesters, two of every other component, the consensus store, the bucket), plus the workload: tenants, writers,
readers; a configuration with an unknown role or parameter is refused. Fast: no node runs.

Run: python3 -m unittest discover -s tests -p test_v1_config.py
"""
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World
from cairn.versions import v1


class ConfigTest(unittest.TestCase):
    def test_the_v1_configuration_names_spec_2_3s_deployment(self):
        cfg = v1.load()
        roles = {}
        for name, node in cfg['nodes'].items():
            roles.setdefault(node['role'], []).append(name)
        self.assertEqual(len(roles['ingester']), 6)
        for role in ('distributor', 'querier', 'writer', 'reader'):
            self.assertEqual(len(roles[role]), 2, role)
        self.assertEqual(len(roles['consensus']), 1)
        self.assertEqual(len(roles['bucket']), 1)

    def test_an_unknown_role_or_parameter_is_refused(self):
        cfg = v1.load()
        cfg['nodes']['x'] = {'role': 'oracle'}
        with self.assertRaisesRegex(ValueError, 'unknown role'):
            v1.deploy_sim(World(seed=1), cfg)
        cfg = v1.load()
        cfg['nodes']['ing1']['params'] = {'no_such': 1}
        w = World(seed=1)
        with self.assertRaises(TypeError):
            v1.deploy_sim(w, cfg)
        w.run(until=1)  # the nodes started before the refusal run their first step


if __name__ == '__main__':
    unittest.main()
