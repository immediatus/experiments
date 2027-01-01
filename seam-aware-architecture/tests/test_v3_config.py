"""Cairn v3's configuration: v2's deployment plus two query-frontends, two query-schedulers and three results-cache
memcacheds, with readers querying the frontends. Simulation only. Fast: no node runs.

Run: python3 -m unittest discover -s tests -p test_v3_config.py
"""
import unittest

import model_path  # noqa: F401
from cairn import supervisor
from cairn.rt.sim import World
from cairn.versions import v2, v3


def small(cfg, series=40):
    for t in cfg['tenants'].values():
        t['active_series'], t['churn_per_h'] = series, 0.0
    for node in cfg['nodes'].values():
        if node['role'] == 'writer':
            node['params'] = dict(node.get('params', {}), record_acks=True)
    return cfg


class ConfigTest(unittest.TestCase):
    def test_the_v3_configuration_is_v2s_plus_frontends_schedulers_and_a_results_cache(self):
        two, three = v2.load(), v3.load()
        self.assertEqual(three['version'], 3)
        added = sorted(set(three['nodes']) - set(two['nodes']))
        self.assertEqual(added, ['qf1', 'qf2', 'qs1', 'qs2', 'results-cache1', 'results-cache2', 'results-cache3'])
        self.assertEqual(sorted(set(two['nodes']) - set(three['nodes'])), [])
        roles = {n: three['nodes'][n]['role'] for n in added}
        self.assertEqual(sorted(set(roles.values())), ['query-frontend', 'query-scheduler', 'results-cache'])
        for name, node in three['nodes'].items():
            if node['role'] == 'querier':
                self.assertEqual(node['params'], dict(two['nodes'][name]['params'], schedulers=['qs1', 'qs2']))
            elif name in two['nodes']:
                self.assertEqual(node, two['nodes'][name])
        for n in ('results-cache1', 'results-cache2', 'results-cache3'):  # memcached-frontend: -m 1024 -I 25m
            self.assertEqual(three['nodes'][n]['params'], {'memory': 1024 * 1024 * 1024, 'item_size_max': 25 * 1024 * 1024})
        for n in ('qf1', 'qf2'):
            self.assertEqual(three['nodes'][n]['params'], {'results_cache_timeout': 0.5,
                                                           'results_cache_max_item_size': 25 * 1024 * 1024})
        self.assertNotIn(3, supervisor.VERSIONS)  # a start() v6 reuses, but no real-mode deployment: the simulation only

    def test_readers_query_the_frontends(self):
        cfg = v3.load()
        w = World(seed=1)
        nodes = v3.deploy_sim(w, cfg)
        for name in sorted(nodes):  # the World never runs: stopping each node closes coroutines that never started
            self.addCleanup(w.crash, name)
        self.assertEqual(nodes['reader1'].queriers, ['qf1', 'qf2'])
        self.assertEqual(nodes['qf1'].cache.servers, ['results-cache1', 'results-cache2', 'results-cache3'])


if __name__ == '__main__':
    unittest.main()
