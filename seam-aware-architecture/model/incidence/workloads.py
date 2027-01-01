"""Workloads of a Mimir manifest as rendered by its jsonnet, and the components they run.

The rendered YAML is regular enough for a line parser: documents split on `---`, a top-level `kind:`, the first
`name:` under `metadata:`, the spec's `replicas:`, and container argument items `- -flag=value`. Zones of one
component (`ingester-zone-a`) fold into one logical component, whose copies are the replicas summed. A second path
that runs the same target under another name (`ruler-querier`) stays its own component.
"""
from __future__ import annotations

import re

_ZONE = re.compile(r'-zone-[a-z]$')
_ARG = re.compile(r'^\s+- (-[A-Za-z0-9_.-]+)(?:=(.*))?$')

EVAL_LOCAL = 't.Cfg.Ruler.QueryFrontend.Address == ""'
WRITES_LOCAL = 't.Cfg.rulerLocalWritesEnabled()'
WRITES_REMOTE = 't.Cfg.rulerRemoteWritesEnabled() && t.Cfg.shouldInitRulerStorage()'


def parse_manifest(text: str) -> list[dict]:
    """Every Deployment and StatefulSet of the rendered manifest `text`: kind, name, replicas, target (None without
    one) and flags."""
    out = []
    for doc in re.split(r'^---\s*$', text, flags=re.M):
        kind = re.search(r'^kind: (\S+)', doc, re.M)
        if not kind or kind.group(1) not in ('Deployment', 'StatefulSet'):
            continue
        meta = doc[doc.index('\nmetadata:'):]
        name = re.search(r'^  name: (\S+)', meta, re.M).group(1)
        reps = re.search(r'^  replicas: (\d+)', doc, re.M)
        args = {}
        for line in doc.split('\n'):
            m = _ARG.match(line)
            if m:
                args[m.group(1)] = m.group(2) if m.group(2) is not None else ''
        out.append({'kind': kind.group(1), 'name': name, 'replicas': int(reps.group(1)) if reps else 1,
                    'target': args.get('-target'), 'args': args})
    return out


def logical_components(workloads: list[dict]) -> dict[str, dict]:
    """Components by name from `workloads`: zones folded, replicas summed. Workloads without a target are media, not
    components."""
    comps: dict[str, dict] = {}
    for w in workloads:
        if w['target'] is None:
            continue
        key = _ZONE.sub('', w['name'])
        c = comps.setdefault(key, {'target': w['target'], 'replicas': 0, 'workloads': [], 'args': {}})
        if c['target'] != w['target']:
            raise ValueError(f'{key}: zones run different targets')
        c['replicas'] += w['replicas']
        c['workloads'].append(w['name'])
        c['args'].update(w['args'])
    for c in comps.values():
        c['workloads'].sort()
    return comps


def ruler_conditions(args: dict[str, str], all_target: bool) -> dict[str, bool]:
    """Truth of each condition on the ruler's dependencies, from its flags `args` and their defaults at the pin;
    `all_target` says whether it runs the All target."""
    write_enabled = args.get('-ruler.rule-evaluation-write-enabled', 'true') == 'true'
    distributor = args.get('-ruler.distributor.address', '')
    init_storage = not all_target or any(k.startswith('-ruler-storage.') for k in args)
    return {
        EVAL_LOCAL: args.get('-ruler.query-frontend.address', '') == '',
        WRITES_LOCAL: write_enabled and distributor == '',
        WRITES_REMOTE: write_enabled and distributor != '' and init_storage,
    }
