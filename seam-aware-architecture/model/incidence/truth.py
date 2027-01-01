"""The ground truth of a run's media, for scoring the instruments (Milestone 9).

Two records the world keeps and no instrument may read give it. `calls`: a call into a medium's server is an
incidence of the caller on that medium, as in `incidence.cairn`, with two more server kinds than track 1 had, the
log's brokers (the topic) and the memberlist transport between components (the gossip cluster), and with both
query-schedulers' queues. `touches`: what no call shows, a ring key read or written in a process's memberlist state
or through the consensus client, and the runtime-config file each process rereads. Workload drivers are outside
actors and media servers are the media themselves, so neither is a party. A party's copies are the processes of its
role that touched the medium in the run.

Shared parameters:
- `roles`: node name -> its component role
"""
from __future__ import annotations

from incidence.cairn import ACTORS, METHOD_ROLES, media_server

LOG_ROLES = {'log_produce': ('write',), 'log_fetch': ('read',), 'log_commit': ('write',),
             'log_committed': ('read',), 'log_offsets': ('read',)}
GOSSIP_METHODS = frozenset({'ml_packet', 'ml_pushpull'})
QUEUES = frozenset({'query-scheduler', 'ruler-query-scheduler'})
SESSION = frozenset({'frontend_loop', 'ping', 'querier_shutdown'})
TOPIC = 'topic:ingest'
GOSSIP = 'gossip:memberlist'


def _from_call(src_role: str, target: str, dst_role: str, method: str) -> list[tuple[str, str]]:
    """(medium, role) pairs one call shows, or none for a call between components."""
    if dst_role == 'bucket':
        return [('bucket:' + target, r) for r, _ in METHOD_ROLES[('bucket', method)]]
    if dst_role.endswith('-cache'):
        return [('cache:' + dst_role, r) for r, _ in METHOD_ROLES[('cache', method)]]
    if dst_role in QUEUES and method not in SESSION and ('queue', method) in METHOD_ROLES:
        return [('queue:' + dst_role, r) for r, _ in METHOD_ROLES[('queue', method)]]
    if dst_role == 'log-broker' and method in LOG_ROLES:
        return [(TOPIC, r) for r in LOG_ROLES[method]]
    if method in GOSSIP_METHODS:
        return [(GOSSIP, 'read'), (GOSSIP, 'write')]
    return []


def incidences(calls: list[tuple], touches: set[tuple[str, str, str]] | list, roles: dict[str, str]) -> set[tuple[str, str, str]]:
    """The set of (node, medium, role) a stretch of a run shows, from its `calls` and the tap's `touches`; stretches
    combine by union, so a long run can be read an hour at a time. Calls to a consensus server are left to the tap,
    which names their key."""
    out: set[tuple[str, str, str]] = set()
    for _, src, target, method in calls:
        src_role, dst_role = roles.get(src), roles.get(target)
        if src_role is None or dst_role is None or src_role in ACTORS or media_server(src_role):
            continue
        for medium, role in _from_call(src_role, target, dst_role, method):
            out.add((src, medium, role))
    for node, medium, role in touches:
        if roles.get(node) not in ACTORS and node in roles:
            out.add((node, medium, role))
    return out


def truth(incs: set[tuple[str, str, str]], roles: dict[str, str]) -> dict[str, dict]:
    """medium -> {'parties': {component role: {'roles': set of 'read'/'write', 'copies': processes}}}, from the
    incidences `incs`."""
    nodes: dict[tuple[str, str], set[str]] = {}
    kinds: dict[tuple[str, str], set[str]] = {}
    for node, medium, role in incs:
        key = (medium, roles[node])
        nodes.setdefault(key, set()).add(node)
        kinds.setdefault(key, set()).add(role)
    out: dict[str, dict] = {}
    for (medium, comp), ns in sorted(nodes.items()):
        out.setdefault(medium, {'parties': {}})['parties'][comp] = {'roles': kinds[(medium, comp)], 'copies': len(ns)}
    return out
