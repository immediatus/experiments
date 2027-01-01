"""Scoring instruments against the truth (Milestone 9, T13).

  media_of(truth)               a run's truth (incidence.truth) in the form Part 1's comparison reads: parties, the
                                copies each ran, |P_m| and n_m
  score(media, drawings)        Part 1's comparison and coverage (Definition 4) of the drawings, taken together
  mimir_drawing(media, profile) what a service graph from each trace profile draws of Mimir 3.2.7's register
                                (ruling M9-f), medium by medium, from the source read: a party is joined to a node
                                for its medium when its calls to the medium's server are spans the profile keeps
      'mimir'  each query-scheduler's queue, as the scheduler's node, joined to the parties that call it; the Kafka
               topic as edges from the components that append to it to those that consume it; nothing else
      'ebpf'   as 'mimir', and every bucket, memcached cluster and the topic as a node joined to all its parties, each
               of which reaches it over HTTP, the memcached protocol or Kafka's; the rings, the gossip cluster, the HA
               tracker's store (memberlist in the deployment measured) and the runtime-config file stay absent
  run_v6(hours, end_offset_s, step) Cairn v6 in its small topology (four tenants, as the v6 tests run it) under
                                Part 1's coverage configuration, read every `step` seconds and forgotten, so a long
                                run's memory stays flat; returns the truth and each instrument's drawing

Shared parameters:
- `media`: media in the form Part 1's comparison reads (`media_of`)
- `profile`: the trace profile, 'mimir' or 'ebpf'
"""
from __future__ import annotations

import collections
import copy

from cairn.rt.sim import World
from cairn.versions import v6

from incidence.cairn import coverage_config
from incidence.compare import compare
from incidence.inside import coverage
from incidence.instruments import config_drawing, merge, placement_drawing, trace_drawing
from incidence.truth import incidences, truth

SMALL_KEEP = {'distributor': 2, 'querier': 4, 'store-gateway': 3, 'ruler': 2, 'ruler-querier': 2}


def media_of(truth: dict) -> dict:
    """The run's `truth` in the form Part 1's comparison reads."""
    out = {}
    for medium, m in truth.items():
        parties = {c: {r: {''} for r in p['roles']} for c, p in m['parties'].items()}
        copies = {c: p['copies'] for c, p in m['parties'].items()}
        out[medium] = {'parties': parties, 'copies': copies, 'logical': len(parties), 'instance': sum(copies.values())}  # integer sum
    return out


def score(media: dict, drawings: list[dict]) -> dict:
    """Part 1's comparison and coverage of `drawings`, taken together."""
    rows = compare(media, drawings)
    cov = coverage(rows)
    return {'rows': rows, 'drawn': cov['drawn'], 'parties': cov['parties'], 'seams': cov['seams']}


def mimir_drawing(media: dict, profile: str) -> dict:
    """What a service graph under `profile` draws of Mimir 3.2.7's register."""
    if profile not in ('mimir', 'ebpf'):
        raise ValueError('unknown profile %r' % profile)
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def comp(c: str) -> str:
        nodes.setdefault(c, {'id': c, 'component': c})
        return c

    def node(medium: str, parties: list[str], host: str = '') -> None:
        nid = host or 'server:' + medium
        if host:
            nodes[comp(host)]['medium'] = medium
        else:
            nodes.setdefault(nid, {'id': nid, 'medium': medium})
        edges.extend({'from': comp(p), 'to': nid} for p in parties if p != host)

    for medium in sorted(media):
        parties = sorted(media[medium]['parties'])
        kind, _, name = medium.partition(':')
        if kind == 'queue':
            node(medium, parties, host=name)
        elif kind == 'topic' and profile == 'mimir':
            roles = media[medium]['parties']
            writers = [c for c in parties if 'append' in roles[c].get('write', set())]
            readers = [c for c in parties if '' in roles[c].get('read', set())]
            edges.extend({'from': comp(w), 'to': comp(r), 'stands_for': medium} for w in writers for r in readers)
        elif kind in ('bucket', 'cache', 'topic') and profile == 'ebpf':
            node(medium, parties)
    return {'nodes': [nodes[k] for k in sorted(nodes)], 'edges': edges}


def small_topology(cfg: dict, tenants: int = 4, keep: dict | None = None) -> dict:
    """The v6 configuration `cfg` with `tenants` tenants and fewer replicas of the stateless roles; every ingester
    and broker stays. Each role keeps its first replicas in the configuration file's order, which fixes the kept
    nodes for every hash seed (sorting the names would keep q10 to q12 before q2). `keep` raises or lowers the
    replicas kept of some roles."""
    limits = dict(SMALL_KEEP, **(keep or {}))
    cfg, seen = copy.deepcopy(cfg), collections.Counter()
    kept = sorted(cfg['tenants'])[:tenants]
    for name in list(cfg['nodes']):
        node = cfg['nodes'][name]
        seen[node['role']] += 1
        if seen[node['role']] > limits.get(node['role'], 99) or node.get('tenant', kept[0]) not in kept:
            del cfg['nodes'][name]
    for part in ('tenants', 'overrides', 'rules'):
        cfg[part] = {t: v for t, v in cfg[part].items() if t in kept}
    return cfg


def run_v6(hours: float, end_offset_s: float, step: float = 3600.0) -> dict:
    """Cairn v6's small topology under the coverage configuration for `hours`, its panel ending `end_offset_s`
    seconds before now, read every `step` seconds: the truth and the four drawings."""
    cfg = coverage_config(small_topology(v6.load()), end_offset_s)
    roles = {n: node['role'] for n, node in cfg['nodes'].items()}
    world = World(seed=cfg['seed'])
    v6.deploy_sim(world, cfg)
    incs: set[tuple[str, str, str]] = set()
    traces: dict[str, list[dict]] = {'mimir': [], 'ebpf': []}
    rec, t, end = world.recorder, 0.0, hours * 3600.0
    while t < end:
        t = min(t + step, end)
        world.run(until=t)
        incs |= incidences(rec.calls, rec.touches, roles)
        for profile, out in traces.items():
            out.append(trace_drawing(rec.spans, roles, profile))
        for rows in (rec.calls, rec.spans, rec.metrics, rec.keys):
            rows.clear()
    return {'seed': cfg['seed'], 'hours': hours, 'truth': truth(incs, roles),
            'drawings': {'configuration': config_drawing(cfg), 'mimir': merge(traces['mimir']),
                         'ebpf': merge(traces['ebpf']), 'placement': placement_drawing({n: n for n in roles}, roles)}}
