"""What each instrument draws of a run (Milestone 9), as a drawing in Part 1's transcription format: nodes that are a
component or a medium, and edges between node ids, an edge that stands for a medium saying so. Part 1's `compare`
then scores a drawing against the truth exactly as it scored the official diagrams.

The instruments read only what a production system exports: spans, the deployment configuration and the placement of
processes on hosts. None takes the recorded calls or the tap (tests/test_instruments.py checks the signatures).

  trace_drawing(spans, roles, profile)  a service graph from the spans a profile keeps:
      'mimir'  Mimir 3.2.7's own instrumentation, from the source read (ruling M9-c of the M9 design note): client and
               server spans between components, paired into edges; Kafka producer and consumer spans as an edge from
               each producing component to each consuming one, standing for the topic; no spans for the bucket (its
               spans are internal), the caches, memberlist or the runtime-config file.
      'ebpf'   OpenTelemetry eBPF Instrumentation 1.x: every call over HTTP/S, gRPC, Kafka or Memcached, with the
               server's address as the peer, so each bucket server, cache server and broker becomes a node joined to
               its callers; memberlist's transport and file reads are not on its protocol list.
      In both, a node for the process that hosts a query-scheduler's queue counts as the queue's node, as Part 1
      counted the scheduler's box in Cairn's diagrams (ruling M9-k). Unclosed and internal spans draw nothing, and
      workload drivers are outside the graph.
  config_drawing(cfg)        v6's wiring as its configuration states it: each component joined to every medium its
                             flags name (the jsonnet's per-component arguments, transcribed below).
  placement_drawing(hosts, roles)  a node per host that runs two or more processes, joined to their components.
  merge(drawings)            one drawing with every node and edge of the given ones (a run read an hour at a time).

Shared parameters:
- `spans`: the spans a run recorded
- `roles`: node name -> its component role
- `profile`: the trace profile, 'mimir' or 'ebpf' (see above)
"""
from __future__ import annotations

from cairn.media.overrides import PATH as RUNTIME_CONFIG
from cairn.versions import v5, v6

from incidence.cairn import ACTORS, media_server

QUEUES = frozenset({'query-scheduler', 'ruler-query-scheduler'})
GOSSIP_METHODS = frozenset({'ml_packet', 'ml_pushpull'})
PRODUCE, CONSUME = 'log_produce', 'log_fetch'
TOPIC = 'topic:ingest'


class _Builder:
    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}
        self.edges: set[tuple[str, str, str]] = set()

    def component(self, role: str) -> str:
        if role not in self.nodes:
            self.nodes[role] = {'id': role, 'component': role}
            if role in QUEUES:
                self.nodes[role]['medium'] = 'queue:' + role
        return role

    def medium(self, node_id: str, medium: str) -> str:
        self.nodes.setdefault(node_id, {'id': node_id, 'medium': medium})
        return node_id

    def edge(self, a: str, b: str, stands_for: str = '') -> None:
        if a != b:
            self.edges.add((a, b, stands_for))

    def drawing(self) -> dict:
        edges = []
        for a, b, s in sorted(self.edges):
            e = {'from': a, 'to': b}
            if s:
                e['stands_for'] = s
            edges.append(e)
        return {'nodes': [self.nodes[k] for k in sorted(self.nodes)], 'edges': edges}


def trace_drawing(spans: list[dict], roles: dict[str, str], profile: str) -> dict:
    """The service graph a trace backend draws from `spans` under `profile`."""
    if profile not in ('mimir', 'ebpf'):
        raise ValueError('unknown profile %r' % profile)
    closed = [s for s in spans if s.get('end') is not None and s['kind'] in ('client', 'server')]
    served = {(s['node'], s['attrs'].get('peer'), s['name']) for s in closed if s['kind'] == 'server'}
    b = _Builder()
    producers: set[str] = set()
    consumers: set[str] = set()
    for s in closed:
        if s['kind'] != 'client':
            continue
        src, dst, method = s['node'], s['attrs'].get('peer'), s['name']
        src_role, dst_role = roles.get(src), roles.get(dst)
        if src_role is None or dst_role is None or src_role in ACTORS or dst_role in ACTORS or media_server(src_role):
            continue
        if method in GOSSIP_METHODS:
            continue  # memberlist: no spans in Mimir, a transport eBPF instrumentation does not parse
        if not media_server(dst_role):
            if (dst, src, method) in served:
                b.edge(b.component(src_role), b.component(dst_role))
            continue
        if profile == 'mimir':
            if dst_role == 'log-broker' and method == PRODUCE:
                producers.add(src_role)
            elif dst_role == 'log-broker' and method == CONSUME:
                consumers.add(src_role)
            continue
        if dst_role == 'bucket':
            b.edge(b.component(src_role), b.medium('server:' + dst, 'bucket:' + dst))
        elif dst_role.endswith('-cache'):
            b.edge(b.component(src_role), b.medium('server:' + dst, 'cache:' + dst_role))
        elif dst_role == 'log-broker':
            b.edge(b.component(src_role), b.medium('server:' + dst, TOPIC))
    for p in sorted(producers):
        for c in sorted(consumers):
            b.edge(b.component(p), b.component(c), TOPIC)
    return b.drawing()


# The jsonnet's per-component arguments for v6, by medium: which components' flags name it.
BLOCKS_BUCKET = ('ingester', 'querier', 'store-gateway', 'compactor', 'ruler', 'ruler-querier')
RING_READERS = ('distributor', 'querier', 'ruler', 'ruler-querier')
STORE_GATEWAY_RING_READERS = ('querier', 'ruler', 'ruler-querier')
TOPIC_PARTIES = ('distributor', 'ingester', 'ruler', 'query-frontend', 'ruler-query-frontend')
FRONTEND_SCHEDULER = {'query-frontend': 'query-scheduler', 'ruler-query-frontend': 'ruler-query-scheduler'}
CACHE_PARAMS = ('index_cache', 'chunks_cache', 'metadata_cache', 'rule_storage_cache')


def config_drawing(cfg: dict) -> dict:
    """What the deployment configuration `cfg` draws: each component joined to the media its flags name."""
    b = _Builder()
    role_of = {n: node['role'] for n, node in cfg['nodes'].items()}
    present = set(role_of.values())

    def join(roles, medium: str) -> None:
        for r in roles:
            if r in present:
                b.edge(b.component(r), b.medium('config:' + medium, medium))

    join(BLOCKS_BUCKET, 'bucket:' + cfg['bucket'])
    join(('ruler',), 'bucket:' + cfg['rules_bucket'])
    for key in (cfg['ring_key'], cfg['partition_ring_key']):
        join(('ingester', *RING_READERS), 'ring:' + key)
    join(('store-gateway', *STORE_GATEWAY_RING_READERS), 'ring:store-gateway')
    for own in ('distributor', 'compactor', 'ruler'):
        join((own,), 'ring:' + own)
    if cfg['rings']['store'] == 'memberlist':
        join(v6.GOSSIP, 'gossip:memberlist')
    join([r for r in v6.MIMIR if r not in v5.NO_RUNTIME_CONFIG], 'overrides:' + RUNTIME_CONFIG)
    if cfg.get('ingest', {}).get('enabled'):
        join(TOPIC_PARTIES, TOPIC)
    for name, node in sorted(cfg['nodes'].items()):
        params = node.get('params', {})
        lists = [params.get(k) for k in CACHE_PARAMS] + [params.get('querier', {}).get('metadata_cache')]
        for servers in lists:
            if servers:
                join((node['role'],), 'cache:' + role_of[servers[0]])
        if 'results_cache_timeout' in params:
            join((node['role'],), 'cache:results-cache')
        if params.get('schedulers'):
            join((node['role'],), 'queue:' + role_of[params['schedulers'][0]])
        if node['role'] in FRONTEND_SCHEDULER:
            join((node['role'],), 'queue:' + FRONTEND_SCHEDULER[node['role']])
    return b.drawing()


def placement_drawing(hosts: dict[str, str], roles: dict[str, str]) -> dict:
    """What placement draws: processes that share a host, from `hosts` (process -> host), joined through it."""
    b = _Builder()
    by_host: dict[str, set[str]] = {}
    for proc, host in hosts.items():
        if roles.get(proc) not in ACTORS:
            by_host.setdefault(host, set()).add(proc)
    for host, procs in sorted(by_host.items()):
        if len(procs) >= 2:
            for p in sorted(procs):
                b.edge(b.component(roles[p]), b.medium('host:' + host, 'host:' + host))
    return b.drawing()


def merge(drawings: list[dict]) -> dict:
    """The union of `drawings`, nodes by id."""
    b = _Builder()
    for d in drawings:
        for n in d['nodes']:
            b.nodes.setdefault(n['id'], dict(n))
        for e in d['edges']:
            b.edges.add((e['from'], e['to'], e.get('stands_for', '')))
    return b.drawing()
