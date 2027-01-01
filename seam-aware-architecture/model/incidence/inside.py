"""Closed forms for the inside of one medium, and the share of a seam's parties a drawing shows (Part 1).

  trapped(rates, A, mu)          a medium whose overflow returns as retries stays full after a trigger:
                                 A * sum(rates) >= mu (Demand Is Not Debt's Trap Condition, summed over copies)
  trap_seam_size(rates, A, mu)   the fewest copies, largest first, whose amplified first attempts reach mu; None if
                                 all of them together do not
  skew_window(n, T)              n copies reread the medium on independent timers of period T, so a change reaches
                                 them at n independent uniform moments in [0, T); they disagree for the range of those
                                 moments, whose mean is T (n - 1) / (n + 1)
  last_pickup(n, T)              the mean moment the last copy has the change: T n / (n + 1)
  simulated_skew(n, T, k, seed)  the same mean range from k seeded draws, as a check on the closed form
  coverage(rows)                 per seam, (parties joined to its node, parties); a medium with no node has none
  shard_overlap(q, s)            two tenants each given s of q instances at random share exactly j of them with
                                 probability C(s, j) C(q - s, s - j) / C(q, s), for j = 0..s (hypergeometric)
  simulated_shard_overlap(...)   the same probabilities from seeded draws of two shards, as a check
  switch_moments(n, T, lead, d)  the moments n copies start using one change, seconds after it is written: on their own
                                 reload timers of period T, and at a stamped moment `lead` seconds later by clocks whose
                                 errors spread evenly over a width d; the lead must cover the reload period
  order_outcomes(conditional)    every interleaving of two copies that check and then write a record, one with an old
                                 plan and one with a new plan that then cleans up old plans: (orders, orders that end
                                 with the record empty, orders that end with the old plan); conditional=True makes each write and the clean-up test the
                                 record itself, inside the step
  retry_queue(rates, A, seed)    a seeded queue with client timeouts and retries after a trigger has filled it with
                                 stale work; per tenant, the share of attempts served within their timeout over the
                                 last quarter of the run; FIFO over one queue, or round robin over a queue per tenant

Shared parameters:
- `rates`: each copy's first-attempt rate
- `amplification`: A, the attempts each first attempt turns into while the medium is full
- `capacity`: mu, the medium's service rate
- `n`: the copies that reread the medium
- `period`: T, the period of their reload timers, in seconds
- `trials`: the seeded draws
- `instances`: q, the instances tenants are sharded over
- `shard`: s, the instances of one tenant's shard
- `seed`: the seed of the run or of its random draws
"""
from __future__ import annotations

import heapq
import itertools
import math
import random
from collections import deque
from math import comb


def trapped(rates: list[float], amplification: float, capacity: float) -> bool:
    """Whether the medium stays full after a trigger: A * sum(rates) >= mu."""
    return amplification * math.fsum(rates) >= capacity


def trap_seam_size(rates: list[float], amplification: float, capacity: float) -> int | None:
    """The fewest copies, largest first, whose amplified first attempts reach mu; None if all of them together do
    not."""
    total = 0.0
    for k, rate in enumerate(sorted(rates, reverse=True), start=1):
        total += rate
        if amplification * total >= capacity - 1e-12:
            return k
    return None


def skew_window(n: int, period: float) -> float:
    """The mean time n copies disagree after a change: T (n - 1) / (n + 1)."""
    return period * (n - 1) / (n + 1)


def last_pickup(n: int, period: float) -> float:
    """The mean moment the last copy has the change: T n / (n + 1)."""
    return period * n / (n + 1)


def simulated_skew(n: int, period: float, trials: int, seed: int) -> float:
    """The mean disagreement window from seeded draws, a check on `skew_window`."""
    rng = random.Random(seed)
    total = 0.0
    for _ in range(trials):
        draws = [rng.random() * period for _ in range(n)]
        total += max(draws) - min(draws)
    return total / trials


def phase_spread(n: int, period: float) -> float:
    """The standard deviation, over arrangements of n timer phases drawn evenly, of the mean disagreement window
    over edits at random times: the window's mean for one arrangement is T - sum(g^2) / T over the circular gaps g,
    and the gaps of n uniform points are Dirichlet, so sum(g^2) has variance T^4 4(n-1) / ((n+1)^2 (n+2) (n+3)).
    T is `period`."""
    return period * (4 * (n - 1) / ((n + 1) ** 2 * (n + 2) * (n + 3))) ** 0.5


def simulated_edit_means(n: int, period: float, edits: int, trials: int, seed: int) -> list[float]:
    """For each trial, one arrangement of n phases drawn evenly over the period and kept, as between restarts, and
    `edits` changes at random times: the mean over the edits of the disagreement window.
    The arrangements are drawn `trials` times from `seed`."""
    rng = random.Random(seed)
    out = []
    for _ in range(trials):
        phases = [rng.random() * period for _ in range(n)]
        total = 0.0
        for _ in range(edits):
            at = rng.random() * period
            waits = [(p - at) % period for p in phases]
            total += max(waits) - min(waits)
        out.append(total / edits)
    return out


def coverage(rows: list[dict]) -> dict:
    """Per seam among the comparison `rows`, (parties joined to its node, parties), and the totals; a medium with no
    node has none."""
    media = {}
    for r in rows:
        if r['seam']:
            media[r['medium']] = (len(r['parties_drawn']) if r['drawn'] == 'node' else 0, r['logical'])
    return {'media': media, 'drawn': sum(d for d, _ in media.values()),  # integer sum
            'parties': sum(p for _, p in media.values()), 'seams': len(media)}  # integer sum


def shard_overlap(instances: int, shard: int) -> list[float]:
    """The probability that two shards of s among q instances share exactly j of them, for j = 0..s
    (hypergeometric)."""
    total = comb(instances, shard)
    return [comb(shard, j) * comb(instances - shard, shard - j) / total for j in range(shard + 1)]


def simulated_shard_overlap(instances: int, shard: int, trials: int, seed: int) -> list[float]:
    """The same probabilities from seeded draws of two shards, a check on `shard_overlap`."""
    rng = random.Random(seed)
    pool = range(instances)
    counts = [0] * (shard + 1)
    for _ in range(trials):
        counts[len(set(rng.sample(pool, shard)) & set(rng.sample(pool, shard)))] += 1
    return [c / trials for c in counts]


OLD, NEW, MANY_OLDER = 1, 3, 2  # plan generations; the clean-up deletes plans at least MANY_OLDER below the new one


def order_outcomes(conditional: bool) -> tuple[int, int, int]:
    """The record starts holding plan 0. Copy one checks, then writes plan OLD; copy two checks, then writes plan
    NEW, then cleans up. Deleting the plan the record holds empties the endpoint (AWS's summary). With
    `conditional`, each write and the clean-up test the record itself, inside the step. Returns (orders, orders that
    end empty, orders that end with the old plan)."""
    steps = {1: ['check', 'write'], 2: ['check', 'write', 'clean']}
    orders = empty = stale = 0
    for picks in itertools.combinations(range(5), 2):  # the positions of copy one's two steps
        seq = [1 if i in picks else 2 for i in range(5)]
        record, ok, nxt = 0, {}, {1: 0, 2: 0}
        for who in seq:
            step = steps[who][nxt[who]]
            nxt[who] += 1
            plan = OLD if who == 1 else NEW
            held = -1 if record is None else record
            if step == 'check':
                ok[who] = plan > held
            elif step == 'write':
                if (plan > held) if conditional else ok[who]:
                    record = plan
            elif record is not None and record <= NEW - MANY_OLDER and not conditional:
                record = None  # an unconditional clean-up deletes the plan the record holds
        orders += 1
        empty += record is None
        stale += record == OLD
    return orders, empty, stale


def retry_queue(rates: dict[str, float], attempts: int, seed: int, discipline: str = 'fifo', timeout: float = 10.0,
                backlog: int = 100, horizon: float = 10_000.0) -> dict[str, float]:
    """Service takes an exponential time of mean one, so the medium serves one attempt per unit while busy. Each tenant
    sends first attempts as a Poisson stream at its rate. An attempt not served within `timeout` fails and its client
    sends another, up to `attempts` in all; the failed attempt stays queued and is still served, which is the wasted
    work that sustains a trap. At time zero a trigger has left `backlog` stale attempts queued.
    Tenants and their first-attempt `rates` are given by name; `discipline` is 'fifo' over one queue or
    'round-robin' over a queue per tenant, and the run lasts `horizon` units."""
    rng = random.Random(seed)
    tenants = sorted(rates)
    queues = {t: deque() for t in (tenants if discipline == 'round-robin' else ['all'])}
    order = list(queues)
    turn = 0
    for k in range(backlog):
        queues[order[k % len(order)]].append({'tenant': None, 'deadline': 0.0, 'n': attempts, 'done': False})
    events, seq = [], itertools.count()

    def push(t, kind, data):
        heapq.heappush(events, (t, next(seq), kind, data))

    def enqueue(now, tenant, n):
        a = {'tenant': tenant, 'deadline': now + timeout, 'n': n, 'done': False, 'failed': False}
        queues[tenant if discipline == 'round-robin' else 'all'].append(a)
        push(a['deadline'], 'timeout', a)

    for t in tenants:
        push(rng.expovariate(rates[t]), 'arrive', t)
    busy, served, ok = False, {t: 0 for t in tenants}, {t: 0 for t in tenants}
    tail = 0.75 * horizon
    while events:
        now, _, kind, data = heapq.heappop(events)
        if now > horizon:
            break
        if kind == 'arrive':
            enqueue(now, data, 1)
            push(now + rng.expovariate(rates[data]), 'arrive', data)
        elif kind == 'timeout':
            if not data['done'] and not data['failed']:
                data['failed'] = True
                if data['n'] < attempts:
                    enqueue(now, data['tenant'], data['n'] + 1)
        else:
            busy = False
            data['done'] = True
            if data['tenant'] is not None and now >= tail:
                served[data['tenant']] += 1
                ok[data['tenant']] += not data['failed'] and now <= data['deadline']
        if not busy:
            for _ in range(len(order)):
                q = queues[order[turn % len(order)]]
                turn += 1
                if q:
                    push(now + rng.expovariate(1.0), 'finish', q.popleft())
                    busy = True
                    break
            if discipline != 'round-robin':
                turn = 0
    return {t: ok[t] / served[t] if served[t] else 0.0 for t in tenants}


def switch_moments(n: int, period: float, lead: float, clock_spread: float, seed: int) -> tuple[list[float], list[float]]:
    """Each copy picks the change up at a uniform moment of its reload period. Stamped with a moment `lead` seconds
    after the write, each copy switches when its own clock shows that moment, which happens at lead plus its clock's
    error; the errors are uniform over clock_spread. A lead shorter than the period could reach a copy late.
    Returns the n moments under each scheme."""
    if lead < period:
        raise ValueError('the lead %.3f s is shorter than the reload period %.3f s' % (lead, period))
    rng = random.Random(seed)
    reload = [rng.random() * period for _ in range(n)]
    stamped = [lead + rng.random() * clock_spread for _ in range(n)]
    return reload, stamped
