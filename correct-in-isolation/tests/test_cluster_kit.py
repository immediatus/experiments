"""Checks the cluster kit's webhooks, which the API-server demonstrations of Parts 4 and 5 call: each patch is
idempotent, the injector adds one sidecar, the reader stamps every container it is shown, and the enabler adds the
label the selected reader needs. It also checks that the stored runs of the demonstrations say what the posts quote.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'cluster')]

import unittest

from webhooks import patch, review


def apply(pod, ops):
    """A minimal JSON patch for the operations these webhooks emit: add at a path, with '-' appending."""
    pod = json.loads(json.dumps(pod))
    for op in ops:
        parts = op['path'].strip('/').split('/')
        target = pod
        for p in parts[:-1]:
            target = target[int(p)] if isinstance(target, list) else target[p]
        last = parts[-1]
        if last == '-':
            target.append(op['value'])
        elif isinstance(target, list):
            target.insert(int(last), op['value'])
        else:
            target[last] = op['value']
    return pod


POD = {'metadata': {'name': 'p'}, 'spec': {'containers': [{'name': 'app', 'image': 'app:1'}]}}


class Patches(unittest.TestCase):
    def test_every_webhook_is_idempotent(self):
        for kind in ('inject', 'stamp', 'label', 'allow'):
            once = apply(POD, patch(kind, POD))
            self.assertEqual(patch(kind, once), [], kind)

    def test_the_reader_stamps_only_what_it_is_shown(self):
        stamped_first = apply(POD, patch('stamp', POD))
        both = apply(stamped_first, patch('inject', stamped_first))
        env = {c['name']: [e['name'] for e in c.get('env') or []] for c in both['spec']['containers']}
        self.assertEqual(env, {'app': ['STAMPED'], 'sidecar': []})
        again = apply(both, patch('stamp', both))
        self.assertTrue(all(c.get('env') for c in again['spec']['containers']))

    def test_the_enabler_adds_the_label(self):
        self.assertEqual(apply(POD, patch('label', POD))['metadata']['labels'], {'enabled': 'true'})

    def test_the_review_wraps_the_patch(self):
        body = {'request': {'uid': 'u', 'object': POD}}
        out = review('inject', body)['response']
        self.assertTrue(out['allowed'])
        self.assertEqual(out['patchType'], 'JSONPatch')


class StoredRuns(unittest.TestCase):
    """The demonstrations' stored results, as the posts quote them."""

    def load(self, name):
        with open(os.path.join(HERE, '..', 'cluster', 'recorded', name), encoding='utf-8') as f:
            return json.load(f)

    def test_order_run_matches_propositions_28_and_30(self):
        cases = {c['case']: c for c in self.load('order.json')['cases']}
        self.assertEqual(cases['reader first, runs once']['stamped'], ['app'])
        self.assertEqual(cases['reader first, opted in']['stamped'], ['app', 'sidecar'])
        self.assertEqual(cases['injector first, runs once']['stamped'], ['app', 'sidecar'])
        self.assertEqual(cases['selected reader first, opted in']['stamped'], [])
        self.assertEqual(cases['enabler first, reader runs once']['stamped'], ['app'])

    def test_cycle_run_matches_proposition_23(self):
        cases = {c['case']: c for c in self.load('cycle.json')['cases']}
        for name in ('application alone', 'application with injector a', 'application with injector b',
                     'all three, injector b excludes injector a'):
            self.assertTrue(all(v == 2 for v in cases[name]['running_after'].values()), name)
        for name in ('the two injectors', 'all three', 'injector a matching its own pods'):
            self.assertTrue(all(v == 0 for v in cases[name]['running_after'].values()), name)

    def test_storm_runs_match_part_3(self):
        runs = {r['informers']: r for r in self.load('storm.json')['runs']}
        for n, r in runs.items():
            self.assertEqual(sum(r['per_minute_after']['410']), sum(r['per_minute_after']['list']) - (r['per_minute_after']['list'][0] - r['per_minute_after']['410'][0]), n)
        late = {n: sum(r['per_minute_after']['list'][-5:]) / 5 / n for n, r in runs.items()}
        self.assertLess(late[50], 0.2)
        self.assertGreater(late[300], 0.5)
        control = self.load('storm-control.json')['runs'][0]
        self.assertEqual(control['informers'], 300)
        self.assertEqual(sum(control['per_minute_after']['list']), 0)


if __name__ == '__main__':
    unittest.main()
