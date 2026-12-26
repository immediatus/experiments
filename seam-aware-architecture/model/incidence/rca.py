"""Blame under media faults (Milestone 9, T14): the anomaly a dashboard shows of each component, and three rankers.

  anomalies(spans, roles, fault_at, fault_end)  per component (role), in 10-second windows from 10 minutes before the
      fault to its end, the p99 duration and the count of failed spans among the spans its processes emit, served and
      sent; each a z-score against the windows before the fault, the spread floored (5% of the mean duration or 1 ms,
      one failure) so that a quiet baseline does not turn noise into anomaly; a component's anomaly is the largest
      z-score of either after the fault, 0 when it rises in neither (ruling M9-g). Unclosed spans and memberlist's
      (which Mimir does not trace) are left out; workload drivers and media servers are not components.
  random_walk(drawing, a)   the MonitorRank family on a trace graph: a walker moves from a component to the ones it calls
      in proportion to their anomaly, back to its callers at a tenth of theirs, stays in proportion to how far its
      own anomaly exceeds its callees', and restarts with probability 0.15 in proportion to anomaly; components by
      the stationary share, ties by name
  magnitude(a)              components by anomaly, ties by name
  register_rule(register, a) media by the mean anomaly of their parties, then by how many parties are above the
      threshold, then by name (ruling M9-i)
  fault_run(fault, seed, at, duration)  one v6 run in the small topology with one fault of tally.scenario.faults; the
      anomalies over the baseline and the fault, each ranker's top three when some component passes the threshold
      (empty lists when none does), and whether each ranker's first pick names the fault's target: a party of the
      faulty medium for the node rankers, the medium itself for the register rule. The register is the run's truth,
      its media with two or more processes among their parties.
"""
from __future__ import annotations

import math
import os
import pickle

from tally.rt.sim import World
from tally.scenario.faults import FAULTS, inject
from tally.versions import v6

from incidence.instruments import trace_drawing
from incidence.score import small_topology
from incidence.tally import coverage_config
from incidence.truth import incidences, truth

THRESHOLD = 3.0
WINDOW, BASELINE = 10.0, 600.0
RESTART, BACK, ITERATIONS = 0.15, 0.1, 200
GOSSIP_METHODS = frozenset({'ml_packet', 'ml_pushpull'})
ACTORS = frozenset({'writer', 'reader', 'rules-loader'})


def _component(role: str | None) -> bool:
    return (role is not None and role not in ACTORS and role not in ('bucket', 'log-broker', 'consensus')
            and not role.endswith('-cache'))


def _p99(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[max(0, math.ceil(0.99 * len(xs)) - 1)]


def _z(before: list[float], after: list[float], floor: float) -> float:
    if not before or not after:
        return 0.0
    mean = sum(before) / len(before)
    sd = math.sqrt(sum((x - mean) ** 2 for x in before) / len(before))
    return max(0.0, max((x - mean) / max(sd, floor) for x in after))


def anomalies(spans: list[dict], roles: dict[str, str], fault_at: float, fault_end: float) -> dict[str, float]:
    start = fault_at - BASELINE
    n = math.ceil((fault_end - start) / WINDOW)
    cut = round(BASELINE / WINDOW)
    durations: dict[str, list[list[float]]] = {}
    failures: dict[str, list[int]] = {}
    for r in set(roles.values()):
        if _component(r):
            durations[r], failures[r] = [[] for _ in range(n)], [0] * n
    for s in spans:
        r = roles.get(s['node'])
        if s.get('end') is None or s['name'] in GOSSIP_METHODS or r not in durations or not start <= s['start'] < fault_end:
            continue
        w = int((s['start'] - start) // WINDOW)
        durations[r][w].append(s['end'] - s['start'])
        if s['attrs'].get('error'):
            failures[r][w] += 1
    out = {}
    for r in sorted(durations):
        p99 = [_p99(d) if d else None for d in durations[r]]
        before = [x for x in p99[:cut] if x is not None]
        after = [x for x in p99[cut:] if x is not None]
        mean = sum(before) / len(before) if before else 0.0
        out[r] = max(_z(before, after, max(0.05 * mean, 1e-3)),
                     _z([float(x) for x in failures[r][:cut]], [float(x) for x in failures[r][cut:]], 1.0))
    return out


def random_walk(drawing: dict, a: dict[str, float]) -> list[str]:
    ids = sorted(n['id'] for n in drawing['nodes'])
    eps = 1e-6
    score = {i: max(0.0, a.get(i, 0.0)) + eps for i in ids}
    callees = {i: set() for i in ids}
    callers = {i: set() for i in ids}
    for e in drawing['edges']:
        callees[e['from']].add(e['to'])
        callers[e['to']].add(e['from'])
    moves = {}
    for u in ids:
        w = {v: score[v] for v in callees[u]}
        for v in callers[u]:
            w[v] = w.get(v, 0.0) + BACK * score[v]
        w[u] = w.get(u, 0.0) + max(0.0, score[u] - max((score[v] for v in callees[u]), default=0.0))
        total = sum(w.values())
        moves[u] = {v: x / total for v, x in w.items()} if total > 0 else {u: 1.0}
    total = sum(score.values())
    restart = {i: score[i] / total for i in ids}
    pi = dict(restart)
    for _ in range(ITERATIONS):
        nxt = {i: RESTART * restart[i] for i in ids}
        for u in ids:
            for v, p in moves[u].items():
                nxt[v] += (1 - RESTART) * pi[u] * p
        pi = nxt
    return sorted(ids, key=lambda i: (-pi[i], i))


def magnitude(a: dict[str, float]) -> list[str]:
    return sorted(a, key=lambda r: (-a[r], r))


def register_rule(register: dict[str, list[str]], a: dict[str, float]) -> list[str]:
    def key(m: str) -> tuple:
        xs = [a.get(p, 0.0) for p in register[m]]
        return (-sum(xs) / len(xs), -sum(x >= THRESHOLD for x in xs), m)
    return sorted((m for m in register if register[m]), key=key)


def _base(seed: int, at: float, end_offset: float | None, step: float = 3600.0) -> tuple:
    """The deployment run to the start of the fault's baseline, its recorder cleared every `step` seconds, with the
    incidences seen so far."""
    cfg = small_topology(v6.load())
    if end_offset is not None:
        cfg = coverage_config(cfg, end_offset)
    roles = {n: node['role'] for n, node in cfg['nodes'].items()}
    world = World(seed=seed)
    d = v6.deploy_sim(world, cfg)
    rec, incs, t, stop = world.recorder, set(), 0.0, at - BASELINE
    while t < stop:
        t = min(t + step, stop)
        world.run(until=t)
        incs |= incidences(rec.calls, rec.touches, roles)
        for rows in (rec.calls, rec.spans, rec.metrics, rec.keys):
            rows.clear()
    return world, d, cfg, roles, incs


def _fault(base: tuple, fault: str, at: float, duration: float, seed: int) -> dict:
    world, d, cfg, roles, incs = base
    target = inject(world, d, cfg, fault, at, duration)
    rec = world.recorder
    world.run(until=at + duration)
    t = truth(incs | incidences(rec.calls, rec.touches, roles), roles)
    register = {m: sorted(v['parties']) for m, v in t.items() if sum(p['copies'] for p in v['parties'].values()) >= 2}
    a = anomalies(rec.spans, roles, at, at + duration)
    detected = max(a.values(), default=0.0) >= THRESHOLD
    out = {'fault': fault, 'seed': seed, 'target': target, 'anomalies': a, 'detected': detected, 'register': register,
           'walk': [], 'magnitude': [], 'register_rule': []}
    if detected:
        out['walk'] = random_walk(trace_drawing(rec.spans, roles, 'mimir'), a)[:3]
        out['magnitude'] = magnitude(a)[:3]
        out['register_rule'] = register_rule(register, a)[:3]
    kind = FAULTS[fault][1] if fault in FAULTS else ''
    parties = set(register.get(target, [])) if kind == 'medium' else {target}
    out['walk_is_party'] = bool(out['walk']) and out['walk'][0] in parties
    out['magnitude_is_party'] = bool(out['magnitude']) and out['magnitude'][0] in parties
    out['register_names_it'] = bool(out['register_rule']) and out['register_rule'][0] == target
    return out


def _duration(fault: str, duration: float | None) -> float:
    return duration if duration is not None else 300.0 if fault == 'log' else 600.0


def fault_run(fault: str, seed: int, at: float = 1200.0, duration: float | None = None,
              end_offset: float | None = None) -> dict:
    """One fault on its own run: the base to the baseline's start, then the fault injected and run to its end."""
    return _fault(_base(seed, at, end_offset), fault, at, _duration(fault, duration), seed)


def fault_runs(seed: int, faults: tuple[str, ...], at: float = 1200.0, duration: float | None = None,
               end_offset: float | None = None) -> list[dict]:
    """Every fault from one base (Ruling M9-l): the base runs once, then each fault runs in a child forked from it,
    one at a time, so that a long base is paid once per seed. A child equals the straight run of its fault."""
    base = _base(seed, at, end_offset)
    out = []
    for fault in faults:
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:  # the child: run the fault, hand back its result, leave without cleanup
            code = 0
            try:
                os.close(r)
                data = pickle.dumps(_fault(base, fault, at, _duration(fault, duration), seed))
                with os.fdopen(w, 'wb') as f:
                    f.write(data)
            except BaseException:
                code = 1
            os._exit(code)
        os.close(w)
        with os.fdopen(r, 'rb') as f:
            data = f.read()
        _, status = os.waitpid(pid, 0)
        if status != 0 or not data:
            raise RuntimeError('fault %r, seed %d: the child failed (status %d)' % (fault, seed, status))
        out.append(pickle.loads(data))
    return out
