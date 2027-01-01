"""Calibration of the member model against public records: scientific peer review for the sensors and the
aggregation stage, and the IESG's ballots, a public record of engineering design review, for the decision window.

A reviewer's score is s = theta + u + e: theta the proposal's true quality (variance r, the inter-reviewer
reliability measured across independent reviewers), u an error shared by the reviewers of one committee (variance
`shared`, from discussion, anchoring or a shared frame), e private noise (the rest of a unit variance). A binary
judgment is the sign of the score, and it is right when it matches the sign of theta.
"""
import bisect
import math
import random
from statistics import NormalDist, median

from cascades import sequence
from correlation import tetrachoric_from_counts

_N = NormalDist()


def precision_from_icc(r: float) -> float:
    """Probability that one reviewer's yes-or-no judgment matches the truth when the score's reliability is r and
    half the proposals are better than the bar: 1/2 + arcsin(sqrt(r)) / pi (the bivariate normal orthant)."""
    return 0.5 + math.asin(math.sqrt(r)) / math.pi


def committee_reliability(r: float, k: int, shared: float = 0.0) -> float:
    """Correlation between the mean scores of two independent committees of k reviewers: r / (r + shared +
    (1 - r - shared) / k). Without shared error this is the Spearman-Brown formula."""
    return r / (r + shared + (1.0 - r - shared) / k)


def _both_above(t: float, rho: float, steps: int = 4000) -> float:
    """P(X > t, Y > t) for standard normals with correlation rho in [0, 1], as the integral over x > t of
    phi(x) P(Y > t | x), by Simpson's rule on [t, t + 10]; exact at rho = 1."""
    if rho >= 1.0:
        return 1.0 - _N.cdf(t)
    s = math.sqrt(1.0 - rho * rho)
    h = 10.0 / steps

    def f(x):
        return _N.pdf(x) * (1.0 - _N.cdf((t - rho * x) / s))
    total = f(t) + f(t + 10.0)
    for i in range(1, steps):
        total += (4.0 if i % 2 else 2.0) * f(t + i * h)
    return total * h / 3.0


def disagreement(committee_r: float, acceptance: float) -> float:
    """Share of proposals on which two committees whose mean scores correlate at committee_r disagree, when each
    accepts its top `acceptance` share."""
    t = _N.inv_cdf(1.0 - acceptance)
    return 2.0 * (acceptance - _both_above(t, committee_r))


def shared_from_disagreement(r: float, k: int, observed: float, acceptance: float) -> float:
    """The within-committee shared variance that makes committees of k reviewers with reliability r disagree on the
    observed share of proposals when each accepts its top `acceptance` share."""
    lo, hi = 0.0, 0.999
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if disagreement(mid, acceptance) > observed:
            lo = mid
        else:
            hi = mid
    rc = (lo + hi) / 2.0
    return (r / rc - r - (1.0 - r) / k) / (1.0 - 1.0 / k)


def error_correlation(r: float, shared: float, trials: int, seed: int) -> float:
    """Latent (tetrachoric) correlation of two reviewers' errors in one committee, by simulation: each reviewer's
    score is the proposal's merit (variance r, the reliability), the committee's shared error (variance `shared`)
    and their own noise, over `trials` proposals drawn from `seed`."""
    rng = random.Random(seed)
    n = [0, 0, 0, 0]
    s_t, s_u, s_e = math.sqrt(r), math.sqrt(shared), math.sqrt(1.0 - r - shared)
    for _ in range(trials):
        theta = rng.gauss(0.0, s_t)
        u = rng.gauss(0.0, s_u)
        ea = (theta + u + rng.gauss(0.0, s_e) > 0) != (theta > 0)
        eb = (theta + u + rng.gauss(0.0, s_e) > 0) != (theta > 0)
        n[(2 if ea else 0) + (1 if eb else 0)] += 1
    return tetrachoric_from_counts(n[0], n[1], n[2], n[3])


def panel_agreement(sequential: bool, r: float, shared: float, members: int, trials: int, seed: int,
                    precision: float = 0.7) -> tuple[float, float]:
    """Two panels judge the same proposal, each with its own shared error: (mean share of a panel's votes that agree
    with its own majority, share of trials in which the two panels reach the same verdict). Sequential panels vote
    in order with the cascade rule for signals of the given precision; blind panels vote at once. `sequential`
    picks the panel kind, r is a reviewer's reliability, `shared` the shared error variance, `members` the panel
    size, and the `trials` proposals are drawn from `seed`."""
    rng = random.Random(seed)
    s_t, s_u, s_e = math.sqrt(r), math.sqrt(shared), math.sqrt(1.0 - r - shared)
    within = between = 0.0
    for _ in range(trials):
        theta = rng.gauss(0.0, s_t)
        verdicts = []
        for _panel in range(2):
            u = rng.gauss(0.0, s_u)
            signals = [1 if theta + u + rng.gauss(0.0, s_e) > 0 else -1 for _ in range(members)]
            acts = sequence(signals, precision) if sequential else signals
            verdict = 1 if sum(acts) > 0 else -1  # integer sum
            within += sum(1 for a in acts if a == verdict) / members
            verdicts.append(verdict)
        between += verdicts[0] == verdicts[1]
    return within / (2 * trials), between / trials


def log_slope(xs: list[float], ys: list[float]) -> float:
    """The least-squares slope of log y on log x over the pairs of xs and ys: the exponent of a power law y = a x^b
    fitted to positive pairs."""
    lx = [math.log(x) for x in xs]
    ly = [math.log(y) for y in ys]
    mx, my = math.fsum(lx) / len(lx), math.fsum(ly) / len(ly)
    return math.fsum((a - mx) * (b - my) for a, b in zip(lx, ly)) / math.fsum((a - mx) ** 2 for a in lx)


def bernoulli_fit(ks: list[int], approved: list[bool], law, grid: list[float],
                  iterations: int = 200) -> tuple[float, float, float]:
    """The maximum-likelihood fit of P(approved | k) = base * law(k, theta) to reviews with k open disagreements:
    ks and approved are the reviews, law(k, theta) the relative survival a candidate law predicts, grid the values of
    theta tried. For each theta the base is the exact maximizer (the log-likelihood is concave in it, found by golden
    section, `iterations` steps). Returns (the log-likelihood, base, theta) of the best fit."""
    counts: dict[int, list[int]] = {}
    for k, y in zip(ks, approved):
        c = counts.setdefault(k, [0, 0])
        c[0] += 1
        c[1] += bool(y)

    def loglik(base: float, f: dict[int, float]) -> float:
        out = []
        for k, (n, a) in counts.items():
            p = min(max(base * f[k], 1e-300), 1.0 - 1e-15)
            out.append(a * math.log(p) + (n - a) * math.log(1.0 - p))
        return math.fsum(out)

    best = None
    for theta in grid:
        f = {k: law(k, theta) for k in counts}
        lo, hi = 1e-9, 1.0 / max(max(f.values()), 1e-300)
        g = (math.sqrt(5.0) - 1.0) / 2.0
        for _ in range(iterations):
            a, b = hi - g * (hi - lo), lo + g * (hi - lo)
            if loglik(a, f) < loglik(b, f):
                lo = a
            else:
                hi = b
        base = (lo + hi) / 2.0
        fit = (loglik(base, f), base, theta)
        if best is None or fit[0] > best[0]:
            best = fit
    return best


def chi_square_tail(statistic: float, df: int) -> float:
    """The chance a chi-square variable with df degrees of freedom exceeds `statistic`: the regularized upper incomplete
    gamma function Q(df / 2, statistic / 2), by its power series below a + 1 and its continued fraction above."""
    a, x = df / 2.0, statistic / 2.0
    if x <= 0.0:
        return 1.0
    if x < a + 1.0:
        term = total = 1.0 / a
        n = 0
        while abs(term) > 1e-17 * abs(total):
            n += 1
            term *= x / (a + n)
            total += term
        return 1.0 - total * math.exp(-x + a * math.log(x) - math.lgamma(a))
    b, c, d = x + 1.0 - a, 1.0 / 1e-300, 1.0 / (x + 1.0 - a)
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        step = d * c
        h *= step
        if abs(step - 1.0) < 1e-16:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def slower_share(strata: dict) -> tuple[float, int]:
    """The chance that a review that died settled its disagreements more slowly than one that decided, among reviews
    with as many disagreements: strata maps a count of disagreements to (the dead reviews' settling speeds, the
    decided reviews' speeds), each a number that grows with the time settling took; ties count one half. Returns
    (that chance over every dead-and-decided pair within a stratum, the number of such pairs). Patience that runs
    out with time predicts above one half; disagreements that are fatal independently of time predict one half."""
    wins, pairs = [], 0
    for dead, decided in strata.values():
        for x in dead:
            wins.append(math.fsum(1.0 if x > y else 0.5 if x == y else 0.0 for y in decided))
            pairs += len(decided)
    return (math.fsum(wins) / pairs if pairs else float('nan')), pairs


def saturated_loglik(ks: list[int], approved: list[bool]) -> float:
    """The log-likelihood of one free approval rate for each count of disagreements, over reviews with counts `ks`
    and outcomes `approved`: the ceiling any law can reach."""
    groups: dict[int, list[int]] = {}
    for k, y in zip(ks, approved):
        c = groups.setdefault(k, [0, 0])
        c[0] += 1
        c[1] += bool(y)
    return math.fsum(a * math.log(a / n) + (n - a) * math.log(1 - a / n) for n, a in groups.values() if 0 < a < n)


def deviance_bootstrap(ks: list[int], approved: list[bool], law, grid: list[float], boots: int,
                       seed: int) -> tuple[float, float]:
    """The deviance of the fitted law against one free rate per count, and its parametric bootstrap p-value: approvals
    redrawn `boots` times from the fitted law at the observed counts, the law refitted each time, and the p-value
    (1 + the number of redrawn deviances at least the observed one) / (boots + 1). Unlike the chi-square tail, it
    holds when few reviews carry many disagreements. `ks` and `approved` are each review's count and outcome, the law
    is fitted over `grid` as in bernoulli_fit, and the redraws come from `seed`."""
    ll, base, theta = bernoulli_fit(ks, approved, law, grid)
    observed = 2.0 * (saturated_loglik(ks, approved) - ll)
    rng = random.Random(seed)
    probs = {k: min(base * law(k, theta), 1.0) for k in set(ks)}
    exceed = 0
    for _ in range(boots):
        ys = [rng.random() < probs[k] for k in ks]
        ll_b = bernoulli_fit(ks, ys, law, grid, iterations=60)[0]
        exceed += 2.0 * (saturated_loglik(ks, ys) - ll_b) >= observed
    return observed, (1 + exceed) / (boots + 1)


def slower_share_interval(strata: dict, boots: int, seed: int, level: float = 0.95) -> tuple[float, float]:
    """A percentile bootstrap interval for slower_share: within each stratum the dead and the decided reviews are
    resampled with replacement, `boots` times, from `seed`. `strata` maps each stratum to its (dead, decided)
    lists and `level` is the interval's coverage."""
    rng = random.Random(seed)
    values = []
    for _ in range(boots):
        wins, pairs = 0.0, 0
        for dead, decided in strata.values():
            if not dead or not decided:
                continue
            d = [rng.choice(dead) for _ in dead]
            e = sorted(rng.choice(decided) for _ in decided)
            for x in d:
                lo, hi = bisect.bisect_left(e, x), bisect.bisect_right(e, x)
                wins += lo + 0.5 * (hi - lo)
            pairs += len(d) * len(e)
        values.append(wins / pairs)
    values.sort()
    tail = (1.0 - level) / 2.0
    return values[int(tail * (boots - 1))], values[int(round((1.0 - tail) * (boots - 1)))]


def fate_summary(rows: list[dict]) -> dict:
    """Counts over the decided rows (accepted, rejected, postponed, died; open and other are left out): how many of
    each, the share of the failures that ended with no recorded decision, and the median days open and comments by
    fate."""
    decided = [r for r in rows if r['fate'] in ('accepted', 'rejected', 'postponed', 'died')]
    out = {'decided': len(decided)}
    for f in ('accepted', 'rejected', 'postponed', 'died'):
        out[f] = sum(r['fate'] == f for r in decided)
    failed = out['decided'] - out['accepted']
    out['without_a_no'] = out['died'] / failed if failed else float('nan')
    out['median_days'] = {f: median(r['days'] for r in decided if r['fate'] == f) for f in ('accepted', 'rejected', 'died')
                          if any(r['fate'] == f for r in decided)}
    out['median_comments'] = {f: median(r['comments'] for r in decided if r['fate'] == f)
                              for f in ('accepted', 'rejected', 'died') if any(r['fate'] == f for r in decided)}
    return out
