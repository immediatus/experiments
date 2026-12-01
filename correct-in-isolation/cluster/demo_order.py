"""Part 5 on a real API server: the order of mutating webhooks, set by their configuration names, decides the object.

    K8S_BIN=... python3 cluster/demo_order.py DIR     DIR holds a running control plane (cluster/controlplane.py)

Two idempotent webhooks act on every Pod created in the namespace "order": an injector that adds a sidecar, and a
reader that stamps every container it finds. The API server calls mutating webhook configurations in the order of
their names, and calls a webhook again only if its reinvocation policy is IfNeeded and a later webhook changed the
object. Each case creates one pod and records whether the sidecar ends up stamped, and how many times each webhook
was called. A third pair has an enabler that labels the pod and a reader whose object selector needs that label: a
match link of Proposition 30. The results go to cluster/recorded/order.json, which section T133 reads.
"""
from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webhooks  # noqa: E402
from controlplane import ca_bundle, kubectl, record, server_version  # noqa: E402

NS = 'order'
PORTS = {'inject': 9441, 'stamp': 9442, 'label': 9443}
# Each case: its name, and its webhooks as (configuration name, kind, reinvocation policy, needs the enabled label).
CASES = [
    ('reader first, runs once', [('a-stamp', 'stamp', 'Never', False), ('b-inject', 'inject', 'Never', False)]),
    ('reader first, opted in', [('a-stamp', 'stamp', 'IfNeeded', False), ('b-inject', 'inject', 'Never', False)]),
    ('injector first, runs once', [('a-inject', 'inject', 'Never', False), ('b-stamp', 'stamp', 'Never', False)]),
    ('selected reader first, opted in', [('a-stamp', 'stamp', 'IfNeeded', True), ('b-label', 'label', 'IfNeeded', False)]),
    ('enabler first, reader runs once', [('a-label', 'label', 'Never', False), ('b-stamp', 'stamp', 'Never', True)]),
]


def configuration(name: str, kind: str, reinvocation: str, selected: bool, ca: str) -> dict:
    """A MutatingWebhookConfiguration with one fail-closed webhook on Pod creation in the namespace NS."""
    hook = {'name': '%s.kit.local' % name, 'admissionReviewVersions': ['v1'], 'sideEffects': 'None',
            'failurePolicy': 'Fail', 'reinvocationPolicy': reinvocation, 'timeoutSeconds': 5,
            'clientConfig': {'url': 'https://127.0.0.1:%d/' % PORTS[kind], 'caBundle': ca},
            'rules': [{'apiGroups': [''], 'apiVersions': ['v1'], 'operations': ['CREATE'], 'resources': ['pods']}],
            'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': NS}}}
    if selected:
        hook['objectSelector'] = {'matchLabels': {'enabled': 'true'}}
    return {'apiVersion': 'admissionregistration.k8s.io/v1', 'kind': 'MutatingWebhookConfiguration',
            'metadata': {'name': name}, 'webhooks': [hook]}


def calls_logged(log: str) -> dict:
    """How many times each kind of webhook was called, from the servers' shared log."""
    calls = {}
    with open(log, encoding='utf-8') as f:
        for line in f:
            kind = json.loads(line)['webhook']
            calls[kind] = calls.get(kind, 0) + 1
    return dict(sorted(calls.items()))


def run_case(d: str, i: int, case: str, hooks: list, ca: str, log: str) -> dict:
    """Install one case's webhooks, create one pod, and describe what the server admitted."""
    for name, kind, reinvocation, selected in hooks:
        kubectl(d, 'apply', '-f', '-', stdin=json.dumps(configuration(name, kind, reinvocation, selected, ca)))
    time.sleep(2)
    open(log, 'w', encoding='utf-8').close()
    pod = {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': {'name': 'p%d' % i, 'namespace': NS},
           'spec': {'containers': [{'name': 'app', 'image': 'app:1'}]}}
    admitted = json.loads(kubectl(d, 'create', '-f', '-', '-o', 'json', stdin=json.dumps(pod)))
    stamped = {c['name']: any(e.get('name') == 'STAMPED' for e in c.get('env') or []) for c in admitted['spec']['containers']}
    for name, *_ in hooks:
        kubectl(d, 'delete', 'mutatingwebhookconfiguration', name)
    time.sleep(1)
    return {'case': case, 'order': [h[0] for h in sorted(hooks)], 'reinvocation': {h[0]: h[2] for h in hooks},
            'containers': sorted(stamped), 'stamped': sorted(n for n, s in stamped.items() if s),
            'labels': admitted['metadata'].get('labels', {}), 'calls': calls_logged(log)}


def main(d: str) -> int:
    """Run every case on the control plane in d and record the results."""
    ca, log = ca_bundle(d), os.path.join(d, 'webhook-calls.log')
    servers = [webhooks.start(kind, port, d, log) for kind, port in PORTS.items()]
    time.sleep(1)
    kubectl(d, 'create', 'namespace', NS)
    cases = []
    try:
        for i, (case, hooks) in enumerate(CASES):
            cases.append(run_case(d, i, case, hooks, ca, log))
            print(json.dumps(cases[-1]))
    finally:
        for s in servers:
            s.terminate()
    record('order.json', {'kubernetes': server_version(d), 'cases': cases})
    return 0


if __name__ == '__main__':
    sys.exit(main(os.path.abspath(sys.argv[1])))
