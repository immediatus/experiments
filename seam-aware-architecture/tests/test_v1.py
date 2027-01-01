"""Cairn v1 assembled: one configuration file, deployed into simulation or as real processes.

The configuration names every node with its role and parameters (spec Section 2.3: six ingesters, two of
every other component, the consensus store, the bucket), plus the workload: tenants, writers, readers.
In simulation every node is a host of one World; in real mode the supervisor starts one OS process per
node on loopback ports and writes the address book they share.

Run: python3 -m unittest discover -s tests -p test_v1.py
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

import model_path  # noqa: F401
from cairn.rt.api import RpcError
from cairn.rt.real import RealCluster
from cairn.rt.sim import World
from cairn.versions import v1
from hashseeds import under_hash_seeds

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')
ENTRY = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'realmode', 'supervise.py')

RUN = '''
import sys
sys.path.insert(0, %r)
from cairn.rt.sim import World
from cairn.versions import v1
cfg = v1.load()
w = World(seed=3)
nodes = v1.deploy_sim(w, cfg)
w.run(until=300)
print(w.trace_hash(), sum(n.stats['ok'] for name, n in sorted(nodes.items()) if cfg['nodes'][name]['role'] == 'reader'))
''' % MODEL


class ConfigTest(unittest.TestCase):
    def test_the_v1_configuration_names_spec_2_3s_deployment(self):
        cfg = v1.load()
        roles = {}
        for name, node in cfg['nodes'].items():
            roles.setdefault(node['role'], []).append(name)
        self.assertEqual(len(roles['ingester']), 6)
        for role in ('distributor', 'querier', 'writer', 'reader'):
            self.assertEqual(len(roles[role]), 2, role)
        self.assertEqual(len(roles['consensus']), 1)
        self.assertEqual(len(roles['bucket']), 1)

    def test_an_unknown_role_or_parameter_is_refused(self):
        cfg = v1.load()
        cfg['nodes']['x'] = {'role': 'oracle'}
        with self.assertRaisesRegex(ValueError, 'unknown role'):
            v1.deploy_sim(World(seed=1), cfg)
        cfg = v1.load()
        cfg['nodes']['ing1']['params'] = {'no_such': 1}
        w = World(seed=1)
        with self.assertRaises(TypeError):
            v1.deploy_sim(w, cfg)
        w.run(until=1)  # the nodes started before the refusal run their first step


class SimTest(unittest.TestCase):
    def test_v1_sim_deployment_accepts_writes_and_answers_queries_end_to_end(self):
        cfg = v1.load()
        w = World(seed=1)
        nodes = v1.deploy_sim(w, cfg)
        w.run(until=600)
        w.end()
        self.assertEqual(w.errors, [])
        for name, node in cfg['nodes'].items():
            if node['role'] == 'writer':
                self.assertGreater(nodes[name].stats['sent_samples'], 0)
                self.assertEqual(nodes[name].stats['dropped_samples'], 0)
            if node['role'] == 'reader':
                self.assertGreater(nodes[name].stats['ok'], 5)
                self.assertGreater(nodes[name].stats['samples'][-1], 0)
        held = [name for name, node in cfg['nodes'].items() if node['role'] == 'ingester' and nodes[name].tsdbs]
        self.assertEqual(len(held), 6)  # every ingester holds some tenant's series

    def test_a_killed_node_is_restarted_by_its_kubelet_and_the_map_follows(self):
        cfg = v1.load()
        w = World(seed=1)
        nodes = v1.deploy_sim(w, cfg)
        w.run(until=60)
        old = nodes['ing1']
        w.crash('ing1')
        w.run(until=69.9)
        self.assertIs(nodes['ing1'], old)
        w.run(until=75)
        self.assertIsNot(nodes['ing1'], old)
        self.assertEqual(nodes['ing1'].state, 'running')

    def test_v1_run_is_identical_under_hash_seeds(self):
        out = under_hash_seeds(RUN)
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][1]), 0)


class RealTest(unittest.TestCase):
    def test_v1_real_deployment_starts_from_one_config_file_and_serves_a_write_and_a_read(self):
        cfg = v1.load()
        cfg['nodes'] = {name: node for name, node in cfg['nodes'].items() if node['role'] not in ('writer', 'reader')}
        cfg['nodes']['consul'].setdefault('params', {})['election_timeout'] = 0.5
        with tempfile.TemporaryDirectory(prefix='cairn-v1-') as base:
            path = os.path.join(base, 'v1.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(cfg, f)
            sup = subprocess.Popen([sys.executable, ENTRY, path, os.path.join(base, 'run')],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                ready = os.path.join(base, 'run', '_ready', 'ALL')
                deadline = time.monotonic() + 30
                while not os.path.exists(ready):
                    self.assertIsNone(sup.poll(), sup.stderr.read() if sup.poll() is not None else '')
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.1)
                with open(os.path.join(base, 'run', 'addresses.json'), encoding='utf-8') as f:
                    book = {k: tuple(v) for k, v in json.load(f).items()}
                self.assertEqual(len({port for _, port in book.values()}), len(cfg['nodes']))
                pids = sorted(os.listdir(os.path.join(base, 'run', '_pids')))
                self.assertEqual(pids, sorted(cfg['nodes']))  # one process per node
                cluster = RealCluster(os.path.join(base, 'client'), seed=1)
                cluster.addresses.update(book)
                client = cluster.node('client')
                labels = [['__name__', 'm'], ['instance', 'i0'], ['pod', 'tally-bcdfg']]
                out = []

                async def go():
                    now = int(client.wall() * 1000)
                    for _ in range(100):  # until the distributor has seen every ingester join
                        try:
                            await client.rpc('dist1', 'push', {'tenant': 't1', 'series': [{'labels': labels, 'n': 1, 't': now}]}, 5.0)
                            break
                        except RpcError:
                            await client.sleep(0.2)
                    for _ in range(100):
                        try:
                            out.append(await client.rpc('q2', 'query', {'tenant': 't1', 'matchers': {}, 'start': now - 1000, 'end': now + 1000}, 5.0))
                            break
                        except RpcError:
                            await client.sleep(0.2)
                cluster.spawn(client, go(), 'client')
                give_up = time.monotonic() + 25
                while not out and time.monotonic() < give_up:
                    cluster.run(0.5)
                cluster.end()
                self.assertEqual(cluster.errors, [])
                self.assertEqual(out[0]['series'][0][2], [out[0]['series'][0][2][0]])
                self.assertEqual(out[0]['series'][0][0], labels)
                cluster.close()
            finally:
                sup.send_signal(signal.SIGTERM)
                try:
                    sup.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    sup.kill()
                    sup.wait()
                sup.stdout.close()
                sup.stderr.close()
            self.assertEqual(sup.returncode, 0)


if __name__ == '__main__':
    unittest.main()
