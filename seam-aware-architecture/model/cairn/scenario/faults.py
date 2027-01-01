"""Faults inside v6's shared media (ruling M9-h of the M9 design note), one per medium kind, and one inside a component.

A fault belongs to the simulation, as a driver does: it acts on the world and on the media servers, never through a
component's code. `inject(world, deployment, cfg, fault, at, duration)` schedules the fault from `at` for `duration`
seconds and returns what it acts on: a medium id, the component a CPU hog slows, or None for 'none'.

  bucket     every request to the blocks bucket takes 0.4 s of service time: twenty times the median first-byte
             latency of the bucket.latency driver's production level (20 ms), the factor of a degraded spell doubled
  cache      every node of the metadata cache unreachable on every transport, in both directions
  overrides  the busiest tenant's ingestion rate and burst cut to a tenth in the runtime overrides
  gossip     memberlist traffic between zone c's processes and every other process lost: each packet a memberlist
             node would send across is dropped, and a push-pull across waits out the stream timeout and fails, while
             every other call between the same processes passes (Cairn's memberlist, as dskit's, sends its packets
             over its own TCP transport, so the cut is made in the transport's two send paths, not in the network);
             a process restarted during the fault gossips across again
  log        two of the three brokers unreachable, so a partition's in-sync replicas fall below min.insync.replicas
  cpu        one ingester's host given one core, which nine busy loops share with the ingester's own work

Every level is an Estimate.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

FAULTS: dict[str, tuple[str, str]] = {
    'bucket': ('bucket:s3', 'medium'),
    'cache': ('cache:metadata-cache', 'medium'),
    'overrides': ('overrides:/etc/mimir/runtime.json', 'medium'),
    'gossip': ('gossip:memberlist', 'medium'),
    'log': ('topic:ingest', 'medium'),
    'cpu': ('ingester', 'component'),
}
BUCKET_DELAY = 20 * 0.020
CUT = 0.1
HOG_LOOPS, HOG_SLICE = 9, 0.1
HOGGED = 'ingester-zone-a-0'
LOST_BROKERS = ('kafka-1', 'kafka-2')


def _cut_off(world: Any, inside: set[str], transport: str | None, on: bool) -> None:
    for a in sorted(inside):
        for b in sorted(world.nodes):
            if b in inside:
                continue
            for src, dst in ((a, b), (b, a)):
                (world.net.block if on else world.net.unblock)(src, dst, transport)


def gossip_cut(deployment: Any, zone: set[str], on: bool) -> None:
    """Cut (`on`) or heal memberlist traffic between the processes of `deployment` in `zone` and the rest, through each
    gossip node's `cut`; other traffic is untouched."""
    for name in sorted(deployment.processes):
        node = deployment.processes[name].gossip
        if node is None:
            continue
        if on:
            node.cut(lambda target, name=name: (name in zone) != (target in zone))
        else:
            node.heal()


def inject(world: Any, deployment: Any, cfg: dict, fault: str, at: float, duration: float) -> str | None:
    """Schedule `fault`, one of FAULTS or 'none', in `world` on `deployment` of `cfg`: on at `at`, off `duration`
    seconds later. Returns what it acts on (see the module docstring)."""
    if fault == 'none':
        return None
    if fault not in FAULTS:
        raise ValueError('unknown fault %r' % fault)
    start, end = [], []
    roles = {n: node['role'] for n, node in cfg['nodes'].items()}
    if fault == 'bucket':
        saved: dict[str, Any] = {}

        def slow() -> None:
            server = deployment['s3']
            saved['fn'] = server.service_time
            server.service_time = lambda rng, op, size: saved['fn'](rng, op, size) + BUCKET_DELAY

        def fast() -> None:
            deployment['s3'].service_time = saved['fn']
        start.append(slow)
        end.append(fast)
    elif fault == 'gossip':
        zone_c = {n for n, node in cfg['nodes'].items() if node.get('zone') == 'zone-c'}
        start.append(lambda: gossip_cut(deployment, zone_c, True))
        end.append(lambda: gossip_cut(deployment, zone_c, False))
    elif fault in ('cache', 'log'):
        if fault == 'cache':
            group, transport = {n for n, r in roles.items() if r == 'metadata-cache'}, None
        else:
            group, transport = set(LOST_BROKERS), None
        start.append(lambda: _cut_off(world, group, transport, True))
        end.append(lambda: _cut_off(world, group, transport, False))
    elif fault == 'overrides':
        writers = Counter(node['tenant'] for node in cfg['nodes'].values() if node['role'] == 'writer')
        tenant = sorted(writers, key=lambda t: (-writers[t], t))[0]
        before: dict[str, Any] = {}

        def cut() -> None:
            doc = deployment.document()['overrides']
            before['doc'] = doc
            limits = dict(doc.get(tenant, {}))
            for key in ('ingestion_rate', 'ingestion_burst_size'):
                limits[key] = limits.get(key, cfg['limits'][key]) * CUT
            deployment.publish(dict(doc, **{tenant: limits}))

        start.append(cut)
        end.append(lambda: deployment.publish(before['doc']))
    else:
        def hog() -> None:
            world.configure_cpu(HOGGED, cores=1.0)
            rt = world.nodes[HOGGED]

            async def loop() -> None:
                while rt.monotonic() < at + duration:
                    await rt.compute(HOG_SLICE)
            for k in range(HOG_LOOPS):
                rt.spawn(loop(), 'hog-%d' % k)
        start.append(hog)
    for fn in start:
        world.at(at, fn)
    for fn in end:
        world.at(at + duration, fn)
    return FAULTS[fault][0]
