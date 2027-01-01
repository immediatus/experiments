"""Cairn v6's configuration: v5 with ingest storage, its topology and partition shards, and what real mode accepts:
the part of v6 it deploys, with a configuration that asks for more refused. Fast: no node runs.

Run: python3 -m unittest discover -s tests -p test_v6_config.py
"""
import collections
import copy
import unittest

import model_path  # noqa: F401
from cairn import supervisor
from cairn.versions import role_names, v5, v6
from incidence.score import small_topology

ZONES = {'zone-a', 'zone-b', 'zone-c'}


def small(cfg, tenants=4):
    """Fewer tenants and replicas of the stateless roles; every ingester and broker stays, so the partitions do."""
    return small_topology(cfg, tenants)


names = role_names


def tiny():
    """A small v6 for real mode: one zone of 2 ingesters, one broker with replication factor 1, Consul."""
    cfg = v6.load()
    keep = ('consul', 'kafka-0', 's3', 'ingester-zone-a-0', 'ingester-zone-a-1', 'dist1', 'q1')
    cfg['nodes'] = {n: copy.deepcopy(cfg['nodes'].get(n, {'role': 'consensus'})) for n in keep}
    cfg['nodes']['consul'] = {'role': 'consensus', 'params': {'election_timeout': 0.5}}
    cfg['nodes']['q1'] = {'role': 'querier'}
    cfg['rings'] = {'store': 'consul'}
    cfg['log'] = dict(cfg['log'], brokers=['kafka-0'], replication_factor=1, min_insync_replicas=1)
    return cfg


class ConfigTest(unittest.TestCase):
    def test_v6_json_is_v5_json_with_the_documented_changes(self):
        self.assertEqual(v6.load(), v6.build(v5.load()))

    def test_the_topology_is_m8b(self):
        cfg = v6.load()
        ingesters = names(cfg, 'ingester')
        self.assertEqual(ingesters, sorted('ingester-zone-%s-%d' % (z, k) for z in 'abc' for k in range(4)))
        self.assertEqual({cfg['nodes'][n]['zone'] for n in ingesters}, ZONES)
        self.assertEqual([n for n in ingesters if cfg['nodes'][n].get('params', {}).get('ship') is False],
                         ['ingester-zone-c-%d' % k for k in range(4)])
        self.assertEqual(names(cfg, 'log-broker'), ['kafka-0', 'kafka-1', 'kafka-2'])
        self.assertEqual(cfg['log'], {'brokers': ['kafka-0', 'kafka-1', 'kafka-2'], 'partitions': 8,
                                      'replication_factor': 3, 'min_insync_replicas': 2})
        self.assertEqual(sorted(collections.Counter(v6.leaders(cfg).values()).values()), [2, 3, 3])
        self.assertEqual([len(names(cfg, r)) for r in ('ruler-query-frontend', 'ruler-query-scheduler', 'ruler-querier')],
                         [2, 2, 4])
        self.assertEqual(cfg['ingest'], dict(v6.OFF, enabled=True))
        self.assertEqual(cfg['partition_ring_key'], 'ingester-partitions')

    def test_partition_shards_are_the_ingester_shard_over_three(self):
        cfg = v6.load()
        self.assertEqual(cfg['limits']['ingestion_partitions_tenant_shard_size'], 1)
        self.assertEqual(cfg['limits']['ingest_storage_read_consistency'], 'eventual')
        sizes = collections.Counter()
        for t, limits in cfg['overrides'].items():
            if 'ingestion_tenant_shard_size' in limits:
                self.assertEqual(limits['ingestion_partitions_tenant_shard_size'],
                                 max(1, limits['ingestion_tenant_shard_size'] // 3))
                sizes[min(limits['ingestion_partitions_tenant_shard_size'], 4)] += 1
        self.assertEqual(set(sizes), {2, 4})  # extra small has the default 1, medium small 2, every larger class all


class RealScope(unittest.TestCase):
    """Real mode starts the part of v6 its test deploys; the rest of v6 runs in the simulation only, and a
    configuration that asks for more is refused before any node starts."""

    def test_the_whole_configuration_is_refused_with_what_runs_in_the_simulation_only(self):
        with self.assertRaises(ValueError) as caught:
            supervisor.real_version(v6.load())
        for part in ('ruler-querier', 'chunks-cache', 'gossip', 'consensus node'):
            self.assertIn(part, str(caught.exception))

    def test_the_configuration_real_mode_deploys_is_accepted(self):
        self.assertIs(supervisor.real_version(tiny()), v6)

    def test_start_refuses_a_role_of_the_simulation_only(self):
        with self.assertRaisesRegex(ValueError, 'ruler-querier.*simulation only'):
            v6.start(None, 'ruler-q1', v6.load())


if __name__ == '__main__':
    unittest.main()
