"""Tally v4 assembled: v3's deployment plus Mimir's three block caches (chunks, index, metadata), two rulers
with their own rules bucket, and a rules loader that writes each tenant's rule groups to that bucket.
Store-gateways use all three caches; queriers and rulers share the metadata cache. Simulation only.

Run: python3 -m unittest discover -s tests -p test_v4.py
"""
import os
import unittest

import model_path  # noqa: F401
from hashseeds import under_hash_seeds
from tally import supervisor
from tally.components.ruler import rule_group_key
from tally.media.bucketcache import CachingBucket
from tally.rt.sim import World
from tally.versions import v3, v4
from test_v3 import small

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')
GiB, MiB = 1024 ** 3, 1024 ** 2
CHUNKS = ['chunks-cache1', 'chunks-cache2', 'chunks-cache3']
INDEX = ['index-cache1', 'index-cache2', 'index-cache3']
METADATA = ['metadata-cache1', 'metadata-cache2', 'metadata-cache3']

RUN = '''
import sys
sys.path.insert(0, %r)
from tally.rt.sim import World
from tally.versions import v4
cfg = v4.load()
w = World(seed=3)
nodes = v4.deploy_sim(w, cfg)
w.run(until=300)
print(w.trace_hash(), sum(n.stats['ok'] for name, n in sorted(nodes.items()) if cfg['nodes'][name]['role'] == 'reader'),
      sum(len(nodes[n].evaluations) for n in ('ruler1', 'ruler2')))
''' % MODEL


class ConfigTest(unittest.TestCase):
    def test_the_v4_configuration_is_v3s_plus_three_cache_clusters_and_two_rulers(self):
        three, four = v3.load(), v4.load()
        self.assertEqual(four['version'], 4)
        self.assertEqual(four['rules_bucket'], 's3-rules')
        added = sorted(set(four['nodes']) - set(three['nodes']))
        self.assertEqual(added, sorted(CHUNKS + INDEX + METADATA + ['ruler1', 'ruler2', 'rules-loader', 's3-rules']))
        self.assertEqual(sorted(set(three['nodes']) - set(four['nodes'])), [])
        for n in CHUNKS:      # memcached: 6 GiB, -I 1m
            self.assertEqual(four['nodes'][n], {'role': 'chunks-cache', 'params': {'memory': 6 * GiB, 'item_size_max': MiB}})
        for n in INDEX:       # memcached-index-queries: 1 GiB, -I 5m
            self.assertEqual(four['nodes'][n], {'role': 'index-cache', 'params': {'memory': GiB, 'item_size_max': 5 * MiB}})
        for n in METADATA:    # memcached-metadata: 512 MiB, -I 1m
            self.assertEqual(four['nodes'][n], {'role': 'metadata-cache', 'params': {'memory': 512 * MiB, 'item_size_max': MiB}})
        self.assertEqual(four['nodes']['s3-rules'], {'role': 'bucket'})
        for name, node in four['nodes'].items():
            if node['role'] == 'store-gateway':
                self.assertEqual(node['params'], {'index_cache': INDEX, 'metadata_cache': METADATA, 'chunks_cache': CHUNKS})
            elif node['role'] == 'querier':
                self.assertEqual(node['params'], dict(three['nodes'][name]['params'], metadata_cache=METADATA))
            elif name in three['nodes']:
                self.assertEqual(node, three['nodes'][name])
        self.assertEqual(sorted(four['rules']), sorted(four['tenants']))
        for tenant, groups in four['rules'].items():
            self.assertEqual(groups, [{'name': 'tally', 'namespace': 'tally', 'interval': 0, 'rules': [
                {'record': 'tenant:tally_series:count', 'matchers': {'__name__': 'tally_series'}}]}])
        self.assertIs(supervisor.VERSIONS[4], v4)

    def test_the_store_gateway_querier_and_ruler_share_the_metadata_cluster(self):
        cfg = v4.load()
        w = World(seed=1)
        nodes = v4.deploy_sim(w, cfg)
        for name in sorted(nodes):  # the World never runs: stopping each node closes coroutines that never started
            self.addCleanup(w.crash, name)
        sg, q, r = nodes['sg1'], nodes['q1'], nodes['ruler1']
        for bucket in (sg.bucket, q.bucket, r.querier.bucket):
            self.assertIsInstance(bucket, CachingBucket)
            self.assertEqual(bucket.bucket_id, '')
        meta = cfg['nodes']['sg1']['params']['metadata_cache']
        clients = [sg.bucket.cfg.find('get', 't/bucket-index.json.gz').cache, q.bucket.cfg.find('get', 't/bucket-index.json.gz').cache,
                   r.querier.bucket.cfg.find('get', 't/bucket-index.json.gz').cache, r.store.cfg.find('get', 'rules/t/a/b').cache]
        for c in clients:
            self.assertEqual(c.servers, meta)
        self.assertEqual(r.store.bucket_id, 'ruler')
        self.assertEqual(sg.index_cache.client.servers, INDEX)
        self.assertEqual(sg.bucket.cfg.find('get_range', 't/B/chunks/000001').cache.servers, CHUNKS)
        self.assertEqual(r.querier.p['store_gateways'], True)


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
