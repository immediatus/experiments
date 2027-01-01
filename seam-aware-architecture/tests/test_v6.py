"""Cairn v6 assembled: v5 with ingest storage. Writes go through the log, ingesters in three zones consume it, strong
reads wait for offsets, and rules are evaluated through the ruler query path. Simulation, and one start in real mode.

Run: python3 -m unittest discover -s tests -p test_v6.py
"""
import collections
import copy
import os
import sys
import tempfile
import time
import unittest

import model_path  # noqa: F401
from cairn import supervisor
from cairn.rt.api import RpcError
from cairn.rt.real import RealCluster
from cairn.rt.sim import World
from cairn.versions import role_names, v5, v6
from hashseeds import under_hash_seeds
from incidence.score import small_topology

HERE = os.path.dirname(os.path.abspath(__file__))
ZONES = {'zone-a', 'zone-b', 'zone-c'}


def small(cfg, tenants=4):
    """Fewer tenants and replicas of the stateless roles; every ingester and broker stays, so the partitions do."""
    return small_topology(cfg, tenants)


names = role_names


def counter(w, metric, **labels):
    return sum(m[4] for m in w.recorder.metrics
               if m[2] == metric and all(m[3].get(k) == v for k, v in labels.items()))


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


class AssemblyTest(unittest.TestCase):
    def deploy(self, cfg, seed=1):
        w = World(seed=seed)
        d = v6.deploy_sim(w, cfg)
        self.addCleanup(lambda: [w.crash(n) for n in sorted(w.nodes)])
        return w, d

    def test_v6_sim_deployment_writes_reads_strongly_and_evaluates_rules(self):
        cfg = small(v6.load())
        strong = sorted(cfg['tenants'])[0]
        cfg['overrides'].setdefault(strong, {})['ingest_storage_read_consistency'] = 'strong'
        dependent = sorted(cfg['tenants'])[1]
        cfg['rules'][dependent].append({'name': 'chain', 'namespace': 'tally', 'interval': 0, 'rules': [
            {'record': 'tally:a', 'matchers': {'__name__': 'tally_series'}},
            {'record': 'tally:b', 'matchers': {'__name__': 'tally:a'}}]})
        w, d = self.deploy(cfg)
        w.run(until=660)
        readers = {d[n].tenant: d[n].stats for n in names(cfg, 'reader')}
        self.assertGreater(min(r['ok'] for r in readers.values()), 8)
        self.assertEqual([r['failed'] for r in readers.values()], [{}] * len(readers))
        for n in names(cfg, 'writer'):
            self.assertEqual(d[n].stats['dropped_samples'], 0)
            self.assertGreater(d[n].stats['sent_samples'], 0)
        ring = d[names(cfg, 'distributor')[0]].partitions.ring()
        self.assertEqual(ring.active_partition_ids(), [0, 1, 2, 3])
        self.assertEqual({p: {cfg['nodes'][o]['zone'] for o in ring.owners(p)} for p in range(4)},
                         {p: ZONES for p in range(4)})
        self.assertEqual(d[names(cfg, 'query-frontend')[0]].offsets.partitions.ring().partition_ids(), [])  # the jsonnet's frontends join no gossip
        self.assertGreater(counter(w, 'cortex_ingest_storage_strong_consistency_requests_total', with_offset=False), 0)
        self.assertEqual(counter(w, 'cortex_ingest_storage_strong_consistency_failures_total'), 0)
        # blocks are cut after 2 h, so here only the wiring shows; test_ingester_ingest.ZoneC has the behaviour
        self.assertEqual([n for n in names(cfg, 'ingester') if not d[n].ship], ['ingester-zone-c-%d' % k for k in range(4)])
        last = {}
        for n in names(cfg, 'ruler'):
            for t, record, at, value in d[n].recorded:
                if record == 'tenant:tally_series:count':
                    last[t] = max(last.get(t, (0, 0)), (at, value))
        for t, spec in cfg['tenants'].items():
            self.assertGreaterEqual(last[t][1], spec['active_series'])
            self.assertLessEqual(last[t][1], 1.1 * spec['active_series'])
        chained = [r for n in names(cfg, 'ruler') for r in d[n].recorded if r[0] == dependent and r[1] == 'tally:b']
        self.assertTrue(chained)
        by_node = collections.Counter(m[1] for m in w.recorder.metrics if m[2] == 'cortex_query_frontend_queries_total')
        self.assertTrue(all(by_node[n] > 0 for n in names(cfg, 'ruler-query-frontend')), by_node)  # rules go remote
        strong_at = {m[1] for m in w.recorder.metrics
                     if m[2] == 'cortex_ingest_storage_strong_consistency_requests_total' and m[1].startswith('ruler-qf')}
        self.assertTrue(strong_at)  # the chained group reads strongly
        self.assertEqual({d[n].consumer.commit_interval for n in names(cfg, 'ingester')}, {5.0})
        self.assertEqual({d[n].p['remote_timeout'] for n in names(cfg, 'distributor')}, {5.0})
        self.assertGreater(min(p.started for p in d.processes.values() if p.role == 'ingester'), 5.0)
        w.end()
        self.assertEqual(w.errors, [])

    def test_a_30_minute_run_drops_no_sample(self):
        cfg = v6.load()
        began = time.monotonic()
        w, d = self.deploy(cfg)
        w.run(until=1800)
        took = time.monotonic() - began
        dropped = {n: d[n].stats['dropped_samples'] for n in names(cfg, 'writer')}
        self.assertEqual(set(dropped.values()), {0}, dropped)
        self.assertGreater(min(d[n].stats['sent_samples'] for n in names(cfg, 'writer')), 0)
        w.end()
        self.assertEqual(w.errors, [])
        print('\nv6 30-minute run: %.0f s' % took, file=sys.stderr)

    def test_v6_run_is_identical_under_hash_seeds(self):
        out = under_hash_seeds(RUN)
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][1]), 0)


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


class RealTest(unittest.TestCase):
    def test_a_small_v6_writes_and_reads_strongly_in_real_mode(self):
        cfg = tiny()
        with tempfile.TemporaryDirectory(prefix='cairn-v6-') as base:
            cluster = RealCluster(base, seed=1)
            for name in sorted(cfg['nodes'], key=lambda n: (v6.ORDER.index(cfg['nodes'][n]['role']), n)):
                rt = cluster.node(name, cfg['nodes'][name].get('zone', 'z0'))

                async def main(rt=rt, name=name):
                    v6.start(rt, name, cfg)
                cluster.spawn(rt, main(), 'main')
            client = cluster.node('client')
            labels = [['__name__', 'm'], ['instance', 'i0'], ['pod', 'tally-bcdfg']]
            out = []

            async def go():
                now = int(client.wall() * 1000)
                for _ in range(200):  # until the partitions are ACTIVE and the distributor has seen them
                    try:
                        await client.rpc('dist1', 'push', {'tenant': 't1', 'series': [
                            {'labels': labels, 'n': 1, 't': now}]}, 5.0)
                        break
                    except RpcError:
                        await client.sleep(0.2)
                out.append(await client.rpc('q1', 'query', {'tenant': 't1', 'matchers': {}, 'start': now - 1000,
                                                            'end': now + 1000, 'consistency': 'strong'}, 25.0))
            cluster.spawn(client, go(), 'client')
            give_up = time.monotonic() + 60
            while not out and time.monotonic() < give_up:
                cluster.run(0.5)
            cluster.end()
            errors = list(cluster.errors)
            cluster.close()
            self.assertEqual(errors, [])
            self.assertEqual([s[0] for s in out[0]['series']], [labels])


RUN = '''
import test_v6 as t
from cairn.rt.sim import World
from cairn.versions import v6
cfg = t.small(v6.load())
w = World(seed=3)
d = v6.deploy_sim(w, cfg)
w.run(until=240)
print(w.trace_hash(), sum(d[n].stats['ok'] for n in t.names(cfg, 'reader')))
'''


if __name__ == '__main__':
    unittest.main()
