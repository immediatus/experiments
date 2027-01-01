"""Part 2: how sure the census is.

  binomial_tail(k, n, p)          P(X >= k) for X ~ Binomial(n, p), summed exactly
  clopper_pearson(k, n, conf)     the exact interval for a share: each end puts (1 - conf)/2 of the binomial in its tail,
                                  found by bisection on the tail (no beta quantiles needed)
  poisson_tail(k, mu)             P(X >= k) for X ~ Poisson(mu)
  poisson_interval(k, conf)       the exact interval for a Poisson mean after k events, by the same bisection
  dispersion(counts)              variance over mean of a list of counts
  kappa(pairs)                    Cohen's kappa for two yes/no raters, pairs of (rater 1, rater 2)
  kappa_draws(pairs, draws, seed) kappa over `draws` resamples of the pairs with replacement, from random.Random(seed)
  kappa_interval(pairs, draws, seed, conf)  the percentile bootstrap interval over those draws

Shared parameters:
- `conf`: the confidence level of the interval
- `pairs`: the two raters' yes/no calls on each item
- `seed`: the seed of the run or of its random draws
"""
from __future__ import annotations

import math
import random


def binomial_tail(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p)."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return min(1.0, math.fsum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1)))


def _bisect(f, lo: float, hi: float) -> float:
    """The root of an increasing f on [lo, hi], to the last bit that changes the midpoint."""
    for _ in range(200):
        mid = (lo + hi) / 2
        if mid in (lo, hi):
            break
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    """Exact interval for a binomial share k/n."""
    if not 0 <= k <= n or n < 1:
        raise ValueError('need 0 <= k <= n and n >= 1')
    tail = (1 - conf) / 2
    lo = 0.0 if k == 0 else _bisect(lambda p: binomial_tail(k, n, p) - tail, 0.0, 1.0)
    hi = 1.0 if k == n else _bisect(lambda p: tail - (1 - binomial_tail(k + 1, n, p)), 0.0, 1.0)
    return lo, hi


def poisson_tail(k: int, mu: float) -> float:
    """P(X >= k) for X ~ Poisson(mu), from the lower sum."""
    if k <= 0:
        return 1.0
    term, lower = math.exp(-mu), 0.0
    for i in range(k):
        lower += term
        term *= mu / (i + 1)
    return max(0.0, 1.0 - lower)


def poisson_interval(k: int, conf: float = 0.95) -> tuple[float, float]:
    """Exact (Garwood) interval for a Poisson mean after k events."""
    if k < 0:
        raise ValueError('need k >= 0')
    tail = (1 - conf) / 2
    top = k + 20 * math.sqrt(k + 1) + 20
    lo = 0.0 if k == 0 else _bisect(lambda m: poisson_tail(k, m) - tail, 0.0, top)
    hi = _bisect(lambda m: tail - (1 - poisson_tail(k + 1, m)), 0.0, top)
    return lo, hi


def dispersion(counts: list[int]) -> float:
    """Sample variance over mean: about 1 for Poisson counts, above 1 when they come in bursts."""
    mean = sum(counts) / len(counts)  # integer sum
    return math.fsum((c - mean) ** 2 for c in counts) / (len(counts) - 1) / mean


def kappa(pairs: list[tuple[bool, bool]]) -> float:
    """Cohen's kappa for two raters' yes/no calls on the same items; 1 when chance agreement is already 1."""
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    p1 = sum(a for a, _ in pairs) / n  # integer sum
    p2 = sum(b for _, b in pairs) / n  # integer sum
    expected = p1 * p2 + (1 - p1) * (1 - p2)
    return (observed - expected) / (1 - expected) if expected < 1 else 1.0


def kappa_draws(pairs: list[tuple[bool, bool]], draws: int, seed: int) -> list[float]:
    """Kappa over `draws` resamples of the items with replacement, each of the original size, sorted."""
    rng = random.Random(seed)
    n = len(pairs)
    return sorted(kappa([pairs[rng.randrange(n)] for _ in range(n)]) for _ in range(draws))


def kappa_interval(pairs: list[tuple[bool, bool]], draws: int, seed: int, conf: float = 0.95) -> tuple[float, float]:
    """Percentile bootstrap interval for kappa over resampled items.

    Resampled `draws` times."""
    values = kappa_draws(pairs, draws, seed)
    tail = (1 - conf) / 2
    return values[int(tail * draws)], values[min(draws - 1, int((1 - tail) * draws))]
