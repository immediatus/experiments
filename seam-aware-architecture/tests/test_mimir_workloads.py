"""Workloads of a rendered Mimir manifest: kind, name, replicas, target and flags; zones folded into components."""
import unittest

import model_path  # noqa: F401
from incidence.workloads import logical_components, parse_manifest, ruler_conditions

MANIFEST = '''---
apiVersion: apps/v1
kind: Deployment
metadata:
  labels:
    name: querier
  name: querier
  namespace: default
spec:
  replicas: 6
  template:
    spec:
      containers:
      - args:
        - -querier.max-concurrent=8
        - -target=querier
        - -common.storage.backend=gcs
        image: grafana/mimir:3.2.7
        name: querier
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: ingester-zone-a
spec:
  replicas: 1
  template:
    spec:
      containers:
      - args:
        - -target=ingester
        - -ingester.ring.store=memberlist
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: ingester-zone-b
spec:
  replicas: 2
  template:
    spec:
      containers:
      - args:
        - -target=ingester
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: memcached-metadata
spec:
  replicas: 3
  template:
    spec:
      containers:
      - args:
        - -m 512
        name: memcached
---
apiVersion: v1
kind: Service
metadata:
  name: querier
'''


class Workloads(unittest.TestCase):
    def setUp(self):
        self.w = {x['name']: x for x in parse_manifest(MANIFEST)}

    def test_deployments_and_statefulsets_only(self):
        self.assertEqual(set(self.w), {'querier', 'ingester-zone-a', 'ingester-zone-b', 'memcached-metadata'})

    def test_flags_replicas_and_target(self):
        q = self.w['querier']
        self.assertEqual((q['kind'], q['replicas'], q['target']), ('Deployment', 6, 'querier'))
        self.assertEqual(q['args']['-querier.max-concurrent'], '8')

    def test_a_workload_without_a_target_has_none(self):
        self.assertIsNone(self.w['memcached-metadata']['target'])

    def test_zones_fold_into_one_component_with_summed_copies(self):
        comps = logical_components(parse_manifest(MANIFEST))
        self.assertEqual(comps['ingester']['replicas'], 3)
        self.assertEqual(comps['ingester']['workloads'], ['ingester-zone-a', 'ingester-zone-b'])
        self.assertNotIn('memcached-metadata', comps)

    def test_a_second_path_with_the_same_target_stays_its_own_component(self):
        text = MANIFEST.replace('name: querier\n  namespace', 'name: ruler-querier\n  namespace', 1)
        comps = logical_components(parse_manifest(text))
        self.assertIn('ruler-querier', comps)
        self.assertEqual(comps['ruler-querier']['target'], 'querier')


class RulerConditions(unittest.TestCase):
    def test_remote_evaluation_and_local_writes(self):
        c = ruler_conditions({'-ruler.query-frontend.address': 'dns:///x:9095'}, all_target=False)
        self.assertEqual(c['t.Cfg.Ruler.QueryFrontend.Address == ""'], False)
        self.assertEqual(c['t.Cfg.rulerLocalWritesEnabled()'], True)
        self.assertEqual(c['t.Cfg.rulerRemoteWritesEnabled() && t.Cfg.shouldInitRulerStorage()'], False)

    def test_writes_disabled_turn_both_write_paths_off(self):
        c = ruler_conditions({'-ruler.rule-evaluation-write-enabled': 'false', '-ruler.distributor.address': 'd:9095'},
                             all_target=False)
        self.assertFalse(c['t.Cfg.rulerLocalWritesEnabled()'])
        self.assertFalse(c['t.Cfg.rulerRemoteWritesEnabled() && t.Cfg.shouldInitRulerStorage()'])


if __name__ == '__main__':
    unittest.main()
