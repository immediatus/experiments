"""Blame under media faults (Milestone 9, T14): the anomaly a dashboard shows of each component, and three rankers.

  anomalies(spans, roles, fault_at, fault_end, baseline)  per component (role), in 10-second windows from 10 minutes
      before the fault to its end, the p99 duration and the count of failed spans among the spans its processes emit,
      served and sent; each a z-score against the windows before the fault, the spread floored (5% of the mean
      duration or 1 ms, one failure) so that a quiet baseline does not turn noise into anomaly; a component's anomaly
      is the largest z-score of either after the fault, its loudest window as a dashboard shows it, 0 when it rises in
      neither or had no span before (ruling M9-g; an hour's baseline and a persistence rule were tried 2026-12-26 and
      withdrawn, see the note). Unclosed spans and memberlist's
      (which Mimir does not trace) are left out; workload drivers and media servers are not components.
  random_walk(drawing, a)   the MonitorRank family on a trace graph: a walker moves from a component to the ones it calls
      in proportion to their anomaly, back to its callers at a tenth of theirs, stays in proportion to how far its
      own anomaly exceeds its callees', and restarts with probability 0.15 in proportion to anomaly; components by
      the stationary share, ties by name
  magnitude(a)              components by anomaly, ties by name
  register_rule(register, a) media by the mean anomaly of their parties, then by how many parties are above the
      threshold, then by name (ruling M9-i)
  fault_run(fault, seed, at, duration)  one v6 run in the small topology with one fault of cairn.scenario.faults; up to
      the baseline the recorder keeps only calls and the tap, which leaves the run unchanged; the anomalies over the
      baseline and the fault, each ranker's top three when some component passes the threshold
      (empty lists when none does), and whether each ranker's first pick names the fault's target: a party of the
      faulty medium for the node rankers, the medium itself for the register rule. The register is the run's truth,
      its media with two or more processes among their parties.

Shared parameters:
- `a`: component role -> its anomaly, as `anomalies` returns it
- `seed`: the seed of the run
- `at`: the moment the fault starts, in seconds
- `duration`: how long the fault lasts, by default 300 s for the log and 600 s otherwise
- `end_offset`: seconds before now that the coverage panel's window ends (`coverage_config`); None keeps the
  small topology's readers as they are
- `baseline`: the seconds before the fault that the z-scores are measured against
"""
from __future__ import annotations

import gc
import math
import os
import pickle
import traceback
from collections.abc import Callable

from cairn.rt.sim import World
from cairn.scenario.faults import FAULTS, inject
from cairn.versions import v6

from incidence.cairn import component, coverage_config
from incidence.instruments import trace_drawing
from incidence.score import small_topology
from incidence.truth import incidences, truth

THRESHOLD = 3.0
WINDOW, BASELINE = 10.0, 600.0
LEAD = 1.0  # the base stops this long before the fault, so that every fault is scheduled ahead of the clock
RESTART, BACK, ITERATIONS = 0.15, 0.1, 200
GOSSIP_METHODS = frozenset({'ml_packet', 'ml_pushpull'})


def _p99(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[max(0, math.ceil(0.99 * len(xs)) - 1)]


def _z(before: list[float], after: list[float], floor: Callable[[float], float]) -> float:
    """The largest z-score of the after-windows against the baseline windows, the spread at least floor(mean); 0 when
    either side has no window or none rises."""
    if not before or not after:
        return 0.0
    mean = math.fsum(before) / len(before)
    spread = max(math.sqrt(math.fsum((x - mean) ** 2 for x in before) / len(before)), floor(mean))
    return max(0.0, max((x - mean) / spread for x in after))


def anomalies(spans: list[dict], roles: dict[str, str], fault_at: float, fault_end: float,
              baseline: float = BASELINE) -> dict[str, float]:
    """Each component's anomaly from `spans`, given `roles` (node -> role), for the fault from `fault_at` to
    `fault_end` (see the module docstring)."""
    start = fault_at - baseline
    n = math.ceil((fault_end - start) / WINDOW)
    cut = round(baseline / WINDOW)
    durations: dict[str, list[list[float]]] = {}
    failures: dict[str, list[int]] = {}
    for r in sorted(set(roles.values())):
        if component(r):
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
        fails = [float(x) for x in failures[r]]
        out[r] = max(_z([x for x in p99[:cut] if x is not None], [x for x in p99[cut:] if x is not None],
                        lambda m: max(0.05 * m, 1e-3)),
                     _z(fails[:cut], fails[cut:], lambda m: 1.0))
    return out


def random_walk(drawing: dict, a: dict[str, float]) -> list[str]:
    """The components of the trace graph `drawing` ranked by the walker's stationary share."""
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
        total = math.fsum(w.values())
        moves[u] = {v: x / total for v, x in w.items()} if total > 0 else {u: 1.0}
    total = math.fsum(score.values())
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
    """The components ranked by anomaly, ties by name."""
    return sorted(a, key=lambda r: (-a[r], r))


def register_rule(register: dict[str, list[str]], a: dict[str, float]) -> list[str]:
    """The media of `register` (medium -> its parties) ranked by the mean anomaly of their parties, then by how many
    of them pass THRESHOLD, then by name."""
    def key(m: str) -> tuple:
        xs = [a.get(p, 0.0) for p in register[m]]
        return (-math.fsum(xs) / len(xs), -sum(x >= THRESHOLD for x in xs), m)
    return sorted((m for m in register if register[m]), key=key)


def _base(seed: int, at: float, end_offset: float | None, baseline: float, step: float = 3600.0) -> tuple:
    """The deployment run to just before the fault: up to the baseline with the recorder keeping only calls and the
    tap (spans, metrics and keys off, which leaves the run unchanged), its calls read for incidences and cleared every
    `step` seconds; then the baseline with everything recorded, which every fault forked from it shares."""
    if not 0.0 < baseline <= at - LEAD:
        raise ValueError('baseline %r must fit before the fault at %r' % (baseline, at))
    cfg = small_topology(v6.load())
    if end_offset is not None:
        cfg = coverage_config(cfg, end_offset)
    roles = {n: node['role'] for n, node in cfg['nodes'].items()}
    world = World(seed=seed)
    d = v6.deploy_sim(world, cfg)
    rec, incs, t, stop = world.recorder, set(), 0.0, at - baseline
    rec.detail = False
    while t < stop:
        t = min(t + step, stop)
        world.run(until=t)
        incs |= incidences(rec.calls, rec.touches, roles)
        rec.calls.clear()
    rec.detail = True
    world.run(until=at - LEAD)
    return world, d, cfg, roles, incs


def _fault(base: tuple, fault: str, at: float, duration: float, seed: int, baseline: float) -> dict:
    world, d, cfg, roles, incs = base
    target = inject(world, d, cfg, fault, at, duration)
    rec = world.recorder
    world.run(until=at + duration)
    t = truth(incs | incidences(rec.calls, rec.touches, roles), roles)
    register = {m: sorted(v['parties']) for m, v in t.items() if sum(p['copies'] for p in v['parties'].values()) >= 2}  # integer sum
    a = anomalies(rec.spans, roles, at, at + duration, baseline)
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


def fault_run(fault: str, seed: int, at: float = 4800.0, duration: float | None = None,
              end_offset: float | None = None, baseline: float = BASELINE) -> dict:
    """One fault on its own run: the base to just before the fault, then the fault injected and run to its end.

    `fault` is one of the faults of `inject`."""
    return _fault(_base(seed, at, end_offset, baseline), fault, at, _duration(fault, duration), seed, baseline)


def fault_runs(seed: int, faults: tuple[str, ...], at: float = 4800.0, duration: float | None = None,
               end_offset: float | None = None, baseline: float = BASELINE) -> list[dict]:
    """Every fault from one base (Ruling M9-l): the base runs once, then each fault runs in a child forked from it,
    one at a time, so that a long base is paid once per seed. One at a time because the seeds already run in parallel,
    one process each: children forked together would compete for the same cores and hold a world each. A child equals
    the straight run of its fault. The heap
    is frozen while children run, so that their collector does not copy every inherited page, and a child's error
    comes back with its traceback.
    Each of `faults` gives one result, in order."""
    base = _base(seed, at, end_offset, baseline)
    out = []
    gc.freeze()
    try:
        for fault in faults:
            r, w = os.pipe()
            pid = os.fork()
            if pid == 0:  # the child: run the fault, hand back its result or its error, leave without cleanup
                code = 0
                try:
                    os.close(r)
                    try:
                        data = pickle.dumps(('ok', _fault(base, fault, at, _duration(fault, duration), seed, baseline)))
                    except Exception:  # noqa: BLE001 - the parent raises it, with this traceback
                        data = pickle.dumps(('error', traceback.format_exc()))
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
            tag, value = pickle.loads(data)
            if tag == 'error':
                raise RuntimeError('fault %r, seed %d: the child raised\n%s' % (fault, seed, value))
            out.append(value)
    finally:
        gc.unfreeze()
    return out
