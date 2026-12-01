"""Build the stored list latencies from the Kubernetes project's public scalability tests:

    python3 data/fetch_scale.py              -> data/scale_lists.json
    python3 data/fetch_scale.py --check      refetch the stored runs and compare
    python3 data/fetch_scale.py --out PATH   write elsewhere

SIG Scalability runs ClusterLoader2's load test on clusters of 5,000 nodes and publishes every run's measurements in
the public bucket kubernetes-ci-logs. Only the GCE jobs in JOBS list every pod of the cluster during the test; the
EC2 jobs and the 100-node jobs make no such request. For each run of the jobs in JOBS that holds the load test's API
responsiveness summary with cluster-wide pod lists, this script stores the job, the run's id and start date, the number of
nodes, the number of pods the cluster held at its peak, and the 50th, 90th and 99th percentiles and count of the
latency of cluster-wide LIST requests for pods, with the 99th percentile of the flow-control queue wait on the
priority levels of ordinary workloads. No other value is stored. reproduce.py never calls this script.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fetching import get_json as get  # noqa: E402
from fetching import options  # noqa: E402

OUT = os.path.join(HERE, 'scale_lists.json')
LIST = 'https://storage.googleapis.com/storage/v1/b/kubernetes-ci-logs/o'
GET = 'https://storage.googleapis.com/kubernetes-ci-logs/'
JOBS = {'ci-kubernetes-e2e-gce-scale-performance-5000': ('gce', 5000),
        'ci-kubernetes-e2e-gce-scale-performance-5000-experimental': ('gce', 5000)}


def names(prefix: str, delimiter: bool = False) -> list[str]:
    """Every object name under a prefix of the public bucket, or with `delimiter` the next level's prefixes, page by
    page."""
    out, tok = [], None
    while True:
        q = '?prefix=%s&maxResults=1000%s%s' % (urllib.parse.quote(prefix), '&delimiter=/' if delimiter else '&fields=items(name),nextPageToken',
                                              '&pageToken=' + urllib.parse.quote(tok) if tok else '')
        d = get(LIST + q)
        out += d.get('prefixes', []) if delimiter else [i['name'] for i in d.get('items', [])]
        tok = d.get('nextPageToken')
        if not tok:
            return out


def first(run: str, kind: str) -> dict | None:
    """The first JSON artifact of one kind in a run, or None."""
    got = [n for n in names(run + 'artifacts/' + kind) if n.endswith('.json')]
    return get(GET + urllib.parse.quote(sorted(got)[0])) if got else None


def row(job: str, run: str) -> dict | None:
    """One run's cluster-wide pod LIST latency, call count, peak pod count and request wait, or None when the run
    made no such list."""
    resp = first(run, 'APIResponsivenessPrometheus_load_')
    if resp is None:
        return None
    lists = [i for i in resp['dataItems'] if i['labels'].get('Verb') == 'LIST' and i['labels'].get('Resource') == 'pods'
             and i['labels'].get('Scope') == 'cluster' and not i['labels'].get('Subresource')]
    if not lists or int(lists[0]['labels'].get('Count', 0)) == 0:
        return None
    count = first(run, 'GenericPrometheusQuery ObjectCount_load')
    pods = None
    if count:
        pods = [i['data'].get('max') for i in count['dataItems'] if i['labels'].get('resource') == 'pods' and not i['labels'].get('group')]
        pods = pods[0] if pods else None
    wait = first(run, 'GenericPrometheusQuery APFRequestWaitDuration_load')
    waits = [i['data'].get('Perc99', 0) for i in (wait or {}).get('dataItems', [])
             if i['labels'].get('priority_level') in ('workload-low', 'global-default')]
    started = get(GET + urllib.parse.quote(run + 'started.json')) if names(run + 'started.json') else {}
    d = lists[0]['data']
    cloud, nodes = JOBS[job]
    return {'job': job, 'cloud': cloud, 'nodes': nodes, 'run': run.rstrip('/').rsplit('/', 1)[1],
            'started': time.strftime('%Y-%m-%d', time.gmtime(started.get('timestamp', 0))) if started else None,
            'pods': pods, 'count': int(lists[0]['labels'].get('Count', 0)),
            'p50_s': round(d['Perc50'] / 1000, 3), 'p90_s': round(d['Perc90'] / 1000, 3), 'p99_s': round(d['Perc99'] / 1000, 3),
            'workload_wait_p99_s': round(max(waits), 4) if waits else None}


def build(pinned: list[tuple[str, str]] | None = None) -> dict:
    """The rows of every run of the scale-test jobs (or of the `pinned` runs), skipping a run whose artifacts are
    incomplete."""
    rows = []
    runs = pinned or [(job, r) for job in JOBS for r in names('logs/%s/' % job, delimiter=True)]
    for job, run in runs:
        try:
            r = row(job, run)
        except Exception as exc:  # a run whose artifacts are incomplete is skipped, not fatal
            print('skip', run, type(exc).__name__, file=sys.stderr)
            continue
        if r:
            rows.append(r)
            print(r['job'], r['run'], r['p50_s'], file=sys.stderr)
    rows.sort(key=lambda r: (r['job'], r['run']))
    return {'source': GET + 'logs/<job>/<run>/artifacts/', 'jobs': sorted(JOBS), 'runs': rows}


def main(argv: list[str]) -> int:
    """Writes the scale data, or with --check reads the stored runs again and reports whether the rows are identical."""
    opts = options(argv, __doc__, flags=('--check',), values=('--out',))
    out = opts['--out'] or OUT
    if opts['--check']:
        with open(OUT, encoding='utf-8') as f:
            stored = json.load(f)
        pinned = [(r['job'], 'logs/%s/%s/' % (r['job'], r['run'])) for r in stored['runs']]
        fresh = build(pinned)
        same = fresh['runs'] == stored['runs']
        print('identical' if same else 'differs')
        return 0 if same else 1
    data = build()
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write('\n')
    print('wrote %s: %d runs' % (out, len(data['runs'])))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
