"""Mimir 3.2.7's realised incidence and its drawings, from the four stored files.

`realise(path)` reads the module graph, the workloads, the role table and the diagram transcription through
`path(name)` (see datafiles.path) and returns every intermediate the T1 section prints: the logical components,
their module closures (the ruler's following its own flags), the typed incidence, the rows dropped, the media with
their arity, and the comparison with the drawings.

Shared parameters:
- `closures`: each component's module closure
- `dropped`: the role-table rows dropped because their connecting flag is absent (`incidence`)
"""
from __future__ import annotations

import json
from typing import Callable

from incidence.compare import by_medium, compare
from incidence.incidence import incidence
from incidence.modules import closure
from incidence.workloads import logical_components, ruler_conditions


def _load(path: Callable[[str], str], name: str) -> dict:
    with open(path(name), encoding='utf-8') as f:
        return json.load(f)


def realise(path: Callable[[str], str]) -> dict:
    """Mimir 3.2.7 realised from the pinned files, each read through `path` (file name -> its path). Keys:
    components, closures, incidence, dropped, media, compare, orphaned, starved."""
    mods = _load(path, 'mimir_modules.json')
    comps = logical_components(_load(path, 'mimir_workloads.json')['workloads'])
    closures = {}
    for name, c in comps.items():
        deps = dict(mods['deps'])
        cond = ruler_conditions(c['args'], all_target=False)
        deps['ruler'] = mods['ruler_deps'][','.join('1' if cond[k] else '0' for k in mods['ruler_conditions'])]
        closures[name] = closure(deps, c['target'])
    dropped: list[dict] = []
    inc = incidence(comps, closures, _load(path, 'mimir_roles.json')['rows'], dropped)
    media = by_medium(inc, {n: c['replicas'] for n, c in comps.items()})
    return {'components': comps, 'closures': closures, 'incidence': inc, 'dropped': dropped, 'media': media,
            'compare': compare(media, _load(path, 'mimir_diagrams.json')['diagrams']),
            'orphaned': orphaned_limits(_load(path, 'mimir_roles.json')['limit_readers'], closures, dropped),
            'starved': starved_ring_readers(_load(path, 'mimir_roles.json')['ring_consequences'], closures, dropped)}


def starved_ring_readers(entries: list[dict], closures: dict[str, set[str]],
                         dropped: list[dict]) -> list[tuple[str, str, list[str]]]:
    """Modules that read a ring no running copy of them can see: every component whose closure holds the reading
    module dropped its read of that ring. Returns (reading module, ring, those components), in order.
    `entries` are the ring rows of the role table."""
    out = []
    for e in entries:
        readers = sorted(c for c, mods in closures.items() if e['reader_module'] in mods)
        blind = {d['component'] for d in dropped
                 if d['module'] == e['ring_module'] and d['kind'] == 'ring' and d['role'] == 'read'}
        if readers and all(c in blind for c in readers):
            out.append((e['reader_module'], e['ring_module'], readers))
    return out


def orphaned_limits(limits: list[dict], closures: dict[str, set[str]], dropped: list[dict]) -> list[tuple[str, list[str]]]:
    """Per-tenant limits that no running copy can take from the overrides: every component whose closure holds the
    module that reads the limit dropped its read of the overrides. Returns (limit, those components), in order."""
    without = {d['component'] for d in dropped if d['kind'] == 'overrides' and d['role'] == 'read'}
    out = []
    for lim in limits:
        readers = sorted(c for c, mods in closures.items() if lim['module'] in mods)
        if readers and all(c in without for c in readers):
            out.append((lim['limit'], readers))
    return out


def roles_text(roles: dict[str, set[str]]) -> str:
    """`r+r(seed)+w(append,delete)+c`: roles in read, write, control order; a plain incidence ('' in the set) prints
    as the bare letter, and the sub-roles of the same role follow it in parentheses, sorted."""
    out = []
    for role in ('read', 'write', 'control'):
        if role in roles:
            subs = sorted(s for s in roles[role] if s)
            if '' in roles[role] or not subs:
                out.append(role[0])
            if subs:
                out.append(role[0] + '(%s)' % ','.join(subs))
    return '+'.join(out)
