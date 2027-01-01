"""The write-back loop: what an organization learns from the reasons it records.

After each decision the organization records a stated reason. With probability-weight phi the reason tracks
the true driver; with weight 1 - phi it is a story with its own bias (a post-mortem's polite narrative, or an
unfaithful chain of thought). Each observation is phi * (driver + e1) + (1 - phi) * (story_bias + e2), with e1
and e2 normal with deviation `noise`. A naive learner averages the observations as if they were the driver
(misspecified learning, Esponda and Pouzo 2016) and converges to phi * driver + (1 - phi) * story_bias. A
calibrated learner removes the story's contribution, which needs story_bias to be known.

Selection (Proposition 4 (iii)). Over many review cohorts the organization records a reason for every design, and
telemetry only for the designs it adopted, since a rejected design never runs. Its belief is the mean of all its
records. A review adopts a design when the belief plus a review noise of deviation `spread` is positive, and a share
`pilots` of designs runs as a reversible pilot regardless. In the steady state with adoption share a the belief is
(a * driver + m) / (a + 1), m the naive limit; a wrong belief sustains itself when it adopts too little to be
corrected (a self-confirming equilibrium, Fudenberg and Levine 1993).

Shared parameters:
- `phi`: the faithfulness of a recorded reason, in (0, 1]
- `true_driver`: the true effect the reasons should reveal
- `driver`: the same, in the selection functions
- `story_bias`: the bias of the story a reason tells in place of the driver
- `bias`: the same, in the selection functions
"""
import random
from statistics import NormalDist

_N = NormalDist()


def naive_limit(phi: float, true_driver: float, story_bias: float) -> float:
    """Where naive learning converges: phi * true_driver + (1 - phi) * story_bias."""
    return phi * true_driver + (1.0 - phi) * story_bias


def learn(episodes: int, phi: float, true_driver: float, story_bias: float | None, noise: float,
          naive: bool, seed: int) -> float:
    """The organization's belief about the driver after `episodes` recorded reasons. Inputs: faithfulness phi
    in (0, 1], the true driver, the stories' bias (needed when naive is False), observation noise, the
    learning mode and a seed. The belief is the running mean of the (debiased, when calibrated) observations."""
    if not naive and story_bias is None:
        raise ValueError('calibrated learning needs the stories\' bias to be known')
    if not 0.0 < phi <= 1.0:
        raise ValueError('phi must lie in (0, 1], got %r' % phi)
    bias = 0.0 if story_bias is None else story_bias
    rng = random.Random(seed)
    total = 0.0
    for _ in range(episodes):
        obs = phi * (true_driver + rng.gauss(0.0, noise)) + (1.0 - phi) * (bias + rng.gauss(0.0, noise))
        total += obs if naive else (obs - (1.0 - phi) * bias) / phi
    return total / episodes


def reason_moments(phi: float, true_driver: float, story_bias: float, noise: float) -> tuple[float, float]:
    """Mean and standard deviation of one recorded reason: phi * (driver + e1) + (1 - phi) * (bias + e2). Reasons
    are normal with these two moments, so any (phi, driver, bias, noise) with the same two moments produces the
    same records: the driver is not identified from reasons alone."""
    return (phi * true_driver + (1.0 - phi) * story_bias,
            noise * (phi * phi + (1.0 - phi) * (1.0 - phi)) ** 0.5)



def pilot_threshold(phi: float, true_driver: float, story_bias: float) -> float:
    """The pilot share below which decisive reviews can sustain a belief of the wrong sign about a positive driver:
    minus the naive limit over the driver, or zero when the naive limit is not negative."""
    return max(0.0, -naive_limit(phi, true_driver, story_bias) / true_driver)


def _selected_map(belief: float, phi: float, driver: float, bias: float, pilots: float, spread: float) -> float:
    a = pilots + (1.0 - pilots) * _N.cdf(belief / spread)
    return (a * driver + naive_limit(phi, driver, bias)) / (a + 1.0)


def selected_fixed_points(phi: float, driver: float, bias: float, pilots: float,
                          spread: float) -> list[tuple[float, bool]]:
    """The steady beliefs of the write-back loop with selection: the roots of g(B) = B, with
    g(B) = (a(B) * driver + m) / (a(B) + 1) and a(B) = pilots + (1 - pilots) * Phi(B / spread), each with whether it
    is stable (|g'| < 1), for review noise `spread` and pilot share `pilots`. Roots are found on a grid over [-3, 3]
    and refined by bisection."""
    def f(b):
        return _selected_map(b, phi, driver, bias, pilots, spread) - b
    grid = [-3.0 + 0.0005 * i for i in range(12001)]
    out = []
    for lo, hi in zip(grid, grid[1:]):
        flo, fhi = f(lo), f(hi)
        if flo == 0.0 or flo * fhi < 0.0:
            for _ in range(80):
                mid = 0.5 * (lo + hi)
                if f(lo) * f(mid) <= 0.0:
                    hi = mid
                else:
                    lo = mid
            root = 0.5 * (lo + hi)
            h = 1e-6
            slope = (_selected_map(root + h, phi, driver, bias, pilots, spread)
                     - _selected_map(root - h, phi, driver, bias, pilots, spread)) / (2 * h)
            if not out or abs(root - out[-1][0]) > 1e-6:
                out.append((root, abs(slope) < 1.0))
    return out


def cohort_learning(rounds: int, cohort: int, phi: float, driver: float, bias: float, pilots: float, spread: float,
                    noise: float, prior: float, prior_weight: float, seed: int) -> tuple[float, float]:
    """Simulate the write-back loop across `rounds` cohorts of `cohort` designs: each design is adopted as a pilot
    with chance `pilots`, and otherwise when the belief plus normal review noise of deviation `spread` is positive;
    every design records a reason, phi * (driver + e1) + (1 - phi) * (bias + e2), and every adopted design also
    records telemetry, driver + e3, with e1, e2, e3 normal of deviation `noise`. The belief starts at `prior`,
    worth `prior_weight` records, and is updated to the mean of all records after each cohort. Draws come from
    `seed`. Returns the final belief and the share of the last cohort adopted."""
    rng = random.Random(seed)
    total, count, belief, share = prior * prior_weight, prior_weight, prior, 0.0
    for _ in range(rounds):
        adopted = 0
        for _ in range(cohort):
            if rng.random() < pilots or belief + rng.gauss(0.0, spread) > 0.0:
                adopted += 1
                total += driver + rng.gauss(0.0, noise)
                count += 1
            total += phi * (driver + rng.gauss(0.0, noise)) + (1.0 - phi) * (bias + rng.gauss(0.0, noise))
            count += 1
        belief, share = total / count, adopted / cohort
    return belief, share
