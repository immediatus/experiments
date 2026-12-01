"""Part 3 on a real API server: a watch delayed past the history ends in 410 Gone and becomes a list, and above a
count of informers the lists keep themselves going after the trigger has passed.

    K8S_BIN=... python3 cluster/demo_storm.py DIR N [N ...] [--out NAME]

DIR holds a control plane started with a small concurrency limit, the watch cache off for configmaps and a short
etcd compaction interval, so overload protection, a short history and the client's re-list rule are Kubernetes's own:

    python3 cluster/controlplane.py up DIR --max-requests-inflight=4 --max-mutating-requests-inflight=2 \\
        --watch-cache-sizes=configmaps#0 --etcd-compaction-interval=15s

For each N, N informers, each a service account on the priority level an ordinary workload gets, list the configmaps
of one namespace and watch them from the list's resource version. Each re-watches from the last event when a watch
times out (after 20 to 40 seconds) and lists again when the server answers 410 Gone. A refused request (429) waits
with the client library's backoff, from 0.8 seconds doubling to 30. A writer changes one configmap five times a
second, so resource versions move and old ones are compacted away. After a warm-up the API server is restarted, which
drops every watch at once, and the script counts the lists, the 410s and the 429s in each minute after the restart,
and the refusals each client met before each 410.

The informers' own first lists are a trigger too, so a count above the threshold is already storming when the restart
comes; what separates the regimes is whether lists persist in the late minutes. The machine's processor is shared by
the server, etcd and every client, so list times grow under load: the run shows the mechanism and its two regimes, not
the threshold's value. Most 410s arrive in the middle of a watch, when etcd drops a watch that has fallen behind the
compacted history, not as answers to a re-watch the queue delayed, so the run reaches Part 3's sustained re-listing by
a sibling of the path its propositions derive. The results go to cluster/recorded/storm.json (or NAME), which section
T134 reads.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import random
import re
import ssl
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import controlplane  # noqa: E402
from controlplane import kubectl, record, server_version  # noqa: E402

NS = 'storm'
OBJECTS, PAYLOAD = 6000, 4000
WARMUP, OBSERVE = 120, 600
BACKOFF_START, BACKOFF_CAP = 0.8, 30.0
RV = re.compile(rb'"resourceVersion":"(\d+)"')


class Log:
    """Timestamped events from every informer: ('list', None), ('list-seconds', duration), ('410', None),
    ('429', None) and ('refusals-before-410', count)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events = []

    def add(self, kind: str, value=None) -> None:
        """Records one event with the time it happened."""
        with self.lock:
            self.events.append((time.time(), kind, value))


class Informer(threading.Thread):
    """One client that lists, then watches from the list's resource version, re-watching on timeout and listing again
    on 410, with the client library's exponential backoff after a refusal or an error."""

    def __init__(self, ctx: ssl.SSLContext, token: str, log: Log, stop: threading.Event, rng: random.Random):
        super().__init__(daemon=True)
        self.ctx, self.token, self.log, self.stop, self.rng = ctx, token, log, stop, rng
        self.rv, self.delay, self.refusals = None, BACKOFF_START, 0

    def request(self, path: str, timeout: float):
        """Opens a GET on the API server with this informer's token."""
        conn = http.client.HTTPSConnection('127.0.0.1', controlplane.PORT, context=self.ctx, timeout=timeout)
        conn.request('GET', path, headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/json'})
        return conn, conn.getresponse()

    def backoff(self) -> None:
        """Waits the client's jittered exponential backoff and doubles it up to the cap."""
        time.sleep(self.delay * (1 + self.rng.random()))
        self.delay = min(self.delay * 2, BACKOFF_CAP)

    def refused(self) -> None:
        """Records a 429 refusal and backs off."""
        self.log.add('429')
        self.refusals += 1
        self.backoff()

    def gone(self) -> None:
        """Records a 410 and the refusals before it, and forgets the resource version, so the next request lists
        again."""
        self.log.add('410')
        self.log.add('refusals-before-410', self.refusals)
        self.refusals, self.rv = 0, None

    def list_once(self) -> None:
        """List the namespace and keep its resource version; only the head of the body is parsed."""
        self.log.add('list')
        started = time.time()
        conn, resp = self.request('/api/v1/namespaces/%s/configmaps' % NS, 120)
        body = resp.read()
        conn.close()
        self.log.add('list-seconds', time.time() - started)
        found = RV.search(body[:400]) if resp.status == 200 else None
        if resp.status == 429:
            self.refused()
        elif not found:
            self.backoff()
        else:
            self.rv, self.delay = found.group(1).decode(), BACKOFF_START

    def watch_once(self) -> None:
        """Watch from the current resource version until the watch times out, ends in 410, or is refused."""
        timeout = self.rng.randint(20, 40)
        conn, resp = self.request('/api/v1/namespaces/%s/configmaps?watch=1&resourceVersion=%s&timeoutSeconds=%d'
                                  % (NS, self.rv, timeout), timeout + 30)
        if resp.status != 200:
            resp.read()
            conn.close()
            if resp.status == 429:
                self.refused()
            elif resp.status == 410:
                self.gone()
            else:
                self.backoff()
            return
        self.delay, self.refusals = BACKOFF_START, 0
        for line in resp:
            event = json.loads(line)
            if event.get('type') == 'ERROR':
                if event.get('object', {}).get('code') == 410:
                    self.gone()
                break
            self.rv = event['object']['metadata']['resourceVersion']
        conn.close()

    def run(self) -> None:
        """Lists, then watches, until stopped, backing off after a refusal or an error."""
        while not self.stop.is_set():
            try:
                if self.rv is None:
                    self.list_once()
                else:
                    self.watch_once()
            except (OSError, http.client.HTTPException, json.JSONDecodeError):
                self.backoff()


def writer(d: str, stop: threading.Event) -> None:
    """Patch one configmap five times a second as the cluster administrator, so resource versions keep moving."""
    ctx = ssl.create_default_context(cafile=os.path.join(d, 'ca.crt'))
    ctx.load_cert_chain(os.path.join(d, 'admin.crt'), os.path.join(d, 'admin.key'))
    n = 0
    while not stop.is_set():
        n += 1
        try:
            conn = http.client.HTTPSConnection('127.0.0.1', controlplane.PORT, context=ctx, timeout=10)
            conn.request('PATCH', '/api/v1/namespaces/%s/configmaps/clock' % NS, body=json.dumps({'data': {'tick': str(n)}}),
                         headers={'Content-Type': 'application/merge-patch+json'})
            conn.getresponse().read()
            conn.close()
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(0.2)


def setup(d: str) -> str:
    """Create the namespace, the informers' service account and role, and the objects, unless they exist; a token."""
    if NS not in kubectl(d, 'get', 'namespaces', '-o', 'name'):
        kubectl(d, 'create', 'namespace', NS)
        kubectl(d, 'create', 'serviceaccount', 'informer', '-n', NS)
        kubectl(d, 'create', 'role', 'reader', '-n', NS, '--verb=list,watch', '--resource=configmaps')
        kubectl(d, 'create', 'rolebinding', 'reader', '-n', NS, '--role=reader', '--serviceaccount=%s:informer' % NS)
        items = [{'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'obj-%d' % i, 'namespace': NS},
                  'data': {'x': base64.b64encode(os.urandom(PAYLOAD * 3 // 4)).decode()}} for i in range(OBJECTS)]
        items.append({'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'clock', 'namespace': NS}, 'data': {'tick': '0'}})
        kubectl(d, 'create', '-f', '-', stdin=json.dumps({'apiVersion': 'v1', 'kind': 'List', 'items': items}))
    return kubectl(d, 'create', 'token', 'informer', '-n', NS, '--duration=24h').strip()


def summarize(log: Log, t0: float, n: int) -> dict:
    """Per-minute counts after the restart at t0, the minute before it, list times and refusals before each 410."""
    minutes = OBSERVE // 60
    counts = {k: [0] * minutes for k in ('list', '410', '429')}
    before = {k: 0 for k in counts}
    for t, kind, _ in log.events:
        if kind not in counts:
            continue
        if t < t0:
            before[kind] += t >= t0 - 60
        elif int((t - t0) // 60) < minutes:
            counts[kind][int((t - t0) // 60)] += 1
    seconds = sorted(v for t, k, v in log.events if k == 'list-seconds' and t >= t0)
    runs = sorted(v for t, k, v in log.events if k == 'refusals-before-410' and t >= t0)
    return {'informers': n, 'last_minute_before': before, 'per_minute_after': counts,
            'median_list_seconds_after': round(seconds[len(seconds) // 2], 3) if seconds else None,
            'refusals_before_each_410_after': {'count': len(runs), 'min': runs[0] if runs else None,
                                               'median': runs[len(runs) // 2] if runs else None,
                                               'share_at_least_4': round(sum(1 for x in runs if x >= 4) / len(runs), 3) if runs else None}}


def run(d: str, n: int, token: str, seed: int) -> dict:
    """Start n informers over the warm-up, restart the API server, watch for OBSERVE seconds, and summarize."""
    ctx = ssl.create_default_context(cafile=os.path.join(d, 'ca.crt'))
    log, stop = Log(), threading.Event()
    threading.Thread(target=writer, args=(d, stop), daemon=True).start()
    rng = random.Random(seed)
    for _ in range(n):
        Informer(ctx, token, log, stop, random.Random(rng.random())).start()
        time.sleep(WARMUP / n / 2)
    time.sleep(WARMUP / 2)
    t0 = time.time()
    controlplane.restart_apiserver(d)
    time.sleep(OBSERVE)
    stop.set()
    return summarize(log, t0, n)


def main(argv: list[str]) -> int:
    """Run the storm for each count of informers and record the results."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('dir')
    parser.add_argument('informers', type=int, nargs='+')
    parser.add_argument('--out', default='storm.json')
    args = parser.parse_args(argv)
    d = os.path.abspath(args.dir)
    token = setup(d)
    runs = []
    for i, n in enumerate(args.informers):
        runs.append(run(d, n, token, seed=i + 1))
        print(json.dumps(runs[-1]), flush=True)
    with open(os.path.join(d, 'apiserver.args'), encoding='utf-8') as f:
        flags = [a for a in json.load(f) if a.startswith(('--max', '--watch-cache', '--etcd-compaction'))]
    record(args.out, {'kubernetes': server_version(d), 'server_flags': flags, 'objects': OBJECTS, 'payload_bytes': PAYLOAD,
                      'warmup_seconds': WARMUP, 'observe_seconds': OBSERVE, 'runs': runs})
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
