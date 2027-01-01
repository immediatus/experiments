"""Cairn v2's configuration: v1's deployment plus one compactor and three store-gateways, with the queriers reading
blocks through the store-gateways. Simulation only: real mode is built for v1 and v6. Fast: no node runs.

Run: python3 -m unittest discover -s tests -p test_v2_config.py
"""
import unittest

import model_path  # noqa: F401
from cairn import supervisor
from cairn.versions import v1, v2


def small(cfg, series=40):
    """The v2 deployment with a small workload, so a run can pass the 12 h store boundary."""
    for t in cfg['tenants'].values():
        t['active_series'], t['churn_per_h'] = series, 0.0
    for node in cfg['nodes'].values():
        if node['role'] == 'writer':
            node['params'] = dict(node.get('params', {}), record_acks=True)
    return cfg


class ConfigTest(unittest.TestCase):
    def test_the_v2_configuration_is_v1s_plus_a_compactor_and_three_store_gateways(self):
        one, two = v1.load(), v2.load()
        self.assertEqual(two['version'], 2)
        added = sorted(set(two['nodes']) - set(one['nodes']))
        self.assertEqual(added, ['compactor1', 'sg1', 'sg2', 'sg3'])
        self.assertEqual(sorted(set(one['nodes']) - set(two['nodes'])), [])
        self.assertEqual({two['nodes'][n]['role'] for n in added}, {'compactor', 'store-gateway'})
        for name, node in two['nodes'].items():
            if node['role'] == 'querier':
                self.assertIs(node['params']['store_gateways'], True)
            elif name in one['nodes']:
                self.assertEqual(node, one['nodes'][name])
        self.assertNotIn(2, supervisor.VERSIONS)  # a start() v6 reuses, but no real-mode deployment: the simulation only


if __name__ == '__main__':
    unittest.main()
