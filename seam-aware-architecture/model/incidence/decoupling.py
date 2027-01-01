"""The heavy-query arms of Part 2 (T12): v5 and v6 in the shape of v5's write load, 32 tenants writing while extra
readers ask one tenant spanning every ingester for its last hour every second. Where the cost of the reads goes:
the writers' push latency in v5, the strong reads' wait at the ingesters in v6.

  heavy_queries((seed, version, heavy)) -> the ingesters' CPU use, the writers' push latencies, the strong-read
  waits, the probe's latency and the heavy readers' answers, over 600 s to 900 s

Shared parameters:
- `w`: the World of the run
- `cfg`: the configuration the run deployed (`cpu_cluster`)
- `xs`: the values summarized
"""
from __future__ import annotations

from types import ModuleType
from typing import Any

from cairn.components.ingester import DEFAULTS as INGESTER
from cairn.rt.sim import World
from cairn.versions import role_names, v5, v6

from incidence.score import small_topology

WARM = 300.0  # every ingester has caught up and every rule group has run by then


def stats(xs: list[float]) -> dict[str, float]:
    """The smallest, median and largest of `xs`."""
    xs = sorted(xs)
    return {'min': xs[0], 'median': xs[len(xs) // 2], 'max': xs[-1]}


SCALE = 1000  # Cairn's tenants are Mimir's sizes over 1,000, so a written sample stands for 1,000
CORES = {'ingester': 4.0, 'distributor': 2.0}  # the jsonnet's CPU requests
LOADED = 32  # tenants of the CPU scenarios: about 40% of an ingester's cores in both versions


def cpu_cluster(version: ModuleType) -> dict:
    """The CPU scenarios' cluster, in the shape of v5's write load (`test_v5_scenarios.write_load`): LOADED tenants
    of 60 series, each written by one writer in requests of 2 samples (Prometheus's 2,000 over SCALE), so that a
    request costs what a real one does once the ingesters' per-sample CPU (writes, WAL replay, compaction and
    queries) is SCALE times Mimir's; the parallel pusher's batch is scaled with it. Tenants c00 and c01 span the
    whole ring (shard size 0), so every writer shares ingesters with whoever queries them; c01 reads strongly in
    v6. The other
    tenants, their writers, readers and rules are dropped. Queriers have no CPU model: the question is the
    ingesters' CPU, which writes and queries share in v5.
    `version` is the module of v5 or v6."""
    cfg = small_topology(version.load(), tenants=1)
    for n in [n for n, node in cfg['nodes'].items() if node['role'] in ('writer', 'reader')]:
        del cfg['nodes'][n]
    cfg['tenants'] = {'c%02d' % k: {'active_series': 60, 'churn_per_h': 0.0} for k in range(LOADED)}
    cfg['rules'] = {}
    cfg['overrides'] = {t: {'ingestion_tenant_shard_size': 0} for t in ('c00', 'c01')}
    if version is v6:
        for t in ('c00', 'c01'):
            cfg['overrides'][t]['ingestion_partitions_tenant_shard_size'] = 0
        cfg['overrides']['c01']['ingest_storage_read_consistency'] = 'strong'
    for t in cfg['tenants']:
        cfg['nodes']['writer-' + t] = {'role': 'writer', 'tenant': t,
                                       'params': {'max_samples_per_send': 2, 'idle_timeout': 0.0}}
    for node in cfg['nodes'].values():
        if node['role'] == 'ingester':
            p = node.setdefault('params', {})
            for k in ('cpu_per_sample', 'replay_cpu_per_sample', 'compaction_cpu_per_sample', 'query_cpu_per_sample'):
                p[k] = INGESTER[k] * SCALE
            if version is v6:
                p['ingestion_concurrency_batch_size'] = INGESTER['ingestion_concurrency_batch_size'] / SCALE
    return cfg


def cpus(w: World, cfg: dict) -> None:
    """Give each ingester and distributor of `cfg` its CPU request (CORES) in `w`."""
    for name, node in sorted(cfg['nodes'].items()):
        if node['role'] in CORES:
            w.configure_cpu(name, CORES[node['role']])


def metrics(w: World, name: str, since: float = WARM, **labels: Any) -> list[tuple[str, dict, float]]:
    """The recorded values of the metric `name` in `w` after `since`, with the given `labels`, as (node, labels,
    value)."""
    return [(m[1], m[3], m[4]) for m in w.recorder.metrics
            if m[2] == name and m[0] >= since and all(m[3].get(k) == v for k, v in labels.items())]


def calls(w: World, method: str, since: float = WARM) -> dict[str, int]:
    """RPCs of `method` in `w` after `since`, counted by the caller's role prefix."""
    out: dict[str, int] = {}
    for c in w.recorder.calls:
        if c[0] >= since and c[3] == method:
            caller = c[1].rstrip('0123456789').split('-zone-')[0]
            out[caller] = out.get(caller, 0) + 1
    return out


def pct(xs: list[float], q: float) -> float:
    """The `q` quantile of `xs`: the sorted value at index floor(q n), capped at the last, rounded to 0.1 ms."""
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 4)


WINDOW = (600.0, 900.0)  # the heavy queries start at the first and are measured until the second, in seconds


def window_world(seed: int) -> World:
    """A World seeded with `seed` that keeps spans and metrics only from WINDOW[0] on the nodes' wall clocks, which is
    what heavy_queries reads; the warm-up before it then costs no memory and the numbers are the same."""
    w = World(seed=seed)
    w.recorder.since = WINDOW[0]
    return w


def heavy_queries(args: tuple[int, int, int]) -> dict:
    """v5 or v6 (`cpu_cluster`) with `heavy` extra readers of tenant c00, each asking for its last hour every second,
    from 600 s; a probe reads c01 every 2 s (strongly in v6; v5 has no such level). Both tenants span every ingester.
    Returns, over 600 s to 900 s: the ingesters' CPU use, the writers' push latencies (their client spans), the
    ingesters' strong-read waits (v6: the consumption lag the probe meets), the probe's latency, and the heavy
    readers' answers and failures.
    `args` is (seed, version, heavy), one cell of T12."""
    seed, version, heavy = args
    mod = v5 if version == 5 else v6
    cfg = cpu_cluster(mod)
    cfg['nodes']['probe'] = {'role': 'reader', 'tenant': 'c01', 'params': {'interval': 2.0, 'range_s': 300.0}}
    w = window_world(seed)
    d = mod.deploy_sim(w, cfg)
    cpus(w, cfg)
    w.run(until=WINDOW[0])
    ingesters = role_names(cfg, 'ingester')
    used = {n: w.cpu_stats(n)['usage'] for n in ingesters}
    for k in range(heavy):
        name = 'heavy%d' % k
        cfg['nodes'][name] = {'role': 'reader', 'tenant': 'c00', 'params': {'interval': 1.0, 'range_s': 3600.0}}
        d[name] = mod.start_outside(d, w.node(name), name)
    w.run(until=WINDOW[1])
    busy = [round((w.cpu_stats(n)['usage'] - used[n]) / (WINDOW[1] - WINDOW[0]) / CORES['ingester'], 3) for n in ingesters]
    pushes = [sp['end'] - sp['start'] for sp in w.recorder.spans
              if sp['name'] == 'push' and sp['kind'] == 'client' and sp['node'].startswith('writer') and sp['start'] >= WINDOW[0]]
    waits = [x[2] for x in metrics(w, 'cortex_ingest_storage_strong_consistency_wait_duration_seconds', since=WINDOW[0])
             if x[0].startswith('ingester')]
    probe = d['probe'].stats
    out = {'seed': seed, 'version': version, 'heavy': heavy, 'ingester_busy': stats(busy), 'pushes': len(pushes),
           'push_p50_s': pct(pushes, 0.5), 'push_p99_s': pct(pushes, 0.99), 'push_max_s': round(max(pushes), 4),
           'strong_wait_p50_s': pct(waits, 0.5) if waits else None,
           'strong_wait_p99_s': pct(waits, 0.99) if waits else None,
           'probe_p50_s': pct(probe['latency'][-150:], 0.5), 'probe_p99_s': pct(probe['latency'][-150:], 0.99),
           'probe_failed': sum(probe['failed'].values()),  # integer sum
           'heavy_ok': sum(d['heavy%d' % k].stats['ok'] for k in range(heavy)),  # integer sum
           'heavy_failed': sum(sum(d['heavy%d' % k].stats['failed'].values()) for k in range(heavy))}  # integer sum
    w.end()
    assert w.errors == [], w.errors[:2]
    return out
