"""The media faults of Milestone 9 (ruling M9-h): each changes the medium it names, seen from the medium's parties.

Run: python3 -m unittest discover -s tests -p test_m9_faults.py
"""
import unittest

import model_path  # noqa: F401
from tally.rt.sim import World
from tally.scenario.faults import FAULTS, inject
from tally.versions import v6
from test_v6 import small

AT, LONG = 300.0, 600.0


def run(fault, seed=1, until=AT + LONG):
    cfg = small(v6.load())
    w = World(seed=seed)
    d = v6.deploy_sim(w, cfg)
    target = inject(w, d, cfg, fault, AT, LONG)
    w.run(until=until)
    return w, d, cfg, target


def client(w, peers, before=True, warm=0.0):
    """Client spans from components (never from the media servers themselves) to `peers`: ended before the fault, or
    begun during it."""
    lo, hi = (warm, AT) if before else (AT + 5.0, AT + LONG)
    return [s for s in w.recorder.spans if s['kind'] == 'client' and s['attrs'].get('peer') in peers
            and not s['node'].startswith('kafka') and lo <= s['start'] < hi and (not before or s['end'] < AT)]


class FaultTest(unittest.TestCase):
    def test_every_fault_names_its_medium(self):
        self.assertEqual(set(FAULTS), {'bucket', 'cache', 'overrides', 'gossip', 'log', 'cpu'})
        self.assertEqual(FAULTS['cpu'][0], 'ingester')

    def test_the_bucket_answers_slowly_during_the_fault(self):
        w, _, _, target = run('bucket')
        self.assertEqual(target, 'bucket:s3')
        during = client(w, {'s3'}, before=False)
        self.assertTrue(during)
        self.assertTrue(all(s['end'] - s['start'] < 0.4 for s in client(w, {'s3'})))
        self.assertTrue(all(s['end'] - s['start'] >= 0.4 or s['attrs'].get('error') for s in during))

    def test_the_metadata_cache_cannot_be_reached_during_the_fault(self):
        w, _, cfg, _ = run('cache')
        caches = {n for n, node in cfg['nodes'].items() if node['role'] == 'metadata-cache'}
        self.assertFalse(any(s['attrs'].get('error') for s in client(w, caches)))
        during = client(w, caches, before=False)
        self.assertTrue(during)
        self.assertTrue(all(s['attrs'].get('error') for s in during))

    def test_the_cut_tenant_is_refused_during_the_fault(self):
        w, _, _, _ = run('overrides')
        pushes = [s for s in w.recorder.spans if s['kind'] == 'server' and s['name'] == 'push']
        self.assertFalse(any(s['attrs'].get('error') for s in pushes if s['start'] < AT))
        self.assertTrue(any(s['attrs'].get('error') for s in pushes if AT + 15.0 <= s['start'] < AT + LONG))

    def test_zone_c_drops_out_of_the_others_gossip_view(self):
        w, d, cfg, _ = run('gossip', until=AT + LONG / 2)
        zone_c = sorted(n for n, node in cfg['nodes'].items() if node.get('zone') == 'zone-c')
        viewer = d.processes['dist1'].gossip
        self.assertTrue(any(viewer.state_of(n) != 'alive' for n in zone_c))
        self.assertFalse(client(w, set(zone_c), before=False) == [])  # the other calls to zone c still pass

    def test_two_brokers_cannot_be_reached_during_the_fault(self):
        w, _, _, _ = run('log', until=AT + 300.0)
        self.assertFalse(any(s['attrs'].get('error') for s in client(w, {'kafka-1', 'kafka-2'})))
        self.assertTrue(any(s['attrs'].get('error') for s in client(w, {'kafka-1', 'kafka-2'}, before=False)))

    def test_the_hogged_ingester_serves_slower(self):
        w, _, _, _ = run('cpu')
        own = [s for s in w.recorder.spans if s['kind'] == 'server' and s['node'] == 'ingester-zone-a-0'
               and s['name'] == 'ingester_query']

        def mean(lo, hi):
            xs = [s['end'] - s['start'] for s in own if lo <= s['start'] < hi]
            return sum(xs) / len(xs)
        self.assertGreater(mean(AT + 5.0, AT + LONG), 3 * mean(0.0, AT))

    def test_without_a_fault_the_run_is_unchanged(self):
        cfg = small(v6.load())
        a, b = World(seed=1), World(seed=1)
        v6.deploy_sim(a, cfg)
        d = v6.deploy_sim(b, cfg)
        self.assertIsNone(inject(b, d, cfg, 'none', AT, LONG))
        a.run(until=400.0)
        b.run(until=400.0)
        self.assertEqual(a.trace_hash(), b.trace_hash())


if __name__ == '__main__':
    unittest.main()
