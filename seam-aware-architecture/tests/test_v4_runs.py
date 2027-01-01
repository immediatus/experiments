"""Cairn v4 run in the simulation: the deployment answers queries and the rulers record each tenant's rules, and a run
is identical under two hash seeds. Simulation tests (experiment.json).

Run: python3 -m unittest discover -s tests -p test_v4_runs.py
"""
import os
import unittest

import model_path  # noqa: F401
from cairn.components.ruler import rule_group_key
from cairn.rt.sim import World
from cairn.versions import v4
from hashseeds import under_hash_seeds
from test_v3_config import small
from test_v4_config import METADATA

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')


RUN = '''
import sys
sys.path.insert(0, %r)
from cairn.rt.sim import World
from cairn.versions import v4
cfg = v4.load()
w = World(seed=3)
nodes = v4.deploy_sim(w, cfg)
w.run(until=300)
print(w.trace_hash(), sum(n.stats['ok'] for name, n in sorted(nodes.items()) if cfg['nodes'][name]['role'] == 'reader'),
      sum(len(nodes[n].evaluations) for n in ('ruler1', 'ruler2')))
''' % MODEL


class SimTest(unittest.TestCase):
    def test_v4_sim_deployment_answers_and_records_rules(self):
        cfg = small(v4.load())
        w = World(seed=1)
        nodes = v4.deploy_sim(w, cfg)
        w.run(until=1800)
        readers = [nodes[n].stats for n in ('reader1', 'reader2')]
        self.assertGreater(sum(r['ok'] for r in readers), 0)
        self.assertEqual([r['failed'] for r in readers], [{}, {}])
        rulers = [nodes['ruler1'], nodes['ruler2']]
        owned = [{k[:3] for k in r.evaluations} for r in rulers]
        self.assertEqual(owned[0] | owned[1], {(t, 'tally', 'tally') for t in cfg['tenants']})
        self.assertEqual(owned[0] & owned[1], set())
        recorded = {(t, rec) for r in rulers for t, rec, _, _ in r.recorded}
        self.assertEqual(recorded, {(t, 'tenant:tally_series:count') for t in cfg['tenants']})
        counts = [c for r in rulers for t, _, _, c in r.recorded if t == 'tenant-0001']
        self.assertEqual(counts[-1], 40)  # every series of the small workload, each with a sample in the window
        cached = set().union(*(nodes[n].items for n in METADATA))
        for t in cfg['tenants']:  # the rulers' rule store reads through the metadata cluster
            self.assertIn('ruler:content:' + rule_group_key(t, 'tally', 'tally'), cached)
        w.end()
        self.assertEqual(w.errors, [])

    def test_v4_run_is_identical_under_hash_seeds(self):
        out = under_hash_seeds(RUN)
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][1]), 0)


if __name__ == '__main__':
    unittest.main()
