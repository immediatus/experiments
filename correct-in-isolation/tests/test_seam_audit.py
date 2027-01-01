"""Checks the seam audit command, which reads a cluster's objects as `kubectl get ... -o json` prints them, and a
description of what objects do not record, and runs the five whole-system tests of Part 6.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'audit'), os.path.join(HERE, '..', 'model')]

import tempfile
import unittest

import seam_audit as sa


def _example(name):
    """One of the example inputs shipped with the tool, so the README's example is the one tested."""
    with open(os.path.join(HERE, '..', 'audit', name), encoding='utf-8') as f:
        return json.load(f)


CLUSTER = _example('example-cluster.json')
DESCRIPTION = _example('example-description.json')


class Audit(unittest.TestCase):
    """Signal; assumption finds the cycle; order counts the passes; state and time; fail open breaks the cycle;
    malformed input is reported; description missing a field is reported; command line."""

    def setUp(self):
        """The audit of the shipped example cluster and description."""
        self.report = sa.audit(CLUSTER, DESCRIPTION)

    def test_signal(self):
        sig = self.report['signal']
        self.assertEqual(len(sig), 1)
        self.assertEqual(sig[0]['workload'], 'app/Deployment/web')
        self.assertTrue(sig[0]['shared_metric'])
        self.assertAlmostEqual(sig[0]['ratio'], 1.581, places=3)

    def test_assumption_finds_the_cycle(self):
        a = self.report['assumption']
        self.assertEqual(a['cycles'], [['consul', 'kyverno']])
        self.assertAlmostEqual(a['ratio'], 1.0, places=6)
        self.assertIn('app', a['stranded'])

    def test_order_counts_the_passes(self):
        o = self.report['order']
        self.assertEqual(o['sequence'], ['signer', 'consul-inject', 'digest', 'sidecar'])
        self.assertEqual(o['passes'], 3)
        self.assertAlmostEqual(o['ratio'], 1.5)

    def test_state_and_time(self):
        self.assertAlmostEqual(self.report['state']['ratio'], 2000 * 100.0 / 100.0 / 750.0)
        self.assertAlmostEqual(self.report['time']['ratio'], 4.0)

    def test_fail_open_breaks_the_cycle(self):
        cluster = json.loads(json.dumps(CLUSTER))
        for item in cluster['items']:
            if item['metadata']['name'] == 'kyverno-resource-validating':
                item['webhooks'][0]['failurePolicy'] = 'Ignore'
        self.assertEqual(sa.audit(cluster, DESCRIPTION)['assumption']['cycles'], [])

    def test_every_resource_and_subresource_admits_pods(self):
        """A rule on resources */* (every resource and subresource) admits pod creation as a rule on pods does, so the
        cycle stays."""
        cluster = json.loads(json.dumps(CLUSTER))
        for item in cluster['items']:
            if item['metadata']['name'] == 'kyverno-resource-validating':
                item['webhooks'][0]['rules'][0]['resources'] = ['*/*']
        self.assertEqual(sa.audit(cluster, DESCRIPTION)['assumption']['cycles'], [['consul', 'kyverno']])

    def test_malformed_input_is_reported(self):
        bad = {'kind': 'List', 'items': [{'kind': 'HorizontalPodAutoscaler', 'metadata': {'name': 'web'}, 'spec': {}}]}
        with self.assertRaises(sa.InputError) as ctx:
            sa.audit(bad, {})
        self.assertIn('HorizontalPodAutoscaler web', str(ctx.exception))
        self.assertIn('scaleTargetRef', str(ctx.exception))

    def test_description_missing_a_field_is_reported(self):
        with self.assertRaises(sa.InputError) as ctx:
            sa.audit(CLUSTER, {'informers': [{'count': 10}], 'capacity': 100.0})
        self.assertIn('list_cost', str(ctx.exception))

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            c, s = os.path.join(d, 'c.json'), os.path.join(d, 'd.json')
            for path, doc in ((c, CLUSTER), (s, DESCRIPTION)):
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump(doc, f)
            out = subprocess.run([sys.executable, os.path.join(HERE, '..', 'audit', 'seam_audit.py'), c, '--description', s],
                                 capture_output=True, text=True, check=True).stdout
        self.assertIn('assumption', out)
        self.assertIn('binds', out)


if __name__ == '__main__':
    unittest.main()
