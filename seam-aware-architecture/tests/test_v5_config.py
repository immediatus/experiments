"""Cairn v5's configuration: v4's components on gossip, with one overrides file, global limits and shuffle sharding,
at v5's topology; each tenant has its class's limits. Simulation only. Fast: no node runs.

Run: python3 -m unittest discover -s tests -p test_v5_config.py
"""
import collections
import copy
import unittest

import model_path  # noqa: F401
from cairn import supervisor
from cairn.media.overrides import assign_class, tenant_classes
from cairn.versions import v4, v5

KEEP = {'ingester': 6, 'distributor': 2, 'querier': 4, 'store-gateway': 3, 'ruler': 2}


def small(cfg, tenants=4):
    """The same deployment with fewer replicas and tenants: what is tested here does not depend on their number."""
    cfg, seen = copy.deepcopy(cfg), collections.Counter()
    kept = sorted(cfg['tenants'])[:tenants]
    for name in list(cfg['nodes']):
        node = cfg['nodes'][name]
        seen[node['role']] += 1
        if seen[node['role']] > KEEP.get(node['role'], 99) or node.get('tenant', kept[0]) not in kept:
            del cfg['nodes'][name]
    for part in ('tenants', 'overrides', 'rules'):
        cfg[part] = {t: v for t, v in cfg[part].items() if t in kept}
    return cfg


def names(cfg, role):
    return [n for n, node in cfg['nodes'].items() if node['role'] == role]


class ConfigTest(unittest.TestCase):
    def test_the_v5_configuration_is_m7a_topology_on_memberlist(self):
        four, five = v4.load(), v5.load()
        count = collections.Counter(n['role'] for n in five['nodes'].values())
        self.assertEqual({r: count[r] for r in ('ingester', 'distributor', 'querier', 'store-gateway', 'ruler', 'compactor',
                                                'query-scheduler', 'query-frontend', 'consensus')},
                         {'ingester': 12, 'distributor': 3, 'querier': 24, 'store-gateway': 6, 'ruler': 3, 'compactor': 1,
                          'query-scheduler': 2, 'query-frontend': 2, 'consensus': 0})
        self.assertEqual(five['rings'], {'store': 'memberlist'})
        self.assertEqual((five['version'], len(five['tenants'])), (5, 30))
        for name in names(four, 'querier') + names(four, 'store-gateway') + names(four, 'ruler') + names(four, 'query-frontend'):
            self.assertEqual(five['nodes'][name], four['nodes'][name])  # a replica is configured as in v4
        self.assertEqual(sorted(five['rules']), sorted(five['tenants']))
        self.assertNotIn(5, supervisor.VERSIONS)  # gossip rings and the pod model: the simulation only

    def test_each_tenant_has_its_classs_limits_and_an_extra_small_one_has_none_of_its_own(self):
        cfg, classes, seen = v5.load(), tenant_classes(), set()
        xs = classes['extra_small']
        self.assertEqual(cfg['limits'], {
            'ingestion_rate': xs['rate'], 'ingestion_burst_size': xs['burst'], 'max_global_series_per_user': xs['series'],
            'ingestion_tenant_shard_size': 3, 'max_queriers_per_tenant': 10, 'store_gateway_tenant_shard_size': 3,
            'ruler_tenant_shard_size': 2})
        for t, spec in cfg['tenants'].items():
            name = assign_class(spec['active_series'], classes)
            seen.add(name)
            c = classes[name]
            want = {} if name == 'extra_small' else {
                'ingestion_rate': c['rate'], 'ingestion_burst_size': c['burst'], 'max_global_series_per_user': c['series'],
                'ingestion_tenant_shard_size': c['ingester_shard'], 'ruler_tenant_shard_size': c['ruler_shard'],
                'store_gateway_tenant_shard_size': c['store_gateway_shard']}
            self.assertEqual(cfg['overrides'].get(t, {}), want, t)
            share = min(c['ingester_shard'], 12)
            self.assertGreaterEqual(int(c['series'] * 3 / share), 1)  # a share that rounds to 0 is no limit at all
        for n in names(cfg, 'writer'):  # one request is a small part of the burst, as 2,000 samples are of 200,000
            t, node = cfg['nodes'][n]['tenant'], cfg['nodes'][n]
            burst = cfg['overrides'].get(t, cfg['limits'])['ingestion_burst_size']
            self.assertEqual(node['params'], {'max_samples_per_send': burst / 10, 'idle_timeout': 0.0})
        self.assertTrue({'extra_small', 'medium_small', 'small'} <= seen)
        self.assertTrue(seen & {'medium', 'big', 'super'})


if __name__ == '__main__':
    unittest.main()
