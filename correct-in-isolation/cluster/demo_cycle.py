"""Part 4 on a real API server and ReplicaSet controller: a start-time cycle strands what every pair recovers.

    K8S_BIN=... python3 cluster/demo_cycle.py DIR     DIR holds a running control plane (cluster/controlplane.py)

Two "injector" charts each run a fail-closed mutating webhook on Pod creation that matches every namespace but its
own and the system namespace, as the four unselective injectors of the census do; in the last case one also matches
its own namespace, a webhook that matches its own pods. A plain application needs neither by design. Each webhook's
server is a local process that this script runs only while its deployment has a Running pod, so the webhook is
available exactly when a pod serving it is. Each case installs some of the three, lets them start, then deletes every
pod at once, the loss of every replica that a node replacement, a restore or a rebuilt node pool causes, and watches
the ReplicaSet controller recreate them for a fixed time. It records the Running pods of each deployment and the
creations the API server refused. The results go to cluster/recorded/cycle.json, which section T132 reads.

A restart of nodes that keep their pods does not reach admission at all: the kubelet restarts existing pods without
creating new ones. The cycle binds only when pods must be created again.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webhooks  # noqa: E402
from controlplane import ca_bundle, kubectl, record, server_version  # noqa: E402

INJECTORS = {'inj-a': 9451, 'inj-b': 9452}
WATCH = 90
# Each case: its name, its members, the namespaces injector b also excludes, and whether injector a matches its own pods.
CASES = [('application alone', ('app',), (), False), ('application with injector a', ('app', 'inj-a'), (), False),
         ('application with injector b', ('app', 'inj-b'), (), False), ('the two injectors', ('inj-a', 'inj-b'), (), False),
         ('all three', ('app', 'inj-a', 'inj-b'), (), False),
         ('all three, injector b excludes injector a', ('app', 'inj-a', 'inj-b'), ('inj-a',), False),
         ('injector a matching its own pods', ('inj-a',), (), True)]


def pods(d: str, ns: str) -> list[dict]:
    """The pods of a namespace, or none if it cannot be read."""
    return json.loads(kubectl(d, 'get', 'pods', '-n', ns, '-o', 'json', check=False) or '{"items": []}')['items']


def running(d: str, ns: str, exclude: frozenset = frozenset()) -> int:
    """Running pods of a namespace that are not being deleted, leaving out the pods whose uids are in exclude."""
    return sum(1 for p in pods(d, ns) if p.get('status', {}).get('phase') == 'Running'
               and not p['metadata'].get('deletionTimestamp') and p['metadata']['uid'] not in exclude)


class Supervisor(threading.Thread):
    """Runs each injector's webhook server while its deployment has a Running pod. lose() stops every server at once,
    as losing the pods that serve a webhook does, and from then on only a pod created after the loss brings it back."""

    def __init__(self, d: str, names: list[str]):
        super().__init__(daemon=True)
        self.d, self.names, self.servers, self.lost = d, names, {}, frozenset()
        self.lock, self.done = threading.Lock(), threading.Event()

    def lose(self, uids) -> None:
        """Stops every webhook server at once and remembers the pods lost, as losing every serving pod does."""
        with self.lock:
            self.lost = frozenset(uids)
            for ns in list(self.servers):
                self._stop(ns)

    def _stop(self, ns: str) -> None:
        """Stops one namespace's webhook server, if it runs."""
        server = self.servers.pop(ns, None)
        if server:
            server.terminate()
            server.wait()

    def run(self) -> None:
        """Every half second, starts a namespace's server when its deployment has a running pod and stops it when it
        has none."""
        while not self.done.is_set():
            for ns in self.names:
                with self.lock:
                    up = running(self.d, ns, self.lost) > 0
                    if up and ns not in self.servers:
                        self.servers[ns] = webhooks.start('allow', INJECTORS[ns], self.d)
                    elif not up and ns in self.servers:
                        self._stop(ns)
            time.sleep(0.5)
        with self.lock:
            for ns in list(self.servers):
                self._stop(ns)


def configuration(ns: str, ca: str, exclude: set) -> dict:
    """A fail-closed mutating webhook on Pod creation, served for the chart in ns, matching every namespace not excluded."""
    return {'apiVersion': 'admissionregistration.k8s.io/v1', 'kind': 'MutatingWebhookConfiguration',
            'metadata': {'name': ns}, 'webhooks': [{
                'name': '%s.kit.local' % ns, 'admissionReviewVersions': ['v1'], 'sideEffects': 'None', 'failurePolicy': 'Fail',
                'timeoutSeconds': 2, 'clientConfig': {'url': 'https://127.0.0.1:%d/' % INJECTORS[ns], 'caBundle': ca},
                'rules': [{'apiGroups': [''], 'apiVersions': ['v1'], 'operations': ['CREATE'], 'resources': ['pods']}],
                'namespaceSelector': {'matchExpressions': [{'key': 'kubernetes.io/metadata.name', 'operator': 'NotIn',
                                                            'values': sorted(exclude)}]}}]}


def refusals(d: str, members) -> tuple[dict, list]:
    """Pod creations the API server refused, by namespace, and the reasons it gave, from the ReplicaSets' events."""
    counts, reasons = {}, set()
    for e in json.loads(kubectl(d, 'get', 'events', '-A', '-o', 'json'))['items']:
        ns = e['metadata']['namespace']
        if e.get('reason') == 'FailedCreate' and ns in members:
            counts[ns] = counts.get(ns, 0) + e.get('count', 1)
            msg = e.get('message', '')
            reasons.add('webhook unreachable' if 'failed calling webhook' in msg else msg[:80])
    return dict(sorted(counts.items())), sorted(reasons)


def run_case(d: str, ca: str, members, extra_exclusion=(), self_match: bool = False) -> dict:
    """Install the members, lose every pod at once, watch for WATCH seconds, and clean up."""
    names = [m for m in members if m in INJECTORS]
    for ns in members:
        kubectl(d, 'create', 'namespace', ns)
        kubectl(d, 'create', 'deployment', 'server' if ns in INJECTORS else 'web', '-n', ns, '--image=x:1', '--replicas=2')
    supervisor = Supervisor(d, names)
    supervisor.start()
    end = time.time() + 60
    while time.time() < end and not all(running(d, ns) == 2 for ns in members):
        time.sleep(1)
    before = {ns: running(d, ns) for ns in members}
    for ns in names:
        exclude = {'kube-system'} if self_match else {ns, 'kube-system'}
        if ns == 'inj-b':
            exclude |= set(extra_exclusion)
        kubectl(d, 'apply', '-f', '-', stdin=json.dumps(configuration(ns, ca, exclude)))
    time.sleep(3)
    supervisor.lose([p['metadata']['uid'] for ns in members for p in pods(d, ns)])
    for ns in members:
        kubectl(d, 'delete', 'pods', '--all', '-n', ns, '--grace-period=0', '--force', '--wait=false', check=False)
    time.sleep(WATCH)
    after = {ns: running(d, ns) for ns in members}
    counts, reasons = refusals(d, members)
    supervisor.done.set()
    supervisor.join()
    for ns in names:
        kubectl(d, 'delete', 'mutatingwebhookconfiguration', ns, check=False)
    for ns in members:
        kubectl(d, 'delete', 'namespace', ns, '--wait=true', '--timeout=120s', check=False)
    return {'members': list(members), 'extra_exclusion': list(extra_exclusion), 'self_match': self_match,
            'running_before': before, 'running_after': after, 'refused_creations': counts, 'refusal_reasons': reasons}


def main(d: str) -> int:
    """Run every case on the control plane in d and record the results."""
    ca = ca_bundle(d)
    cases = []
    for name, members, extra, own in CASES:
        cases.append(dict(case=name, **run_case(d, ca, members, extra, own)))
        print(json.dumps(cases[-1]))
    record('cycle.json', {'kubernetes': server_version(d), 'watch_seconds': WATCH, 'cases': cases})
    return 0


if __name__ == '__main__':
    sys.exit(main(os.path.abspath(sys.argv[1])))
