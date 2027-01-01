"""Cairn v3 run in the simulation: queriers pull work from the schedulers, the frontends answer through the results
cache, and a run is identical under two hash seeds. Simulation tests (experiment.json).

Run: python3 -m unittest discover -s tests -p test_v3_runs.py
"""
import json
import os
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World
from cairn.versions import v3
from hashseeds import under_hash_seeds
from test_v3_config import small

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')


H = 3600 * 1000


RUN = '''
import sys
sys.path.insert(0, %r)
from cairn.rt.sim import World
from cairn.versions import v3
cfg = v3.load()
w = World(seed=3)
nodes = v3.deploy_sim(w, cfg)
w.run(until=300)
print(w.trace_hash(), sum(n.stats['ok'] for name, n in sorted(nodes.items()) if cfg['nodes'][name]['role'] == 'reader'))
''' % MODEL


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
