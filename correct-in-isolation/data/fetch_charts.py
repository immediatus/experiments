"""Build the stored census of published Helm charts from Artifact Hub:

    python3 data/fetch_charts.py                 -> data/chart_census.json (the most-starred charts, rendered)
    python3 data/fetch_charts.py --check         refetch the pinned chart versions and compare the stored facts
    python3 data/fetch_charts.py --out PATH      write elsewhere
    python3 data/fetch_charts.py --top N         how many charts to take from the star ranking (default 1000, as stored)
    python3 data/fetch_charts.py --pinned        rebuild the stored census at its pinned chart versions

Artifact Hub (artifacthub.io) indexes published Helm charts with their star counts. This script takes the most
starred charts, downloads each chart archive at its current version, and renders it at its default values with a
pinned Helm (`helm template`, version in HELM_VERSION, found as `helm` on PATH or through $HELM), each chart in a
namespace of its own name. From the rendered objects and the chart's default values it stores derived facts only:

- per admission webhook: mutating or validating, the failure policy (default Fail), whether its rules match Pod
  creation, the namespace and object selectors as rendered, the reinvocation policy (default Never), the timeout
  (default 10 s), whether match conditions are present, and the labels and namespace of the pods that serve it;
- per chart: the HorizontalPodAutoscaler CPU targets found in its default values, the autoscalers it renders at its
  defaults with their targets, and the workloads whose service account may list and watch pods, secrets or
  configmaps across the cluster, by kind.

No template, value text or image is stored. Fetching needs Helm and PyYAML; reproduce.py never calls this script
and needs neither. Charts that fail to render at defaults (most need a required value) are recorded as such.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor

try:
    import yaml  # fetch time only; the tests import this module for its pins without it
except ImportError:
    yaml = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', 'model')]
from census import admits_pod_create  # noqa: E402
from fetching import get_bytes, get_json, options  # noqa: E402

OUT = os.path.join(HERE, 'chart_census.json')
API = 'https://artifacthub.io/api/v1'
HELM_VERSION = 'v3.16.4'
KUBE_VERSION = '1.31.0'
API_VERSIONS = ('autoscaling.k8s.io/v1', 'monitoring.coreos.com/v1', 'admissionregistration.k8s.io/v1',
                'policy/v1', 'networking.k8s.io/v1', 'cert-manager.io/v1')
LISTED = ('pods', 'secrets', 'configmaps')


def get(url: str, binary: bool = False):
    """The body at url, as bytes or parsed JSON, with the retries of data/fetching.py."""
    return get_bytes(url) if binary else get_json(url)


def ranking(top: int) -> list[dict]:
    """The `top` most-starred Helm charts on Artifact Hub, each repository and name once, in star order."""
    seen, out, offset = set(), [], 0
    while len(out) < top:
        page = get(f'{API}/packages/search?kind=0&sort=stars&limit=60&offset={offset}')['packages']
        if not page:
            break
        for p in page:
            key = (p['repository']['name'], p['name'])
            if key not in seen:
                seen.add(key)
                out.append({'repo': key[0], 'name': key[1], 'stars': p.get('stars', 0)})
        offset += 60
    return out[:top]


def pod_labels(workload: dict) -> dict:
    """The labels a workload gives its pods (its pod template's labels)."""
    return (((workload.get('spec') or {}).get('template') or {}).get('metadata') or {}).get('labels') or {}


def find_hpa_targets(values, path=()) -> list[float]:
    """Every CPU utilization target a chart's values set for an autoscaler, wherever in the values it sits."""
    out = []
    if isinstance(values, dict):
        for k, v in values.items():
            if isinstance(k, str) and k.lower() in ('targetcpuutilizationpercentage', 'targetcpu') and \
                    isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append(float(v))
            else:
                out += find_hpa_targets(v, path + (k,))
    elif isinstance(values, list):
        for v in values:
            out += find_hpa_targets(v, path)
    return out


def facts(objs: list[dict], ns: str, values) -> dict:
    """What one rendered chart installs: its admission webhooks with the labels of the pods serving them, the CPU
    targets of its autoscalers, its listers and whether it manages webhook configurations."""
    services = {o['metadata']['name']: o for o in objs if o.get('kind') == 'Service'}
    workloads = [o for o in objs if o.get('kind') in ('Deployment', 'StatefulSet', 'DaemonSet')]
    hooks = []
    for o in objs:
        kind = o.get('kind')
        if kind not in ('MutatingWebhookConfiguration', 'ValidatingWebhookConfiguration'):
            continue
        for w in o.get('webhooks') or []:
            svc = (w.get('clientConfig') or {}).get('service') or {}
            backend = []
            s = services.get(svc.get('name'))
            if s is not None:
                sel = (s.get('spec') or {}).get('selector') or {}
                if sel:
                    backend = sorted({json.dumps(pod_labels(x), sort_keys=True) for x in workloads
                                      if all(pod_labels(x).get(k) == v for k, v in sel.items())})
            hooks.append({
                'type': 'mutating' if kind.startswith('Mutating') else 'validating',
                'failure_policy': w.get('failurePolicy') or 'Fail',
                'pods': admits_pod_create(w.get('rules')),
                'namespace_selector': w.get('namespaceSelector') or {},
                'object_selector': w.get('objectSelector') or {},
                'reinvocation': w.get('reinvocationPolicy') or 'Never',
                'timeout': w.get('timeoutSeconds') or 10,
                'match_conditions': bool(w.get('matchConditions')),
                'service': bool(svc),
                'backend_namespace': svc.get('namespace') or ns,
                'backend_labels': [json.loads(b) for b in backend],
                'config_name': o['metadata']['name'],
                'name': w.get('name', ''),
            })
    # cluster-wide list/watch on high-cardinality resources, through ClusterRoleBindings to service accounts
    roles, admins = {}, {}
    for o in objs:
        if o.get('kind') == 'ClusterRole':
            got, admin = set(), set()
            for r in o.get('rules') or []:
                verbs = set(r.get('verbs') or [])
                if {'create', 'update', 'patch', '*'} & verbs:
                    for res in r.get('resources') or []:
                        if res in ('mutatingwebhookconfigurations', '*'):
                            admin.add('mutating')
                        if res in ('validatingwebhookconfigurations', '*'):
                            admin.add('validating')
                if ({'list', '*'} & verbs) and ({'watch', '*'} & verbs) and ('' in (r.get('apiGroups') or []) or
                                                                           '*' in (r.get('apiGroups') or [])):
                    for res in r.get('resources') or []:
                        if res == '*':
                            got.update(LISTED)
                        elif res in LISTED:
                            got.add(res)
            roles[o['metadata']['name']] = got
            admins[o['metadata']['name']] = admin
    accounts, managers = {}, {}
    for o in objs:
        if o.get('kind') == 'ClusterRoleBinding':
            ref = (o.get('roleRef') or {}).get('name')
            for s in o.get('subjects') or []:
                if s.get('kind') == 'ServiceAccount':
                    accounts.setdefault(s.get('name'), set()).update(roles.get(ref, set()))
                    managers.setdefault(s.get('name'), set()).update(admins.get(ref, set()))
    listers, managed = [], set()
    for x in workloads:
        spec = ((x.get('spec') or {}).get('template') or {}).get('spec') or {}
        sa = spec.get('serviceAccountName') or spec.get('serviceAccount') or 'default'
        got = accounts.get(sa, set())
        if got:
            listers.append({'kind': x['kind'], 'resources': sorted(got)})
        managed |= managers.get(sa, set())
    return {'webhooks': hooks, 'hpa_cpu_targets': sorted(find_hpa_targets(values)), 'listers': listers,
            'manages_webhooks': sorted(managed), 'autoscalers': autoscalers(objs)}


def autoscalers(objs: list[dict]) -> list[dict]:
    """The autoscalers a chart renders at its defaults: each HorizontalPodAutoscaler with its target and whether it reads
    CPU, and each VerticalPodAutoscaler with its target, update mode and whether it controls CPU."""
    out = []
    for o in objs:
        spec = o.get('spec') or {}
        if o.get('kind') == 'HorizontalPodAutoscaler':
            metrics = spec.get('metrics') or []
            cpu = any(((m.get('resource') or {}).get('name') == 'cpu') for m in metrics) or \
                'targetCPUUtilizationPercentage' in spec
            out.append({'kind': 'HorizontalPodAutoscaler', 'target': (spec.get('scaleTargetRef') or {}).get('name', ''), 'cpu': cpu})
        elif o.get('kind') == 'VerticalPodAutoscaler':
            policies = (spec.get('resourcePolicy') or {}).get('containerPolicies') or []
            controlled = [r for p in policies for r in (p.get('controlledResources') or ['cpu', 'memory'])] or ['cpu', 'memory']
            out.append({'kind': 'VerticalPodAutoscaler', 'target': (spec.get('targetRef') or {}).get('name', ''),
                        'mode': (spec.get('updatePolicy') or {}).get('updateMode', 'Auto'), 'cpu': 'cpu' in controlled})
    return sorted(out, key=lambda a: (a['kind'], a['target']))


def render(entry: dict, helm: str, work: str) -> dict:
    """Pulls one chart at its pinned (or latest) version, renders it at its defaults in a namespace of its own name
    and returns its entry with the facts of `facts`."""
    detail = get(f"{API}/packages/helm/{entry['repo']}/{entry['name']}" +
                 (f"/{entry['version']}" if entry.get('version') else ''))
    entry = dict(entry, version=detail['version'])
    url = detail['content_url']
    if url.startswith('oci://'):
        ref, _, tag = url.rpartition(':')
        pulled = tempfile.mkdtemp(dir=work)
        q = subprocess.run([helm, 'pull', ref, '--version', tag, '--destination', pulled], capture_output=True,
                           text=True, timeout=180)
        if q.returncode != 0:
            raise RuntimeError('oci pull failed')
        with open(os.path.join(pulled, os.listdir(pulled)[0]), 'rb') as f:
            tgz = f.read()
        shutil.rmtree(pulled, ignore_errors=True)
    else:
        tgz = get(url, binary=True)
    entry['sha256'] = hashlib.sha256(tgz).hexdigest()
    d = tempfile.mkdtemp(dir=work)
    try:
        with tarfile.open(fileobj=io.BytesIO(tgz)) as t:
            t.extractall(d, filter='data')
        top = [os.path.join(d, x) for x in os.listdir(d)]
        chart = next(p for p in top if os.path.isfile(os.path.join(p, 'Chart.yaml')))
        with open(os.path.join(chart, 'values.yaml'), encoding='utf-8') if os.path.exists(os.path.join(chart, 'values.yaml')) \
                else io.StringIO('{}') as f:
            values = yaml.safe_load(f) or {}
        ns = entry['name'][:63]
        cmd = [helm, 'template', 'census', chart, '--namespace', ns, '--kube-version', KUBE_VERSION]
        for a in API_VERSIONS:
            cmd += ['--api-versions', a]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if p.returncode != 0:
            return dict(entry, rendered=False, **facts([], ns, values))
        objs = [o for o in yaml.safe_load_all(p.stdout) if isinstance(o, dict) and o.get('kind')]
        for o in list(objs):
            if o.get('kind', '').endswith('List'):
                objs += [i for i in o.get('items') or [] if isinstance(i, dict)]
        return dict(entry, rendered=True, **facts(objs, ns, values))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def build(top: int, pinned: list[dict] | None = None) -> dict:
    """The census: the charts of `pinned`, or the `top` charts of the ranking, each rendered in parallel; a chart
    that fails to render is recorded with its error."""
    if yaml is None:
        sys.exit('needs PyYAML to read rendered charts: pip install pyyaml')
    helm = os.environ.get('HELM') or shutil.which('helm')
    if not helm:
        sys.exit('needs helm ' + HELM_VERSION + ' on PATH or in $HELM')
    version = subprocess.run([helm, 'version', '--short'], capture_output=True, text=True).stdout.strip()
    entries = pinned if pinned is not None else ranking(top)
    work = tempfile.mkdtemp()
    charts = []
    try:
        def one(e):
            try:
                return render(e, helm, work)
            except Exception as exc:  # recorded, not fatal: an archive gone or malformed
                return dict(e, rendered=False, error=type(exc).__name__, webhooks=[], hpa_cpu_targets=[],
                            listers=[], manages_webhooks=[], autoscalers=[])
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i, c in enumerate(pool.map(one, entries)):
                charts.append(c)
                print(f'{i + 1}/{len(entries)} {c["repo"]}/{c["name"]}', file=sys.stderr)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {'source': 'Artifact Hub, ' + API + ', Helm charts sorted by stars', 'helm': version,
            'kube_version': KUBE_VERSION, 'api_versions': list(API_VERSIONS), 'charts': charts}


def key(c: dict) -> str:
    """Everything `--check` compares for one chart, as a canonical string."""
    return json.dumps({k: c.get(k) for k in ('repo', 'name', 'version', 'rendered', 'webhooks', 'hpa_cpu_targets',
                                             'listers', 'manages_webhooks', 'autoscalers')}, sort_keys=True)


def key_of(c: dict) -> tuple:
    """A chart's repository and name, the order the census is stored in."""
    return c['repo'], c['name']


def main(argv: list[str]) -> int:
    """Writes the census, or with --check renders the stored charts again at their pinned versions and reports
    whether every chart's facts are identical."""
    opts = options(argv, __doc__, flags=('--check', '--pinned'), values=('--out', '--top'))
    out, top = opts['--out'] or OUT, int(opts['--top'] or 1000)
    if opts['--check']:
        with open(OUT, encoding='utf-8') as f:
            stored = json.load(f)
        pinned = [{k: c[k] for k in ('repo', 'name', 'stars', 'version')} for c in stored['charts'] if c.get('version')]
        fresh = build(len(pinned), pinned)
        a = sorted(key(c) for c in stored['charts'] if c.get('version'))
        b = sorted(key(c) for c in fresh['charts'])
        same = sum(1 for x, y in zip(a, b) if x == y)
        print(f'{same} of {len(a)} charts agree')
        return 0 if same == len(a) else 1
    if opts['--pinned']:
        with open(OUT, encoding='utf-8') as f:
            stored = json.load(f)
        pinned = [{k: c[k] for k in ('repo', 'name', 'stars', 'version')} for c in stored['charts'] if c.get('version')]
        fresh = {key_of(c): c for c in build(len(pinned), pinned)['charts']}
        data = dict(stored, charts=[fresh.get(key_of(c), c) if c.get('version') else c for c in stored['charts']])
        with open(out, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=1, sort_keys=True)
            f.write('\n')
        print(f'rebuilt {out} at the pinned versions: {len(data["charts"])} charts')
        return 0
    data = build(top)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write('\n')
    print(f'wrote {out}: {len(data["charts"])} charts')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
