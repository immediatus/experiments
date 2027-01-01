"""Members who choose stochastically: quantal response (logit) choice in the sequential review of Part 1.

A member with a private binary signal of precision q and a public belief of log-odds x for the successor forms the
posterior p = sigma(x + s L), L = ln(q / (1 - q)), and acts for the successor with probability sigma(lambda (2p - 1)):
logit choice on the expected payoff of being right, as in the laboratory studies of cascades. lambda is set by an
error rate e, the chance of acting against the better-supported side when it leads by exactly one signal. Later
members know that actions are noisy and update the public belief by the exact likelihood of each action, so every
action carries some information. As e falls to zero the rule becomes the deterministic model of Proposition 2.
Members treat signals as independent, as in the running case, even when they share a factor.

Shared parameters:
- `precision`: q, the chance a member's private signal is right, in (0.5, 1)
- `lam`: lambda, the logit sensitivity of choice (logit_rate gives it for an error rate)
"""
import math
import random
from statistics import NormalDist

_N = NormalDist()


def _sigma(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def logit_rate(error: float, precision: float) -> float:
    """The logit precision lambda at which a member acts against the better-supported side with probability `error`
    when it leads by exactly one signal of the given precision, where the payoff difference is 2q - 1."""
    return math.log((1.0 - error) / error) / (2.0 * precision - 1.0)


def choice_plus(public: float, signal: int, precision: float, lam: float) -> float:
    """The probability that a member acts for the successor: public is the public log-odds for it, signal the
    member's own signal (+1 or -1)."""
    p = _sigma(public + signal * math.log(precision / (1.0 - precision)))
    return _sigma(lam * (2.0 * p - 1.0))


def action_likelihood(public: float, precision: float, lam: float) -> tuple[float, float]:
    """The probability of an action for the successor when the successor is better and when it is worse, at public
    log-odds `public`: the member's choice averaged over the signal they may hold."""
    up, down = choice_plus(public, 1, precision, lam), choice_plus(public, -1, precision, lam)
    return precision * up + (1.0 - precision) * down, (1.0 - precision) * up + precision * down


def logit_sequence(signals: list[int], precision: float, lam: float, rng: random.Random,
                   public: float = 0.0) -> tuple[list[int], list[float]]:
    """The actions (+1 or -1) of members who receive `signals` in order and choose by logit with precision lam,
    drawn from rng, and the public log-odds for the successor after each action, updated by the exact likelihood
    ratio of that action. public is the log-odds the first member faces."""
    acts, beliefs = [], []
    for s in signals:
        plus, minus = action_likelihood(public, precision, lam)
        a = 1 if rng.random() < choice_plus(public, s, precision, lam) else -1
        public += math.log(plus / minus) if a == 1 else math.log((1.0 - plus) / (1.0 - minus))
        acts.append(a)
        beliefs.append(public)
    return acts, beliefs


def _signals(n: int, precision: float, rho: float, rng: random.Random) -> list[int]:
    """n signals for the true state +1, each wrong with probability 1 - precision, sharing one latent factor at
    correlation rho."""
    tau = _N.inv_cdf(1.0 - precision)
    g = rng.gauss(0.0, 1.0)
    return [-1 if math.sqrt(rho) * g + math.sqrt(1.0 - rho) * rng.gauss(0.0, 1.0) < tau else 1 for _ in range(n)]


def _verdict(verdict: float | None, rng: random.Random) -> float:
    """The public log-odds a shared verdict of accuracy `verdict` gives before anyone acts: right (for the true
    state +1) with that probability; 0 when there is no verdict."""
    if verdict is None:
        return 0.0
    lo = math.log(verdict / (1.0 - verdict))
    return lo if rng.random() < verdict else -lo


def _share(wrong: int, n: int) -> float:
    return 1.0 if 2 * wrong > n else 0.5 if 2 * wrong == n else 0.0


def logit_runs(n: int, precision: float, error: float, trials: int, seed: int, rho: float = 0.0,
               verdict: float | None = None) -> dict:
    """Runs of n members, the true state +1, choosing in order by logit at the given error rate (logit_rate).
    Signals share one latent factor at correlation rho, as in cascade_share; with `verdict`, every member first
    hears a shared verdict of that accuracy as public evidence. Returns the shares of runs whose last action is
    wrong, whose final public belief favours the wrong state (a tie counts one half), and whose majority of actions
    is wrong; trials drawn from seed."""
    rng = random.Random(seed)
    lam = logit_rate(error, precision)
    last = belief = majority = 0.0
    for _ in range(trials):
        signals = _signals(n, precision, rho, rng)
        acts, beliefs = logit_sequence(signals, precision, lam, rng, public=_verdict(verdict, rng))
        last += acts[-1] == -1
        belief += 1.0 if beliefs[-1] < 0 else 0.5 if beliefs[-1] == 0 else 0.0
        majority += _share(sum(a == -1 for a in acts), n)
    return {'last_wrong': last / trials, 'belief_wrong': belief / trials, 'majority_wrong': majority / trials}


def logit_blind(n: int, precision: float, error: float, trials: int, seed: int, rho: float = 0.0,
                verdict: float | None = None) -> dict:
    """A blind vote of n members choosing by logit at the given error rate, each seeing only their own signal and,
    with `verdict`, a shared verdict of that accuracy heard first. Returns the share of votes whose majority is
    wrong (a tie counts one half); signals share one latent factor at correlation rho as in logit_runs, trials drawn
    from seed."""
    rng = random.Random(seed)
    lam = logit_rate(error, precision)
    majority = 0.0
    for _ in range(trials):
        signals = _signals(n, precision, rho, rng)
        public = _verdict(verdict, rng)
        majority += _share(sum(rng.random() >= choice_plus(public, s, precision, lam) for s in signals), n)
    return {'majority_wrong': majority / trials}
