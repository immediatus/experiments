"""How many episodes an independence test needs before FCI keeps two parties of a medium joined (Part 3, T23).

Definition 7 in its linear form: each party's anomaly is the medium's unmeasured state, the party's measured load
and its own noise, with shares of the anomaly's variance

    a_i = sqrt(s) x + sqrt(g) l_i + sqrt(1 - s - g) e_i,

all five drivers independent and standard normal. The parties are joined only through x, so their correlation is
exactly s, the medium's share, and conditioning on the loads removes the loads' variance and raises it.

FCI's skeleton search keeps the pair adjacent only if every test of independence rejects: given nothing, either
load, or both. Each test is the two-sided test on Fisher's z of the sample partial correlation that the PC and FCI
skeletons use (Kalisch and Buhlmann 2007, Section 2.2.2, Formula 3): reject when
sqrt(n - |k| - 3) |atanh r| > z_{1 - alpha/2}. Under Fisher's approximation, atanh r is normal with mean atanh rho
and variance 1 / (n - |k| - 3), which gives the power and the episodes needed in closed form. The marginal test
sees the smallest correlation, so its count is a floor for keeping the edge.

Shared parameters:
- `share`: s, the medium's share of each anomaly's variance
- `load`: g, each party's measured load's share of its anomaly's variance
- `alpha`: the level of each independence test
- `seed`: the seed of the run or of its random draws
"""
import math
import random
from statistics import NormalDist

PHI = NormalDist()
NAMES = ('ai', 'aj', 'li', 'lj')
CONDITIONS = ((), ('li',), ('lj',), ('li', 'lj'))


def fisher_power(rho: float, n: int, k: int = 0, alpha: float = 0.05) -> float:
    """Probability that the two-sided Fisher z test at level `alpha` rejects independence, for population partial
    correlation `rho`, `n` episodes and `k` conditioning variables."""
    dof = n - k - 3
    if dof <= 0:
        raise ValueError('%d episodes leave no degrees of freedom with %d conditioning variables' % (n, k))
    a = math.atanh(abs(rho)) * math.sqrt(dof)
    z = PHI.inv_cdf(1 - alpha / 2)
    return PHI.cdf(a - z) + PHI.cdf(-a - z)


def episodes_needed(rho: float, k: int = 0, alpha: float = 0.05, power: float = 0.8) -> int:
    """Least episodes at which the test reaches `power`: ((z_{1-alpha/2} + z_power) / atanh rho)^2 + k + 3,
    rounded up; the far tail, below 1e-9 here, is left out of the closed form."""
    z = PHI.inv_cdf(1 - alpha / 2) + PHI.inv_cdf(power)
    return math.ceil((z / math.atanh(abs(rho))) ** 2 + k + 3)


def model_correlations(share: float, load: float) -> dict:
    """Population partial correlation of the two anomalies given each conditioning set of the skeleton search."""
    if share < 0 or load < 0 or share + load > 1:
        raise ValueError('shares %r and %r do not fit in one unit of variance' % (share, load))
    return {(): share, ('li',): share / math.sqrt(1 - load), ('lj',): share / math.sqrt(1 - load),
            ('li', 'lj'): share / (1 - load)}


def partial_correlation(r: dict, i: str, j: str, given: tuple) -> float:
    """Partial correlation of `i` and `j` given `given`, by the recursion on the last conditioning variable, from
    `r`, a map of pairwise correlations keyed by either order."""
    if not given:
        return r[(i, j)] if (i, j) in r else r[(j, i)]
    *rest, h = given
    rest = tuple(rest)
    rij = partial_correlation(r, i, j, rest)
    rih = partial_correlation(r, i, h, rest)
    rjh = partial_correlation(r, j, h, rest)
    return (rij - rih * rjh) / math.sqrt((1 - rih ** 2) * (1 - rjh ** 2))


def draw_episodes(rng: random.Random, share: float, load: float, n: int) -> list:
    """`n` episodes of the linear model drawn from `rng`, each the tuple (a_i, a_j, l_i, l_j)."""
    ws, wl, we = math.sqrt(share), math.sqrt(load), math.sqrt(1 - share - load)
    rows = []
    for _ in range(n):
        x, li, lj = rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)
        rows.append((ws * x + wl * li + we * rng.gauss(0, 1), ws * x + wl * lj + we * rng.gauss(0, 1), li, lj))
    return rows


def correlations(rows: list) -> dict:
    """Sample correlation of every pair of the four variables over the episodes `rows`, each centered on its sample
    mean."""
    n = len(rows)
    sums = [0.0] * 4
    cross = [[0.0] * 4 for _ in range(4)]
    for v in rows:
        for p in range(4):
            sums[p] += v[p]
            row = cross[p]
            for q in range(p, 4):
                row[q] += v[p] * v[q]
    cov = [[cross[min(p, q)][max(p, q)] - sums[p] * sums[q] / n for q in range(4)] for p in range(4)]
    return {(NAMES[p], NAMES[q]): cov[p][q] / math.sqrt(cov[p][p] * cov[q][q])
            for p in range(4) for q in range(p + 1, 4)}


def skeleton_rejects(r: dict, n: int, alpha: float = 0.05) -> list:
    """Whether each test of the skeleton search, given nothing, l_i, l_j and both, rejects the independence of
    the two anomalies, from the sample correlations `r` of `n` episodes."""
    z = PHI.inv_cdf(1 - alpha / 2)
    return [math.sqrt(n - len(given) - 3) * abs(math.atanh(partial_correlation(r, 'ai', 'aj', given))) > z
            for given in CONDITIONS]


def simulate_edge(share: float, load: float, n: int, runs: int, alpha: float = 0.05,
                  seed: int = 1) -> tuple:
    """Share of `runs` seeded samples of `n` episodes in which the marginal test rejects, and in which all four
    tests of the skeleton search reject, so that FCI keeps the two parties adjacent."""
    model_correlations(share, load)  # validates the shares
    rng = random.Random(seed)
    marginal = kept = 0
    for _ in range(runs):
        rejects = skeleton_rejects(correlations(draw_episodes(rng, share, load, n)), n, alpha)
        marginal += rejects[0]
        kept += all(rejects)
    return marginal / runs, kept / runs
