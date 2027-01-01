"""Measurement functions for the series' public-data sections.

- Surge sizes cut from a per-minute demand series: a surge starts at a minute whose demand reaches `threshold`
  times the mean of the `window` minutes before it, when that mean is at least `floor`; it lasts while demand stays
  at or above `threshold` times that baseline, and its size is the peak over the baseline. Minutes inside a surge
  do not start another, so each excursion counts once.
- The Pareto tail fit of Clauset, Shalizi and Newman (2009): the maximum-likelihood exponent above a cutoff,
  with the cutoff chosen to minimize the Kolmogorov-Smirnov distance between the data above it and the fit, and
  an interval from resampling whole groups (applications), since surges of one application are not independent.
- The steady-load rest band of Part 1 read the other way: for a horizontal target, the usage ratios q
  (percentile over mean) at which a horizontal and a vertical autoscaler on one CPU metric can both rest.
- Kubernetes label-selector matching, for the chart census.

Shared parameters:
- xmin: the cutoff above which a Pareto tail is fitted, in the unit of the sizes
- ks: surge sizes, multiples of a baseline
- tail: the sizes at or above xmin
- seed: the seed of a random.Random the function makes
- resamples: bootstrap or goodness-of-fit samples drawn
- margin: the vertical recommender's safety margin over its percentile (0.15)
- tol: the horizontal autoscaler's tolerance, a fraction (0.1)
- q: the percentile-to-mean ratio of per-pod usage
"""
from __future__ import annotations

import bisect
import math
import random

from draws import pareto_draw
from formulas_signal import equilibrium_band
from formulas_time import pareto_mle as _pareto_mle


def surges(x: list[float], window: int = 60, floor: float = 10, threshold: float = 2.0) -> list[float]:
    """The surge sizes in a per-minute series: each run of minutes at `threshold` or more times the mean of the
    `window` minutes before it, when that mean is at least `floor`, as its peak over that mean. x is the series, one
    demand per minute."""
    out, n = [], len(x)
    if n <= window:
        return out
    s, t = math.fsum(x[:window]), window
    while t < n:
        b = s / window
        if b >= floor and x[t] >= threshold * b:
            peak, u = x[t], t
            while u < n and x[u] >= threshold * b:
                peak = max(peak, x[u])
                u += 1
            out.append(peak / b)
            for v in range(t, u):
                s += x[v] - x[v - window]
            t = u
            continue
        s += x[t] - x[t - window]
        t += 1
    return out


def pareto_mle(ks: list[float], xmin: float) -> float:
    """The maximum-likelihood tail exponent of the sizes at or above xmin (formulas_time.pareto_mle on that tail)."""
    return _pareto_mle([k for k in ks if k >= xmin], xmin)


def ks_distance(tail: list[float], xmin: float, a: float) -> float:
    """The Kolmogorov-Smirnov distance between a sorted tail and the Pareto law with exponent a above xmin: the largest
    |(i + 1) / m - F(k_i)|. Over a run of equal sizes F is constant and (i + 1) / m rises, so the largest lies at one
    of the run's two ends, and only those are evaluated, by the same expression, so the distance is the same to the bit."""
    m = len(tail)
    best, i = 0.0, 0
    while i < m:
        k = tail[i]
        j = bisect.bisect_right(tail, k, i)  # the run of k is tail[i:j]
        law = 1 - (xmin / k) ** a
        best = max(best, abs((i + 1) / m - law), abs(j / m - law))
        i = j
    return best


def pareto_fit(ks: list[float], min_tail: int = 50, candidates: int = 200) -> dict:
    """The exponent, cutoff, tail size and distance of the Kolmogorov-Smirnov-optimal Pareto tail. ks are the sizes;
    every distinct size up to the min_tail largest is a candidate cutoff, about `candidates` of them tried
    evenly."""
    ks = sorted(ks)
    distinct = sorted(set(ks))[:-min_tail]
    step = max(1, len(distinct) // candidates)
    best = None
    for xmin in distinct[::step]:
        lo = _first_at_least(ks, xmin)
        tail = ks[lo:]
        if len(tail) < min_tail:
            break
        a = len(tail) / math.fsum(math.log(k / xmin) for k in tail)
        d = ks_distance(tail, xmin, a)
        if best is None or d < best['ks']:
            best = {'xmin': xmin, 'a': a, 'tail': len(tail), 'ks': d}
    return best


def _first_at_least(sorted_values: list[float], x: float) -> int:
    """The index of the first value at least x in a sorted list (a binary search)."""
    lo, hi = 0, len(sorted_values)
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_values[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def cluster_bootstrap(groups: list[list[float]], xmin: float, resamples: int = 200, seed: int = 0,
                      level: float = 0.95) -> tuple[float, float]:
    """A percentile interval for the exponent above xmin, resampling whole groups with replacement. groups holds the
    sizes of each group, and level is the interval's coverage."""
    rng = random.Random(seed)
    tails = [[k for k in g if k >= xmin] for g in groups]
    est = []
    for _ in range(resamples):
        n, s = 0, 0.0
        for _ in range(len(tails)):
            g = tails[rng.randrange(len(tails))]
            n += len(g)
            s += math.fsum(math.log(k / xmin) for k in g)
        if n and s > 0:
            est.append(n / s)
    est.sort()
    cut = int(round((1 - level) / 2 * len(est)))
    return est[cut], est[len(est) - 1 - cut]


def rest_ratio_range(target: float, margin: float = 0.15, tol: float = 0.1) -> tuple[float, float]:
    """The usage ratios q for which a horizontal target rests on a steady load: the inverse reading of
    equilibrium_band, whose edges are v / (1 + tol) and v / (1 - tol) with v = 1 / ((1 + m) q)."""
    lo_edge, hi_edge = equilibrium_band(margin, 1.0, tol)
    return lo_edge / target, hi_edge / target


def band_rests(target: float, q: float, margin: float = 0.15, tol: float = 0.1) -> bool:
    """Whether a target lies in the equilibrium band of formulas_signal.equilibrium_band."""
    lo, hi = equilibrium_band(margin, q, tol)
    return lo <= target <= hi


def selector_matches(sel: dict | None, labels: dict) -> bool:
    """Kubernetes label-selector semantics; an absent or empty selector matches everything. sel is a selector with
    matchLabels and matchExpressions, labels a pod's labels as a dict."""
    if not sel:
        return True
    for k, v in (sel.get('matchLabels') or {}).items():
        if labels.get(k) != v:
            return False
    for e in sel.get('matchExpressions') or []:
        k, op, vals = e.get('key'), e.get('operator'), e.get('values') or []
        if op == 'In' and labels.get(k) not in vals:
            return False
        if op == 'NotIn' and k in labels and labels[k] in vals:
            return False
        if op == 'Exists' and k not in labels:
            return False
        if op == 'DoesNotExist' and k in labels:
            return False
    return True


def pareto_gof(tail: list[float], xmin: float, resamples: int = 200, seed: int = 0) -> float:
    """The goodness-of-fit p-value of a Pareto law above a fixed cutoff: the share of samples drawn from the fitted law,
    each refitted, whose Kolmogorov-Smirnov distance from their own fit is at least the data's. Holding the cutoff fixed
    makes the test less strict than Clauset, Shalizi and Newman's, which also refits the cutoff."""
    data = sorted(k for k in tail if k >= xmin)
    a = len(data) / math.fsum(math.log(k / xmin) for k in data)
    d0 = ks_distance(data, xmin, a)
    rng = random.Random(seed)
    worse = 0
    for _ in range(resamples):
        s = sorted(pareto_draw(rng, a, xmin) for _ in data)
        b = len(s) / math.fsum(math.log(k / xmin) for k in s)
        if ks_distance(s, xmin, b) >= d0:
            worse += 1
    return worse / resamples


def _log_tail(lx: float, mu: float, sd: float) -> float:
    """log P(Z > (lx - mu) / sd) for a standard normal Z, accurate far into the tail."""
    t = (lx - mu) / sd
    if t < 30:
        return math.log(0.5 * math.erfc(t / math.sqrt(2)))
    return -t * t / 2 - math.log(t * math.sqrt(2 * math.pi)) + math.log(1 - 1 / t ** 2 + 3 / t ** 4)


def _golden(f, a: float, b: float, steps: int = 60) -> float:
    """The maximum of a unimodal function on [a, b] by golden-section search."""
    g = (math.sqrt(5) - 1) / 2
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(steps):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = f(d)
    return (a + b) / 2


def lognormal_compare(tail: list[float], xmin: float) -> dict:
    """Vuong's likelihood-ratio test of a Pareto law against a lognormal truncated at the same cutoff, both fitted by
    maximum likelihood (the lognormal by profiling its scale). Positive z favors the Pareto law. 'edge' is true when
    the lognormal's best location runs to the search bound, where a lognormal becomes a power law and the two laws
    cannot be told apart by this test."""
    logs = [math.log(k) for k in tail if k >= xmin]
    lx, n = math.log(xmin), len(logs)
    s1 = math.fsum(logs)

    def ll(mu, sd):
        return -s1 - n * math.log(sd * math.sqrt(2 * math.pi)) - n * _log_tail(lx, mu, sd) - math.fsum((v - mu) ** 2 for v in logs) / (2 * sd * sd)
    lo_mu = lx - 40

    def profile(log_sd):
        sd = math.exp(log_sd)
        mu = _golden(lambda m: ll(m, sd), lo_mu, lx + 10)
        return ll(mu, sd), mu, sd
    best = profile(_golden(lambda v: profile(v)[0], math.log(0.05), math.log(10)))
    _, mu, sd = best
    a = n / math.fsum(v - lx for v in logs)
    lt = _log_tail(lx, mu, sd)
    diff = [(math.log(a) + a * lx - (a + 1) * v) - (-v - math.log(sd * math.sqrt(2 * math.pi)) - lt - (v - mu) ** 2 / (2 * sd * sd))
            for v in logs]
    m = math.fsum(diff) / n
    s = math.sqrt(math.fsum((x - m) ** 2 for x in diff) / n)
    z = m * math.sqrt(n) / s if s > 0 else 0.0
    return {'a': a, 'mu': mu, 'sd': sd, 'lr': math.fsum(diff), 'z': z, 'p': math.erfc(abs(z) / math.sqrt(2)), 'edge': mu < lo_mu + 1}
