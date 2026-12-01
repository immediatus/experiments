"""Analysis of the chart census (data/chart_census.json): which admission webhooks published Helm charts install at
their defaults, and the start-time edges those webhooks create.

Each chart is rendered in a namespace of its own name, whose only label is the one the API server sets,
kubernetes.io/metadata.name. A webhook that intercepts Pod creation and fails closed puts an edge from every pod it
matches to the pods that serve it: those pods cannot be created while it is down. When it matches the pods that serve
it, the edge is a self-loop, the rejection edge of Proposition 25. When two charts' webhooks each match the pods
serving the other, installing both makes a cycle of Proposition 23.

Shared parameters:
- charts: the census's chart records, as data/chart_census.json stores them
- hook: one webhook record of a chart in the census
- graph: chart -> the charts whose webhooks its pods need, the census's start-time edges
- rng: a seeded random.Random, owned by the caller
"""
from __future__ import annotations

from math import comb

from measure import selector_matches
from percolation import stranded as _stranded

NAME_LABEL = 'kubernetes.io/metadata.name'


def admits_pod_create(rules) -> bool:
    """Whether a webhook's rules intercept Pod creation: a rule in the core group (or every group) on pods, every
    resource or every resource and subresource, for CREATE (or every operation). Shared by the chart census and the
    seam audit, so both read a webhook the same way."""
    for r in rules or []:
        groups, res, ops = r.get('apiGroups') or [], r.get('resources') or [], r.get('operations') or []
        if ('' in groups or '*' in groups) and ({'pods', '*', '*/*'} & set(res)) and ({'CREATE', '*'} & set(ops)):
            return True
    return False


def namespace_labels(namespace: str) -> dict:
    """The labels of a chart's namespace: only the name label the API server sets."""
    return {NAME_LABEL: namespace}


def matches_pods(hook: dict, namespace: str, labels: dict) -> bool:
    """Whether a webhook on Pod creation matches a pod with these labels in this namespace: both its namespace
    selector and its object selector must match."""
    return (hook['pods'] and selector_matches(hook['namespace_selector'], namespace_labels(namespace))
            and selector_matches(hook['object_selector'], labels))


def self_match(hook: dict):
    """True when a webhook on Pod creation matches a pod that serves it; None when it does not intercept Pods or
    no serving pods were found."""
    if not hook['pods'] or not hook['backend_labels']:
        return None
    return any(matches_pods(hook, hook['backend_namespace'], labels) for labels in hook['backend_labels'])


def servers(charts: list[dict]) -> dict:
    """Per chart, the (namespace, labels) of every pod that serves one of its webhooks."""
    out = {}
    for c in charts:
        for h in c['webhooks']:
            for labels in h['backend_labels']:
                out.setdefault(c['name'], []).append((h['backend_namespace'], labels))
    return out


def cross_edges(charts: list[dict]) -> dict:
    """server chart -> the other charts whose fail-closed webhooks on Pod creation match a pod serving it."""
    serving = servers(charts)
    edges = {name: set() for name in serving}
    for c in charts:
        for h in c['webhooks']:
            if h['failure_policy'] != 'Fail' or not h['pods']:
                continue
            for b, pods in serving.items():
                if b != c['name'] and any(matches_pods(h, ns, labels) for ns, labels in pods):
                    edges[b].add(c['name'])
    return edges


def two_cycles(edges: dict) -> list[tuple[str, str]]:
    """The pairs of charts that each need the other, each pair once and in name order. edges: chart -> the charts
    whose webhooks its pods need."""
    return sorted((a, b) for a in edges for b in edges[a] if a < b and a in edges.get(b, set()))


def needs_graph(charts: list[dict]) -> dict:
    """chart -> the charts it needs to start: those with a fail-closed webhook on Pod creation that matches one of its
    pods. A chart's pods are the pods serving its webhooks, with their labels, and, for any chart, a pod with no labels
    in its own namespace, which stands for its other workloads, whose labels the census does not keep. A chart whose
    webhook matches its own pods needs itself."""
    graph = {}
    for b in charts:
        pods = [(b['name'], {})] + [(h['backend_namespace'], labels) for h in b['webhooks'] for labels in h['backend_labels']]
        need = set()
        for a in charts:
            for h in a['webhooks']:
                if h['failure_policy'] == 'Fail' and h['pods'] and any(matches_pods(h, ns, labels) for ns, labels in pods):
                    if key(a) != key(b) or self_match(h):
                        need.add(key(a))
        graph[key(b)] = need
    return graph


def key(chart: dict) -> str:
    """A chart's identity: its repository and name, since charts of one name come from several repositories."""
    return '%s/%s' % (chart['repo'], chart['name']) if 'repo' in chart else chart['name']


def stranded(graph: dict, members: set) -> set:
    """The members that do not come back after a full restart of a cluster made of them (Proposition 23): those on a
    cycle of needs among the members, and every member with a path of needs into one."""
    return _stranded({m: graph.get(m, set()) & members for m in members})


def pairwise_flagged(graph: dict, members: set) -> set:
    """The members that some check of one chart alone, or of two charts alone, finds stranded. In a cluster of two,
    a chart is stranded exactly when it needs itself, or needs the other and the other needs either of them."""
    out = set()
    for m in members:
        need = graph.get(m, set())
        if m in need or any(n in members and (m in graph.get(n, set()) or n in graph.get(n, set())) for n in need if n != m):
            out.add(m)
    return out


def at_least_two(total: int, special: int, drawn: int) -> float:
    """The probability that `drawn` charts taken at random from `total` include at least two of `special`."""
    if drawn > total:
        return float('nan')
    none = comb(total - special, drawn)
    one = special * comb(total - special, drawn - 1) if drawn >= 1 else 0
    return 1 - (none + one) / comb(total, drawn)


def weighted_sample(keys: list[str], weights: list[float], k: int, rng) -> set:
    """k distinct keys drawn without replacement, each draw favoring keys in proportion to their weight (the method of
    Efraimidis and Spirakis: the k largest of u ** (1 / w) for u uniform). keys and weights are parallel lists."""
    scored = sorted(((rng.random() ** (1.0 / max(w, 1e-9)), key) for key, w in zip(keys, weights)), reverse=True)
    return {key for _, key in scored[:k]}


def upstream_groups(charts: list) -> dict:
    """Charts that ship a mutating webhook on Pod creation under the same webhook name, joined transitively: a chart
    repackaged by several publishers, as Vault, OpenBao and Bitnami's Vault ship the same injector, is one upstream
    project and a census counts it once. Returns {chart key: group}, the group the smallest key in it, for every chart
    that has such a webhook."""
    parent: dict = {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    owner: dict = {}
    for c in charts:
        names = [h['name'] for h in c.get('webhooks') or [] if h['type'] == 'mutating' and h['pods']]
        if not names:
            continue
        k = key(c)
        parent.setdefault(k, k)
        for n in names:
            if n in owner:
                a, b = find(k), find(owner[n])
                parent[max(a, b)] = min(a, b)
            else:
                owner[n] = k
    return {k: find(k) for k in parent}
