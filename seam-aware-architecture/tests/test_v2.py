"""Cairn v2 assembled: v1's deployment plus one compactor and three store-gateways; the queriers read blocks
through the store-gateways and the bucket index. Simulation only: real mode is built for v1 and v6.

Run: python3 -m unittest discover -s tests -p test_v2.py
"""
import json
import os
import unittest

import model_path  # noqa: F401
from cairn import supervisor
from cairn.rt.sim import World
from cairn.versions import v1, v2
from hashseeds import under_hash_seeds

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')
H = 3600 * 1000

RUN = '''
import sys
sys.path.insert(0, %r)
from cairn.rt.sim import World
from cairn.versions import v2
cfg = v2.load()
w = World(seed=3)
nodes = v2.deploy_sim(w, cfg)
w.run(until=300)
print(w.trace_hash(), sum(n.stats['ok'] for name, n in sorted(nodes.items()) if cfg['nodes'][name]['role'] == 'reader'))
''' % MODEL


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
        self.assertIs(supervisor.VERSIONS[2], v2)


class SimTest(unittest.TestCase):
    def test_v2_sim_deployment_answers_old_ranges_through_store_gateways(self):
        cfg = small(v2.load())
        w = World(seed=1)
        nodes = v2.deploy_sim(w, cfg)
        w.run(until=15 * 3600)
        w.end()
        self.assertEqual(w.errors, [])
        compactor = nodes['compactor1']
        self.assertGreater(compactor.stats['jobs'], 0)
        self.assertGreater(compactor.stats['marked'], 0)
        cleanups = [m for m in w.recorder.metrics if m[2] == 'cortex_compactor_block_cleanup_completed_total']
        self.assertGreater(len(cleanups), 1)
        # a range wholly older than now - 13 h: the store path alone answers it
        start, end = 0, 2 * H - 1
        before = dict(nodes['q1'].stats)
        for tenant, writer in (('tenant-0001', 'writer1'), ('tenant-0002', 'writer2')):
            acked = {}
            for key, (n, ts) in nodes[writer].acked.items():
                inside = sorted(t for t in ts if start <= t <= end)
                if inside:
                    acked[key] = inside
            self.assertTrue(acked)
            out = []

            async def ask(tenant=tenant):
                out.append(await w.nodes['writer1'].rpc('q1', 'query', {
                    'tenant': tenant, 'matchers': {}, 'start': start, 'end': end}, timeout=120.0))
            w.nodes['writer1'].spawn(ask(), 'ask')
            w.run(until=w.now() + 30)
            got = {json.dumps(labels, separators=(',', ':')): ts for labels, n, ts in out[0]['series']}
            self.assertEqual(sorted(got), sorted(acked))
            for key in acked:
                self.assertEqual(got[key], acked[key])  # every acknowledged sample, each once
        after = nodes['q1'].stats
        self.assertGreater(after['store_gateway_requests'], before['store_gateway_requests'])
        self.assertEqual(after['ingester_queries'], before['ingester_queries'])  # older than 13 h: no ingester asked

    def test_v2_run_is_identical_under_hash_seeds(self):
        out = under_hash_seeds(RUN)
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][1]), 0)


if __name__ == '__main__':
    unittest.main()
