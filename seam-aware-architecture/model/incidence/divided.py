"""Proposition 8's scenario: a limit divided over a membership view, when the view splits (the M10 design note).

v6 in the small topology with its three distributors (`keep`), one tenant whose ingestion rate is cut to about half
of what its writer offers, with a burst above the writer's largest push (350 samples; a push past the
burst is never admitted), and one distributor cut off from the gossip cluster. Each
distributor divides the tenant's rate by the ACTIVE distributors it sees healthy, so during the cut the lone one
admits the whole rate and the other two half each. With v6-SA's bounded count (`membership='bounded'`, the three
configured replicas, floor one half, hold 120 s) the lone one divides by two once its drop has held.

Windows, from the cut's start `at`: before [at - 300, at); held [at + 100, at + 180), after every view has dropped
the lone distributor and before the hold expires; cut [at + 240, at + duration), settled under both counts;
after [at + duration + 60, at + duration + 300). A cut longer than memberlist's 30 s of gossip to the dead leaves
the two sides apart after it heals unless a rejoin crosses (Mimir issue #16254; `-memberlist.rejoin-interval`
defaults to 0), so `rejoin` sets the interval for the arms that heal.

    divided_run(membership, seed, at, duration) -> {'rate', 'before_admitted', 'held_admitted', 'cut_admitted',
        'cut_predicted', 'after_admitted', 'counts', 'offered'}

Shared parameters:
- `seed`: the seed of the run
"""
from __future__ import annotations

import math

from cairn.rt.sim import World
from cairn.scenario.faults import gossip_cut
from cairn.versions import v6

from incidence.score import small_topology

TENANT = 'tenant-0000'
RATE = 26.0       # samples/s, about half of what the tenant's writer offers in the small topology
BURST = 400.0     # above the writer's largest push, 350 samples
LONE = 'dist3'    # the distributor cut off
DISTRIBUTORS = 3


def divided_config(membership: str, floor: float = 0.5, hold: float = 120.0, rejoin: float = 0.0) -> dict:
    """The small v6 topology with three distributors, the tenant's rate and burst set for the experiment, and, unless
    `membership` is 'seen', each distributor dividing the limit by the named membership count with the given floor
    and hold. A non-zero `rejoin` sets memberlist's rejoin interval."""
    cfg = small_topology(v6.load(), keep={'distributor': DISTRIBUTORS})
    if rejoin:
        cfg['memberlist'] = {'rejoin_interval': rejoin}  # -memberlist.rejoin-interval; Mimir's default is 0
    cfg['overrides'][TENANT] = dict(cfg['overrides'][TENANT], ingestion_rate=RATE, ingestion_burst_size=BURST)
    for node in cfg['nodes'].values():
        if node['role'] == 'distributor' and membership != 'seen':
            node['params'] = dict(node.get('params') or {}, membership=membership, membership_replicas=DISTRIBUTORS,
                                  membership_floor=floor, membership_hold=hold)
    return cfg


def _rate(metrics: list, name: str, start: float, end: float, nodes: set[str] | None = None) -> float:
    total = math.fsum(m[4] for m in metrics if m[2] == name and m[3].get('user') == TENANT and start <= m[0] < end
                and (nodes is None or m[1] in nodes))
    return total / (end - start)


def divided_run(membership: str, seed: int, at: float = 900.0, duration: float = 600.0, floor: float = 0.5,
                hold: float = 120.0, rejoin: float = 0.0) -> dict:
    """One seeded run of the scenario with the distributors' `membership` count (`floor` and `hold` for the bounded
    one): the lone distributor cut off at `at` for `duration` seconds, memberlist rejoining every `rejoin` seconds
    (0: never). Returns the rates and counts of the module docstring."""
    cfg = divided_config(membership, floor, hold, rejoin)
    dists = sorted(n for n, node in cfg['nodes'].items() if node['role'] == 'distributor')
    world = World(seed=seed)
    d = v6.deploy_sim(world, cfg)
    counts: dict = {}

    def snapshot() -> None:
        for n in dists:
            comp = d.processes[n].component
            counts[n] = {'seen': comp.lifecycler.healthy_instances_count, 'limit': comp.limit(TENANT)}
    world.at(at, lambda: gossip_cut(d, {LONE}, True))
    world.at(at + duration / 2, snapshot)
    world.at(at + duration, lambda: gossip_cut(d, {LONE}, False))
    world.run(until=at + duration + 300.0)
    for n in dists:
        counts[n]['after_seen'] = d.processes[n].component.lifecycler.healthy_instances_count
    m = world.recorder.metrics
    got = 'cortex_distributor_received_samples_total'
    cut = (at + 240.0, at + duration)
    offered = {n: _rate(m, 'cortex_distributor_samples_in_total', *cut, nodes={n}) for n in dists}
    predicted = math.fsum(min(offered[n], counts[n]['limit']) for n in dists)
    return {'rate': RATE, 'membership': membership, 'rejoin': rejoin, 'seed': seed, 'counts': counts, 'offered': offered,
            'before_admitted': _rate(m, got, at - 300.0, at), 'held_admitted': _rate(m, got, at + 100.0, at + 180.0),
            'cut_admitted': _rate(m, got, *cut), 'cut_predicted': predicted,
            'after_admitted': _rate(m, got, at + duration + 60.0, at + duration + 300.0)}
