"""Tally v3 assembled: v2's deployment plus two query-frontends, two query-schedulers and three results-cache
memcacheds; queriers pull work from the schedulers and readers query the frontends. Simulation only.

Run: python3 -m unittest discover -s tests -p test_v3.py
"""
import json
import os
import unittest

import model_path  # noqa: F401
from hashseeds import under_hash_seeds
from tally import supervisor
from tally.rt.sim import World
from tally.versions import v2, v3

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')
H = 3600 * 1000

RUN = '''
import sys
sys.path.insert(0, %r)
from tally.rt.sim import World
from tally.versions import v3
cfg = v3.load()
w = World(seed=3)
nodes = v3.deploy_sim(w, cfg)
w.run(until=300)
print(w.trace_hash(), sum(n.stats['ok'] for name, n in sorted(nodes.items()) if cfg['nodes'][name]['role'] == 'reader'))
''' % MODEL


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
        self.assertIs(supervisor.VERSIONS[3], v3)

    def test_readers_query_the_frontends(self):
        cfg = v3.load()
        w = World(seed=1)
        nodes = v3.deploy_sim(w, cfg)
        for name in sorted(nodes):  # the World never runs: stopping each node closes coroutines that never started
            self.addCleanup(w.crash, name)
        self.assertEqual(nodes['reader1'].queriers, ['qf1', 'qf2'])
        self.assertEqual(nodes['qf1'].cache.servers, ['results-cache1', 'results-cache2', 'results-cache3'])


class SimTest(unittest.TestCase):
    def test_v3_sim_deployment_answers_through_frontends_and_caches_repeats(self):
        cfg = small(v3.load())
        w = World(seed=1)
        nodes = v3.deploy_sim(w, cfg)
        w.run(until=2 * 3600)
        start, end = 10 * 60 * 1000, H - 1  # older than max-cache-freshness: cachable
        acked = {}
        for key, (n, ts) in nodes['writer1'].acked.items():
            inside = sorted(t for t in ts if start <= t <= end)
            if inside:
                acked[key] = inside
        self.assertTrue(acked)
        selector = {'__name__': 'tally_series'}  # every series, under a cache key the readers do not use
        executed = []
        for q in ('q1', 'q2'):
            def counting(caller, req, inner=nodes[q].query):
                if req['matchers'] == selector:
                    executed.append((req['start'], req['end']))
                return inner(caller, req)
            nodes[q].query = counting
        answers = []
        for _ in range(2):
            async def ask():
                answers.append(await w.nodes['writer1'].rpc('qf1', 'query', {
                    'tenant': 'tenant-0001', 'matchers': selector, 'start': start, 'end': end}, timeout=120.0))
            w.nodes['writer1'].spawn(ask(), 'ask')
            w.run(until=w.now() + 30)
        self.assertEqual(executed, [(start, end)])  # one split through a querier, then the cache
        self.assertEqual(answers[0], answers[1])
        got = {json.dumps(labels, separators=(',', ':')): ts for labels, n, ts in answers[0]['series']}
        self.assertEqual(sorted(got), sorted(acked))
        for key in acked:
            self.assertEqual(got[key], acked[key])  # every acknowledged sample, each once
        readers = [nodes[n].stats for n in ('reader1', 'reader2')]
        self.assertGreater(sum(r['ok'] for r in readers), 0)
        self.assertEqual([r['failed'] for r in readers], [{}, {}])
        w.end()
        self.assertEqual(w.errors, [])

    def test_v3_run_is_identical_under_hash_seeds(self):
        out = under_hash_seeds(RUN)
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][1]), 0)


if __name__ == '__main__':
    unittest.main()
