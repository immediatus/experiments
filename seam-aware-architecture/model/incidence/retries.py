"""Part 4: nested retries.

A request passes k hops. Hop j makes up to a_j attempts on the hop below and retries only when an attempt fails, so a
call into hop j fails only when all its attempts fail. Each attempt at the last hop fails independently with
probability p. A call into the hop above the last then fails with probability p^(a_k), and so on up, and the expected
attempts per call at each hop, (1 - f^a) / (1 - f) for a failure probability f, multiply to a telescoping product:

  expected_attempts(p, attempts)   (1 - p^A) / (1 - p) with A the product of the attempts, A when p = 1
  budget_bound(beta, hops)         (1 + beta)^hops: the most attempts per request that reach the last hop when every
                                   hop retries only while its retries stay within beta times its calls
  simulate_chain(p, attempts, requests, seed, budget)  seeded requests through the chain, with an optional budget
      share per hop: the mean attempts at the last hop per request, its standard error, and the share that succeeded

Shared parameters:
- `p`: the probability that one attempt at the last hop fails
- `attempts`: the most attempts each hop makes, from the top hop down
- `seed`: the seed of the run or of its random draws
"""
from __future__ import annotations

import math
import random


def expected_attempts(p: float, attempts: list[int]) -> float:
    """Expected attempts at the last hop per request."""
    if not 0 <= p <= 1:
        raise ValueError('p must be in [0, 1]')
    product = math.prod(attempts)
    if p == 1:
        return float(product)
    return (1 - p ** product) / (1 - p)


def budget_bound(beta: float, hops: int) -> float:
    """Attempts at the last hop per request with a retry budget of share `beta` at each of `hops`."""
    return (1 + beta) ** hops


def simulate_chain(p: float, attempts: list[int], requests: int, seed: int, budget: float | None = None) -> dict:
    """Seeded requests; with a budget, hop j retries only while its retries + 1 <= budget * its calls."""
    rng = random.Random(seed)
    calls = [0] * len(attempts)
    retries = [0] * len(attempts)
    bottom = [0]

    def call(j: int) -> bool:
        calls[j] += 1
        for i in range(attempts[j]):
            if i > 0:
                if budget is not None and retries[j] + 1 > budget * calls[j]:
                    return False
                retries[j] += 1
            if j == len(attempts) - 1:
                bottom[0] += 1
                ok = rng.random() >= p
            else:
                ok = call(j + 1)
            if ok:
                return True
        return False

    per, wins = [], 0
    for _ in range(requests):
        before = bottom[0]
        wins += call(0)
        per.append(bottom[0] - before)
    mean = sum(per) / requests  # integer sum
    var = math.fsum((x - mean) ** 2 for x in per) / (requests - 1)
    return {'mean': mean, 'se': math.sqrt(var / requests), 'success': wins / requests}
