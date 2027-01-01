"""Part 4: Definition 12's splitting frontier, exactly.

A cell is an M/M/n queue: Poisson arrivals, n servers, exponential service of mean 1, so its load A is in servers.
It is staffed with the fewest servers whose Erlang C probability of waiting meets a target, and an even split of a
load A into k cells needs k of those cells at load A/k. Halfin and Whitt's square-root rule approximates the spare
servers of one cell by beta * sqrt(A), with the probability of waiting `halfin_whitt_wait(beta)`.

  erlang_c(n, A)                the probability that an arrival waits, from Erlang B's recursion
  halfin_whitt_wait(beta)       1 / (1 + beta Phi(beta) / phi(beta)), the target the square-root rule meets
  servers_for(A, alpha)         the fewest servers with erlang_c(n, A) <= alpha
  headroom(A, k, alpha)         the spare servers of an even split into k cells, k * (servers_for(A/k) - A/k)
  simulated_wait(n, A, service, customers, seed)  a seeded first-come first-served queue with n servers, service
      exponential ('exp') or lognormal with coefficient of variation 2 ('lognormal'), both of mean 1: the share of
      arrivals that waited, its standard error from 20 batch means (successive waits are correlated), and the
      mean wait
  heavy_tail(n, A, customers, seeds)  lognormal against exponential service in one cell over several seeds, each seed
      driving both: the pooled ratio of mean waits, the lowest and highest ratio of a single seed, and the mean rise
      in the share that waited. The mean wait under lognormal service is a heavy-tailed estimate (its residual
      service moment E[S^3] is about 125 at CV 2), so one seed can land on either side of the pooled ratio.

Shared parameters:
- `A`: the offered load, in servers (arrival rate over a service time of mean 1)
- `alpha`: the target probability that an arrival waits
- `n`: the servers of one cell
- `service`: the service time distribution, 'exp' or 'lognormal', both of mean 1
- `customers`: the arrivals of one seeded run
- `seeds`: the seeds of the runs, one run each
- `seed`: the seed of the run or of its random draws
"""
from __future__ import annotations

import heapq
import math
import random

LOGNORMAL_CV = 2.0
BATCHES = 20  # waits are autocorrelated, so the standard error comes from batch means


def erlang_c(n: int, A: float) -> float:
    """P(wait) for M/M/n at load A; 1 when A >= n."""
    if n < 1 or A <= 0:
        raise ValueError('need n >= 1 and A > 0')
    if A >= n:
        return 1.0
    b = 1.0
    for k in range(1, n + 1):
        b = A * b / (k + A * b)
    return n * b / (n - A * (1 - b))


def halfin_whitt_wait(beta: float) -> float:
    """The probability of waiting the square-root rule meets with multiplier beta, in the heavy-traffic limit."""
    big = 0.5 * (1 + math.erf(beta / math.sqrt(2)))
    small = math.exp(-beta * beta / 2) / math.sqrt(2 * math.pi)
    return 1 / (1 + beta * big / small)


def servers_for(A: float, alpha: float) -> int:
    """The fewest servers that keep the probability of waiting at or below alpha."""
    if not 0 < alpha < 1:
        raise ValueError('alpha must be in (0, 1)')
    n = math.floor(A) + 1
    while erlang_c(n, A) > alpha:
        n += 1
    return n


def headroom(A: float, k: int, alpha: float) -> float:
    """Spare servers of k equal cells sharing load A, each staffed exactly."""
    return k * (servers_for(A / k, alpha) - A / k)


def simulated_wait(n: int, A: float, service: str, customers: int, seed: int) -> dict:
    """One seeded run of `customers` arrivals at rate A through n servers, first come first served."""
    if service not in ('exp', 'lognormal'):
        raise ValueError('service must be exp or lognormal, got %r' % service)
    rng = random.Random(seed)
    sigma = math.sqrt(math.log(1 + LOGNORMAL_CV ** 2))
    mu = -sigma * sigma / 2
    free = [0.0] * n
    t, total_wait = 0.0, 0.0
    warm, size = customers // 10, customers // BATCHES
    batches = [0] * BATCHES
    for i in range(warm + size * BATCHES):
        t += rng.expovariate(A)
        start = max(t, free[0])
        dur = rng.expovariate(1.0) if service == 'exp' else rng.lognormvariate(mu, sigma)
        heapq.heapreplace(free, start + dur)
        if i >= warm:
            batches[(i - warm) // size] += start > t
            total_wait += start - t
    means = [b / size for b in batches]
    p = math.fsum(means) / BATCHES
    var = math.fsum((m - p) ** 2 for m in means) / (BATCHES - 1)
    return {'wait': p, 'se': math.sqrt(var / BATCHES), 'mean_wait': total_wait / (size * BATCHES)}


def heavy_tail(n: int, A: float, customers: int, seeds: tuple[int, ...]) -> dict:
    """Lognormal against exponential service in one cell of n servers at load A, both drawn with each seed."""
    if not seeds:
        raise ValueError('need at least one seed')
    runs = [(simulated_wait(n, A, 'exp', customers, s), simulated_wait(n, A, 'lognormal', customers, s)) for s in seeds]
    ratios = [g['mean_wait'] / e['mean_wait'] for e, g in runs]
    return {'ratio': math.fsum(g['mean_wait'] for _, g in runs) / math.fsum(e['mean_wait'] for e, _ in runs),
            'low': min(ratios), 'high': max(ratios), 'rise': math.fsum(g['wait'] - e['wait'] for e, g in runs) / len(runs),
            'seeds': len(runs)}
