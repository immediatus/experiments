"""Cairn v5 run in the simulation: assembly on gossip, the rollout, and Mimir's documented move of the rings from
Consul to memberlist on a running deployment. Simulation tests (experiment.json).

Run: python3 -m unittest discover -s tests -p test_v5_runs.py
"""
import collections
import hashlib
import json
import unittest

import model_path  # noqa: F401
from cairn.media.ring import ACTIVE
from cairn.rt.sim import World
from cairn.versions import v5
from hashseeds import under_hash_seeds
from test_v5_config import names, small

RINGS = {'collectors/ring': 'ingester', 'distributor': 'distributor', 'store-gateway': 'store-gateway',
         'ruler': 'ruler', 'compactor': 'compactor'}


def hashes(w):
    """Each process's last applied document, by the gauge an operator compares (cortex_runtime_config_hash)."""
    return {m[1]: m[3]['sha256'] for m in w.recorder.metrics if m[2] == 'cortex_runtime_config_hash'}


RUN = '''
import sys
import test_v5_config as t
from cairn.rt.sim import World
from cairn.versions import v5
cfg = t.small(v5.load())
w = World(seed=3)
d = v5.deploy_sim(w, cfg)
w.run(until=240)
print(w.trace_hash(), sum(d[n].stats['ok'] for n in t.names(cfg, 'reader')))
'''


class AssemblyTest(unittest.TestCase):
    def deploy(self, cfg, seed=1):
        w = World(seed=seed)
        d = v5.deploy_sim(w, cfg)
        self.addCleanup(lambda: [w.crash(n) for n in sorted(w.nodes)])
        return w, d

    def test_every_ring_and_every_limit_reads_the_one_overrides_file(self):
        cfg = small(v5.load())
        w, d = self.deploy(cfg)
        w.run(until=90)
        for role in ('ingester', 'distributor', 'querier', 'store-gateway', 'ruler'):
            for name in names(cfg, role):
                p = d.processes[name]
                self.assertIs(d[name].overrides, p.overrides)
                self.assertIsNotNone(p.overrides.runtime_config)
                self.assertEqual(p.gossip.alive(), sorted(n for r in v5.GOSSIP for n in names(cfg, r)))
        for key, role in RINGS.items():  # every ring, whole, in every process's copy of the one store
            for r in v5.GOSSIP:
                for name in names(cfg, r):
                    ring = d.processes[name].gossip.kv[key]['ingesters']
                    self.assertEqual({n for n, i in ring.items() if i['state'] == ACTIVE}, set(names(cfg, role)), (name, key))
        readers = {n for r in (*v5.GOSSIP, 'query-frontend') for n in names(cfg, r)}
        self.assertEqual(set(hashes(w)), readers)
        for name in names(cfg, 'query-scheduler'):  # the jsonnet mounts the file there and does not name it to the process
            self.assertIsNone(d.processes[name].overrides.runtime_config)
            self.assertIsNone(d.processes[name].gossip)
            self.assertEqual(d[name].overrides.get('tenant-0000', 'max_queriers_per_tenant'), 10)
        doc = dict(cfg['overrides'], x={'ingestion_rate': 1})
        d.publish(overrides=doc)
        w.run(until=90 + 90 + 10 + 1)
        want = hashlib.sha256(json.dumps({'overrides': doc}, sort_keys=True).encode()).hexdigest()
        self.assertEqual(hashes(w), dict.fromkeys(readers, want))
        self.assertEqual(w.errors, [])

    def test_processes_start_at_their_own_moments_once_the_data_is_there(self):
        w, d = self.deploy(small(v5.load()))
        w.run(until=40)
        at = [d.processes[n].started for n in d.processes]
        self.assertGreaterEqual(min(at), 5.0)
        self.assertEqual(d['rules-loader'].stats['written'], len(d.cfg['rules']))
        self.assertEqual({len(d[n].syncs[0][2]) > 0 for n in names(d.cfg, 'ruler')}, {True})
        self.assertEqual(len(set(at)), len(at))
        self.assertGreater(max(at) - min(at), 5.0)

    def test_the_first_probe_comes_15_s_after_the_container_starts(self):
        w, d = self.deploy(small(v5.load()))
        seen = {}
        while len(seen) < len(d.processes):
            w.run(until=w.now() + 0.01)
            self.assertLess(w.now(), 120)
            for n, p in d.processes.items():
                if p.ready and n not in seen:
                    seen[n] = (w.now() - p.started) % v5.READY_PERIOD
        for n in names(d.cfg, 'distributor') + names(d.cfg, 'query-frontend') + names(d.cfg, 'ingester'):
            self.assertAlmostEqual(seen[n], v5.READY_DELAY % v5.READY_PERIOD, delta=0.02, msg=n)

    def test_clients_arrive_once_every_pod_is_ready(self):
        w, d = self.deploy(small(v5.load()))
        clients = names(d.cfg, 'writer') + names(d.cfg, 'reader')
        while not all(p.ready for p in d.processes.values()):
            self.assertEqual([n for n in clients if n in d], [])
            w.run(until=w.now() + 0.5)
            self.assertLess(w.now(), 120)
        w.run(until=w.now() + 60)
        self.assertEqual([n for n in clients if n not in d], [])
        self.assertEqual({d[n].stats['retries'] for n in names(d.cfg, 'writer')}, {0})

    def test_an_ingester_that_reaches_no_member_exits_and_is_started_again(self):
        cfg = small(v5.load())
        w, d = self.deploy(cfg)
        others = [n for r in v5.GOSSIP for n in names(cfg, r) if n != 'ing1']
        for o in others:
            w.net.block('ing1', o)
            w.net.block(o, 'ing1')
        w.run(until=60)
        self.assertNotIn('ing1', d)
        self.assertGreater(len([n for _, n, _ in d.exits if n == 'ing1']), 1)
        self.assertEqual({why for _, n, why in d.exits if n == 'ing1'}, {'fast-join reached no member'})

    def test_a_process_that_cannot_register_exits_and_clients_go_only_to_ready_pods(self):
        cfg = v5.on_consul(small(v5.load(), tenants=2))
        w, d = self.deploy(cfg)
        w.restart_policy('consul', None, initial=1e6)
        w.crash('consul')
        w.run(until=40)
        self.assertEqual({why for _, n, why in d.exits if n in ('dist1', 'dist2')}, {'cannot register in the ring'})
        self.assertEqual(d.service('distributor'), [])
        w, d = self.deploy(v5.on_consul(small(v5.load(), tenants=2)))
        w.run(until=120)
        self.assertEqual(d.service('distributor'), ['dist1', 'dist2'])
        self.assertGreater(min(d[n].stats['sent_samples'] for n in names(cfg, 'writer')), 0)
        w.crash('dist1')
        self.assertEqual(d.service('distributor'), ['dist2'])
        w.crash('dist2')  # with nothing behind the Service no connection opens
        before = {n: (d[n].pool.stats['dials'], d[n].stats['retries']) for n in names(cfg, 'writer')}
        w.run(until=w.now() + 9)
        self.assertEqual({n: d[n].pool.stats['dials'] for n in before}, {n: b[0] for n, b in before.items()})
        w.run(until=w.now() + 11)
        self.assertGreater(sum(d[n].stats['retries'] - before[n][1] for n in before), 3)

    def test_v5_sim_deployment_answers_writes_queries_and_rules(self):
        cfg = small(v5.load())
        w, d = self.deploy(cfg)
        w.run(until=660)
        readers = [d[n].stats for n in names(cfg, 'reader')]
        self.assertGreater(min(r['ok'] for r in readers), 8)
        self.assertEqual([r['failed'] for r in readers], [{}] * len(readers))
        for n in names(cfg, 'writer'):
            self.assertEqual(d[n].stats['dropped_samples'], 0)
            self.assertGreater(d[n].stats['sent_samples'], 0)
        late = w.nodes['ing1'].wall() - 120  # two rulers that have not met yet each take a tenant for their own
        owned = [{k[0] for k in d[n].evaluations if k[3] > late} for n in names(cfg, 'ruler')]
        self.assertEqual(sorted(t for o in owned for t in o), sorted(cfg['tenants']))
        last = {}
        for n in names(cfg, 'ruler'):
            for t, _, at, value in d[n].recorded:
                last[t] = max(last.get(t, (0, 0)), (at, value))
        for t, spec in cfg['tenants'].items():  # count() also sees the series churned away in the last 5 minutes
            self.assertGreaterEqual(last[t][1], spec['active_series'])
            self.assertLessEqual(last[t][1], 1.1 * spec['active_series'])
        fresh = (w.nodes['ing1'].wall() - 60) * 1000
        for t in cfg['tenants']:  # its samples go to its own ingesters; others held some while the ring was filling
            size = cfg['overrides'].get(t, cfg['limits'])['ingestion_tenant_shard_size']
            shard = d['dist1'].ring.ring.shuffle_shard(t, size).names()
            heads = {n: d[n].head(t) for n in names(cfg, 'ingester')}
            self.assertEqual([n for n in names(cfg, 'ingester') if heads[n] and heads[n]['max_t'] > fresh], shard)
            self.assertEqual(len(shard), min(size, 6))
        w.end()
        self.assertEqual(w.errors, [])
        self.assertEqual({n[:3] for _, n, _ in d.exits} - {'ing'}, set())  # before the first pod is ready, and then no more
        self.assertLess(max((at for at, _, _ in d.exits), default=0), 60)

    def test_v5_run_is_identical_under_hash_seeds(self):
        out = under_hash_seeds(RUN)
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][1]), 0)


class RolloutTest(unittest.TestCase):
    def test_every_workload_has_at_most_one_pod_away_and_they_roll_side_by_side(self):
        cfg = small(v5.load(), tenants=2)
        w = World(seed=1)
        d = v5.deploy_sim(w, cfg)
        self.addCleanup(lambda: [w.crash(n) for n in sorted(w.nodes)])
        w.run(until=120)
        old = [p.gossip for p in d.processes.values() if p.gossip is not None]
        done = d.rollout([n for r in v5.GOSSIP for n in names(cfg, r)], 'memberlist')
        together = 0
        while not done.is_set():
            w.run(until=w.now() + 1)
            self.assertLess(w.now(), 1000)
            away = collections.Counter(p.role for p in d.processes.values() if not p.ready)
            self.assertLessEqual(max(away.values(), default=0), 1)
            together = max(together, len(away))
        self.assertEqual(together, len(v5.GOSSIP))
        self.assertEqual({g.leaving for g in old}, {True})  # each said that it was going
        self.assertEqual({p.incarnation for p in d.processes.values() if p.role in v5.GOSSIP}, {1})


class MigrationTest(unittest.TestCase):
    """The six steps of Mimir's page "Migrate from Consul to memberlist KV store for hash rings without downtime"."""

    def test_the_documented_steps_move_every_ring_to_gossip(self):
        cfg = v5.on_consul(small(v5.load(), tenants=2))
        w = World(seed=1)
        d = v5.deploy_sim(w, cfg)
        ringed = [n for r in v5.GOSSIP for n in names(cfg, r)]
        w.run(until=120)
        self.assertTrue(all(p.gossip is None for p in d.processes.values()))

        def step(k, settle):
            done = v5.migrate_kv(d, k)
            while not done.is_set():
                w.run(until=w.now() + 5)
                self.assertLess(w.now(), 4000)
            w.run(until=w.now() + settle)

        def settings():
            return {(m.primary, m.mirror_enabled) for n in ringed for m in d.processes[n].clients}

        def whole(store):
            return {key: {n for n, i in store[key]['ingesters'].items() if i['state'] == ACTIVE} if key in store else None
                    for key in RINGS}
        rings = {key: set(names(cfg, role)) for key, role in RINGS.items()}
        step(1, 30)  # a rollout of every component that keeps a ring
        self.assertEqual({d.processes[n].incarnation for n in ringed}, {1})
        self.assertEqual(settings(), {('consul', False)})
        self.assertEqual(whole(d.processes['dist1'].gossip.kv), dict.fromkeys(RINGS))  # nothing is mirrored yet
        step(2, 130)
        self.assertEqual(settings(), {('consul', True)})
        self.assertEqual(whole(d.processes['dist1'].gossip.kv), rings)
        step(3, 110)
        self.assertEqual(settings(), {('memberlist', True)})
        step(4, 110)
        self.assertEqual(settings(), {('memberlist', False)})
        step(5, 60)  # a second rollout, and Consul goes
        self.assertEqual({d.processes[n].incarnation for n in ringed}, {2})
        self.assertFalse(w.nodes['consul'].alive)
        self.assertIn('multi_kv_config', d.document())
        step(6, 110)
        self.assertNotIn('multi_kv_config', d.document())
        for n in ringed:
            self.assertEqual(d.processes[n].clients, [])
            self.assertEqual(whole(d.processes[n].gossip.kv), rings, n)
        self.assertEqual([d[n].stats['failed'] for n in names(cfg, 'reader')], [{}] * 2)
        for n in names(cfg, 'writer'):
            self.assertEqual(d[n].stats['dropped_samples'], 0)
        w.end()
        self.assertEqual(w.errors, [])


if __name__ == '__main__':
    unittest.main()
