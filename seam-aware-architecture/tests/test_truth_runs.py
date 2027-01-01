"""The ground truth of v6's media: who touches which medium, from the calls the world records and from the tap
the media modules write for what no call shows (ring keys held in memberlist, the runtime-config file).

Run: python3 -m unittest discover -s tests -p test_truth_runs.py
"""
import unittest
from unittest import mock

import model_path  # noqa: F401
from cairn.rt.record import Recorder
from cairn.rt.sim import World
from cairn.versions import v6
from incidence.truth import incidences, truth
from test_v6_config import small


def run(seed, until, tenants=4):
    cfg = small(v6.load(), tenants=tenants)
    w = World(seed=seed)
    v6.deploy_sim(w, cfg)
    w.run(until=until)
    return w, cfg


class TruthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        w, cfg = run(1, 600)
        cls.roles = {n: node['role'] for n, node in cfg['nodes'].items()}
        cls.present = set(cls.roles.values())
        cls.t = truth(incidences(w.recorder.calls, w.recorder.touches, cls.roles), cls.roles)

    def parties(self, medium):
        return set(self.t[medium]['parties'])

    def test_every_v6_medium_has_its_documented_parties(self):
        self.assertEqual(self.parties('gossip:memberlist'), set(v6.GOSSIP) & self.present)
        readers = (set(v6.MIMIR) - {'query-scheduler', 'ruler-query-scheduler'}) & self.present
        self.assertEqual(self.parties('overrides:/etc/mimir/runtime.json'), readers)
        topic = self.t['topic:ingest']['parties']
        self.assertLessEqual({'distributor', 'ingester', 'ruler'}, set(topic))
        self.assertIn('write', topic['distributor']['roles'])
        self.assertIn('read', topic['ingester']['roles'])
        part = self.t['ring:ingester-partitions']['parties']
        self.assertIn('write', part['ingester']['roles'])
        self.assertIn('read', part['distributor']['roles'])
        sg = self.t['ring:store-gateway']['parties']
        self.assertIn('write', sg['store-gateway']['roles'])
        self.assertIn('read', sg['querier']['roles'])
        self.assertEqual(self.parties('queue:ruler-query-scheduler'), {'ruler-querier', 'ruler-query-frontend'})

    def test_copies_count_the_processes_that_touched(self):
        n = sum(1 for r in self.roles.values() if r == 'ingester')
        self.assertEqual(self.t['ring:ingester-partitions']['parties']['ingester']['copies'], n)

    def test_actors_and_media_servers_are_not_parties(self):
        every = set().union(*(set(m['parties']) for m in self.t.values()))
        self.assertFalse(every & {'writer', 'reader', 'rules-loader', 'log-broker', 'bucket'})
        self.assertFalse(any(r.endswith('-cache') for r in every))


class DigestTest(unittest.TestCase):
    def test_the_tap_does_not_change_the_digest(self):
        """The same run with the tap and with the tap switched off hashes the same, and only the first has touches.
        (Before the schedulers' runtime-config fix, the run with the tap matched the hash frozen without it.)"""
        w, _ = run(3, 120, tenants=2)
        with mock.patch.object(Recorder, 'touch', lambda self, node, medium, role: None):
            off, _ = run(3, 120, tenants=2)
        self.assertEqual(w.trace_hash(), off.trace_hash())
        self.assertTrue(w.recorder.touches)
        self.assertFalse(off.recorder.touches)


if __name__ == '__main__':
    unittest.main()
