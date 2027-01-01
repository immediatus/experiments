"""What a drawing of arrows can and cannot tell apart, and what a coarser drawing does to a medium.

The media are in the form `incidence.compare.by_medium` returns: per medium its parties with their roles, the
copies of each party, and the logical and instance arity.

- `region` names a medium's place on the arity plane of Part 1.
- `coarsen` draws the same deployment at a coarser grain: components merged into boxes. A box's copies are the
  copies of the components inside it, so the instance arity of every medium is kept and its logical arity can only
  fall.
- `projection` is the drawing of arrows: two components joined when they share any medium. `masked` lists the media
  whose every pair of parties is also joined by another medium, so that removing any one of them leaves the
  projection as it was.
- `cliques` and `min_clique_cover` bound how many distinct party sets draw one projection: every party set of two or
  more is a clique of it, so no more than its cliques; together they cover every arrow, so no fewer than its
  fewest covering cliques (the intersection number of Erdos, Goodman and Posa). The cover is exact by branching on
  an uncovered arrow over the maximal cliques that contain it, which is quick at the scale of one system
  (12 components).
- `writers` counts, per medium, the components and the processes that write it.

Shared parameters:
- `media`: media in the form `incidence.compare.by_medium` returns
- `vertices`: the components
- `edges`: the arrows of a projection, each a pair of components
"""
from __future__ import annotations

import itertools


def region(logical: int, instance: int) -> str:
    """The region of the arity plane a medium at (logical, instance) falls in."""
    if instance < 2:
        return 'no-seam'
    if logical == 1:
        return 'one-component'
    if logical == 2:
        return 'arrow-suffices' if instance == 2 else 'copies-lost'
    return 'ends-lost'


def coarsen(media: dict[str, dict], group: dict[str, str]) -> dict[str, dict]:
    """Each medium with its parties merged into boxes by `group` (component -> box): the boxes it touches, their
    number and the copies it keeps."""
    return {m: {'logical': len({group[c] for c in v['parties']}), 'instance': v['instance'],
                'parties': sorted({group[c] for c in v['parties']})}
            for m, v in media.items()}


def _pairs(parties) -> set[frozenset]:
    return {frozenset(p) for p in itertools.combinations(sorted(parties), 2)}


def projection(media: dict[str, dict]) -> set[frozenset]:
    """Every pair of components that share at least one medium."""
    out: set[frozenset] = set()
    for v in media.values():
        out |= _pairs(v['parties'])
    return out


def masked(media: dict[str, dict]) -> list[str]:
    """Media of two or more parties whose every pair of parties also shares another medium, sorted by name."""
    out = []
    for m, v in sorted(media.items()):
        if len(v['parties']) < 2:
            continue
        others = projection({k: w for k, w in media.items() if k != m})
        if _pairs(v['parties']) <= others:
            out.append(m)
    return out


def cliques(vertices: list[str], edges: set[frozenset]) -> list[frozenset]:
    """Every set of two or more vertices joined pairwise."""
    adj = {v: set() for v in vertices}
    for e in edges:
        a, b = tuple(e)
        adj[a].add(b)
        adj[b].add(a)
    out: list[frozenset] = []

    def grow(current: list[str], candidates: list[str]) -> None:
        for i, v in enumerate(candidates):
            nxt = current + [v]
            if len(nxt) >= 2:
                out.append(frozenset(nxt))
            grow(nxt, [w for w in candidates[i + 1:] if w in adj[v]])

    grow([], sorted(vertices))
    return out


def min_clique_cover(vertices: list[str], edges: set[frozenset]) -> int:
    """The fewest cliques whose pairs together are exactly the edges."""
    all_cliques = cliques(vertices, edges)
    maximal = [c for c in all_cliques if not any(c < d for d in all_cliques)]
    pairs_of = {c: _pairs(c) for c in maximal}

    def search(uncovered: set[frozenset], budget: int) -> bool:
        if not uncovered:
            return True
        if budget == 0:
            return False
        edge = min(uncovered, key=sorted)
        return any(search(uncovered - pairs_of[c], budget - 1) for c in maximal if edge <= c)

    budget = 0
    while not search(set(edges), budget):
        budget += 1
    return budget


def ambiguity_bits(vertices: list[str], edges: set[frozenset]) -> tuple[int, int]:
    """Bounds, in bits, on how many systems of groups (sets of groups of two or more vertices) draw exactly these
    arrows: every such system is a set of cliques, so fewer than 2 ** cliques; every set of cliques that holds all the
    maximal cliques draws them, so at least 2 ** (cliques - maximal cliques). Returns the two exponents."""
    found = cliques(vertices, edges)
    maximal = [c for c in found if not any(c < d for d in found)]
    return len(found) - len(maximal), len(found)


def read_back(media: dict[str, dict]) -> dict:
    """The drawing read back into groups by its maximal cliques, the standard reconstruction of a hypergraph from its
    projection. It returns the true groups exactly when no group sits inside another and every maximal clique sits
    inside a group (Wang and Kleinberg, ICLR 2024, Theorem 1). Returns the number of distinct groups of two or more
    parties, the groups inside another, the maximal cliques, those inside no group, and how many are true groups."""
    groups = {frozenset(v['parties']) for v in media.values() if len(v['parties']) >= 2}
    vertices = sorted({c for g in groups for c in g})
    found = cliques(vertices, projection(media))
    maximal = sorted((c for c in found if not any(c < d for d in found)), key=lambda c: (-len(c), sorted(c)))
    return {'groups': len(groups),
            'nested': sorted((g for g in groups if any(g < h for h in groups)), key=lambda c: (-len(c), sorted(c))),
            'maximal': maximal,
            'uncovered': [c for c in maximal if not any(c <= g for g in groups)],
            'recovered': sum(c in groups for c in maximal)}


def writers(media: dict[str, dict]) -> dict[str, dict[str, int]]:
    """Per medium: how many components write it and how many of their processes."""
    return {m: {'components': sum('write' in r for r in v['parties'].values()),
                'processes': sum(v['copies'][c] for c, r in v['parties'].items() if 'write' in r)}  # integer sum
            for m, v in media.items()}


def levels(components: dict[str, dict], groups: dict[str, list[str]]) -> dict[str, dict[str, str]]:
    """Mimir's grains of drawing over `components`, as a box per component: microservices (each component its own
    box), targets (the components that run one target merged, so the rule path's querier, frontend and scheduler
    join the query path's), the read-write mode's three processes (each component in the group of `groups` that runs
    its target), and monolithic (one box). A target that no group runs is a KeyError."""
    group_of = {t: g for g, targets in groups.items() for t in targets}
    return {'microservices': {c: c for c in components},
            'targets': {c: v['target'] for c, v in components.items()},
            'read-write': {c: group_of[v['target']] for c, v in components.items()},
            'monolithic': {c: 'all' for c in components}}
