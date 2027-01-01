"""Cairn v4's configuration: v3's deployment plus Mimir's three block caches (chunks, index, metadata), two rulers
with their own rules bucket, and the rule groups a rules loader writes for each tenant; store-gateways use all three
caches, and queriers and rulers share the metadata cache. Simulation only. Fast: no node runs.

Run: python3 -m unittest discover -s tests -p test_v4_config.py
"""
import unittest

import model_path  # noqa: F401
from cairn import supervisor
from cairn.media.bucketcache import CachingBucket
from cairn.rt.sim import World
from cairn.versions import v3, v4

GiB, MiB = 1024 ** 3, 1024 ** 2

CHUNKS = ['chunks-cache1', 'chunks-cache2', 'chunks-cache3']


INDEX = ['index-cache1', 'index-cache2', 'index-cache3']


METADATA = ['metadata-cache1', 'metadata-cache2', 'metadata-cache3']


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
        self.assertNotIn(4, supervisor.VERSIONS)  # a start() v6 reuses, but no real-mode deployment: the simulation only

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


if __name__ == '__main__':
    unittest.main()
