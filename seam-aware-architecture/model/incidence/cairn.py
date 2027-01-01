"""Cairn's realised incidence, measured from a run.

The simulator records every call (time, source node, target node, method) and, beside a call whose payload
names a key, that key. A call into a medium's server is an incidence of the caller's component on the medium;
a call between two components is an interface. Media are identified by their server: each bucket server is a
medium, each cache role (all nodes of one memcached cluster) is one medium, the query-scheduler's queue is a
medium its host holds, and on the KV server each key is a medium of its own (a ring). The role of an
incidence comes from the method (`METHOD_ROLES`). A call shows a read or a write and never that the caller acts
on what it read, so control is not measured here. Workload drivers (writers, readers, the rules loader) are
outside actors: their incidences are kept apart and they are not parties.

Shared parameters:
- `cfg`: a Cairn version's configuration document
- `end_offset_s`: seconds before now that the time-shifted panel's window ends (`coverage_config`)
"""
from __future__ import annotations

import importlib
import json

from cairn.rt.sim import World

ACTORS = frozenset({'writer', 'reader', 'rules-loader'})  # the workload's drivers: outside the system
MEDIA_SERVERS = frozenset({'bucket', 'log-broker', 'consensus'})  # with every '-cache' role: a medium's servers


def media_server(role: str) -> bool:
    """Whether `role` is the server of a medium: a bucket, a log broker, the consensus store or a cache."""
    return role in MEDIA_SERVERS or role.endswith('-cache')


def component(role: str | None) -> bool:
    """Whether `role` is a component of the system: neither an outside actor nor a medium's server."""
    return role is not None and role not in ACTORS and not media_server(role)

# (medium kind, method) -> [(role, sub-role)]; '' is a plain incidence.
METHOD_ROLES: dict[tuple[str, str], list[tuple[str, str]]] = {
    ('bucket', 'get'): [('read', '')], ('bucket', 'get_range'): [('read', '')],
    ('bucket', 'head'): [('read', '')], ('bucket', 'list'): [('read', '')],
    ('bucket', 'put'): [('write', 'put')], ('bucket', 'delete'): [('write', 'delete')],
    ('cache', 'get_multi'): [('read', '')], ('cache', 'set'): [('write', 'set')],
    ('cache', 'add'): [('write', 'add')], ('cache', 'delete'): [('write', 'delete')],
    ('kv', 'kv_get'): [('read', '')], ('kv', 'kv_cas'): [('write', 'cas')],
    ('queue', 'enqueue'): [('write', 'enqueue')], ('queue', 'cancel'): [('write', 'cancel')],
    ('queue', 'querier_loop'): [('read', ''), ('write', 'dequeue')],
}
# Calls to the scheduler that manage a session, not the queue.
SCHEDULER_SESSION = frozenset({'frontend_loop', 'ping', 'querier_shutdown'})


def _kind(role: str, method: str) -> str | None:
    """The medium kind a call to a node of `role` reaches, or None for a component's interface."""
    if role == 'bucket':
        return 'bucket'
    if role.endswith('-cache'):
        return 'cache'
    if role == 'consensus':
        return 'kv'
    if role == 'query-scheduler' and method not in SCHEDULER_SESSION:
        return 'queue'
    return None


def incidence_from_run(calls: list[tuple], keys: list[tuple], roles: dict[str, str]) -> dict:
    """From a run's `calls` and `keys` and the node -> role map: `incidence` and `actor_incidence` in track 1's
    form {(role, medium): {role: {sub-roles}}}, `counts` of calls per (role, medium), and `interfaces`, the set of
    (caller role, callee role, method). KeyError for a method the table does not know on a medium; ValueError
    for a KV call whose key was not logged."""
    kv_keys = iter([k for k in keys if roles.get(k[2]) == 'consensus'])
    inc: dict[tuple[str, str], dict[str, set[str]]] = {}
    actors: dict[tuple[str, str], dict[str, set[str]]] = {}
    counts: dict[tuple[str, str], int] = {}
    interfaces: set[tuple[str, str, str]] = set()
    for call in calls:
        _, src, target, method = call
        src_role, dst_role = roles[src], roles[target]
        kind = _kind(dst_role, method)
        if kind is None:
            interfaces.add((src_role, dst_role, method))
            continue
        if kind == 'bucket':
            medium = 'bucket:' + target
        elif kind == 'cache':
            medium = 'cache:' + dst_role
        elif kind == 'queue':
            medium = 'queue:' + dst_role
        else:
            k = next(kv_keys, None)
            if k is None or tuple(k[:4]) != tuple(call):
                raise ValueError('no logged key for %r' % (call,))
            medium = 'kv:' + k[4]
        out = actors if src_role in ACTORS else inc
        for role, sub in METHOD_ROLES[(kind, method)]:
            out.setdefault((src_role, medium), {}).setdefault(role, set()).add(sub)
        if src_role not in ACTORS:
            counts[(src_role, medium)] = counts.get((src_role, medium), 0) + 1
    return {'incidence': inc, 'actor_incidence': actors, 'counts': counts, 'interfaces': interfaces}


def replicas(cfg: dict) -> dict[str, int]:
    """Copies r_c per component role: nodes of each role, leaving out media servers and outside actors."""
    out: dict[str, int] = {}
    for node in cfg['nodes'].values():
        role = node['role']
        if not component(role):
            continue
        out[role] = out.get(role, 0) + 1
    return out


def coverage_config(cfg: dict, end_offset_s: float) -> dict:
    """A copy of a version's configuration in which the last reader (by node name) is a time-shifted panel: its
    window ends `end_offset_s` seconds before now; nothing else changes. A window that ends now misses the results
    cache only at its recent end, so from v3 on no query reaches the store path; a window ending more than
    query-store-after ago misses only on old data, so a coverage run exercises the store path as well as the recent
    one. Paths no query of either reader takes stay unexercised (the v4 ruler's own reads of the blocks bucket: a
    rule looks back 5 minutes). ValueError with fewer than two readers: the other reader keeps the recent path."""
    out = json.loads(json.dumps(cfg))
    readers = sorted(n for n, node in out['nodes'].items() if node['role'] == 'reader')
    if len(readers) < 2:
        raise ValueError('coverage needs two readers, found %d' % len(readers))
    out['nodes'][readers[-1]].setdefault('params', {})['end_offset_s'] = end_offset_s
    return out


_INGESTER_X3 = {'component': 'ingester', 'copies': True, 'copies_by': 'edge label "write, replicated x3"'}
_BASE = {'writers': {'actor': True}, 'readers': {'actor': True}, 'distributor': {'component': 'distributor'},
         'ingester': _INGESTER_X3, 'bucket': {'medium': 'bucket:s3'}, 'querier': {'component': 'querier'}}
_V2 = dict(_BASE, compactor={'component': 'compactor'}, storegateway={'component': 'store-gateway'})
_V3 = dict(_V2, frontend={'component': 'query-frontend'}, resultscache={'medium': 'cache:results-cache'},
           scheduler={'component': 'query-scheduler', 'medium': 'queue:query-scheduler'})
_V4 = dict(_V3, chunkscache={'medium': 'cache:chunks-cache'}, indexcache={'medium': 'cache:index-cache'},
           metadatacache={'medium': 'cache:metadata-cache'}, ruler={'component': 'ruler'},
           rulesbucket={'medium': 'bucket:s3-rules'})
# Per version, what each node of the frozen diagram is. The scheduler's box is both the component and the queue
# it hosts, so the queue counts as drawn as a node.
DIAGRAM_NAMES: dict[int, dict[str, dict]] = {1: _BASE, 2: _V2, 3: _V3, 4: _V4}


def run_version(version: int, hours: float, end_offset_s: float) -> dict:
    """Run Cairn `version` under its coverage configuration for `hours` simulated hours, with the version's
    own seed, and return its realised incidence in JSON-able form: sorted lists, roles as sorted lists."""
    mod = importlib.import_module('cairn.versions.v%d' % version)
    cfg = coverage_config(mod.load(), end_offset_s)
    world = World(seed=cfg['seed'])
    mod.deploy_sim(world, cfg)
    world.run(until=hours * 3600)
    roles = {name: node['role'] for name, node in cfg['nodes'].items()}
    r = incidence_from_run(world.recorder.calls, world.recorder.keys, roles)

    def rows(d):
        return [[c, m, {k: sorted(v) for k, v in sorted(roles_.items())}] for (c, m), roles_ in sorted(d.items())]
    return {'version': version, 'hours': hours, 'end_offset_s': end_offset_s, 'seed': cfg['seed'],
            'calls': len(world.recorder.calls), 'replicas': replicas(cfg),
            'incidence': rows(r['incidence']), 'actor_incidence': rows(r['actor_incidence']),
            'counts': [[c, m, n] for (c, m), n in sorted(r['counts'].items())],
            'interfaces': sorted(list(i) for i in r['interfaces'])}


def incidence_of(result: dict) -> dict[tuple[str, str], dict[str, set[str]]]:
    """The incidence of a `run_version` result, back in track 1's form."""
    return {(c, m): {k: set(v) for k, v in roles.items()} for c, m, roles in result['incidence']}
