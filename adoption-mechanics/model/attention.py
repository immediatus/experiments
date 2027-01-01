"""The attention budget as rational inattention: a member who buys information about a binary question at a cost per
nat of mutual information, in the sense of Matejka and McKay, and the consequences for precision (Proposition 10).

Information is measured in nats. A member who answers a binary question with an even prior right with probability q
holds I(q) = ln 2 - h(q) nats about it, h the binary entropy, so precision and attention are two readings of one
quantity. Social loafing is carried as attention that falls with the size of the room, as n ** -loaf against a
reviewer working alone, the setting in which peer review measures a reviewer's precision.
"""
import math
import random

from sensors import exact_majority_error


def _h(p: float) -> float:
    """The binary entropy in nats; 0 at 0 and 1."""
    return -math.fsum(x * math.log(x) for x in (p, 1.0 - p) if x > 0.0)


def information(precision: float) -> float:
    """The nats of information about a binary question with an even prior that answering it right with probability
    `precision` (at least one half) requires: ln 2 - h(precision)."""
    return math.log(2.0) - _h(precision)


def precision_from_information(nats: float) -> float:
    """The precision, in [1/2, 1), that `nats` of information about a binary question with an even prior buys: the
    inverse of information, by bisection."""
    if nats <= 0.0:
        return 0.5
    lo, hi = 0.5, 1.0 - 1e-15
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if information(mid) < nats:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def precision_from_cost(cost: float) -> float:
    """The precision a rationally inattentive member reaches on a binary question with an even prior, paid 1 for a
    right answer, when information costs `cost` per nat: the logistic of 1 / cost (Proposition 10 (i))."""
    return 1.0 / (1.0 + math.exp(-1.0 / cost))


def attention_threshold(precision: float) -> float:
    """The public log-odds beyond which a rationally inattentive member whose attention would make them right with
    `precision` from an even prior acquires no information and follows the public belief: ln(q / (1 - q))
    (Proposition 10 (ii))."""
    return math.log(precision / (1.0 - precision))


def ri_value(public: float, cost: float, plus_if_plus: float, plus_if_minus: float) -> float:
    """The value to a member of an information strategy: the chance of answering right, minus `cost` times the
    mutual information between the truth and the answer, when the public log-odds for + is `public` and the member
    answers + with probability plus_if_plus when + is true and plus_if_minus when it is false."""
    p = 1.0 / (1.0 + math.exp(-public))
    right = p * plus_if_plus + (1.0 - p) * (1.0 - plus_if_minus)
    mutual = _h(p * plus_if_plus + (1.0 - p) * plus_if_minus) - (p * _h(plus_if_plus) + (1.0 - p) * _h(plus_if_minus))
    return right - cost * mutual


def ri_choice(public: float, cost: float) -> tuple[float, float]:
    """The answers of a rationally inattentive member facing public log-odds `public` for +, information costing
    `cost` per nat, paid 1 for a right answer: (the chance of answering + when + is true, when it is false). Beyond
    the attention threshold the member buys nothing and gives the public answer; inside it the unconditional chance
    of answering +, P0, solves the condition of Matejka and McKay, found by bisection."""
    k = 1.0 / cost
    if public >= k - 1e-12:   # the threshold, on log-odds; equality is the corner (Proposition 10 (ii))
        return 1.0, 1.0
    if public <= -k + 1e-12:
        return 0.0, 0.0
    p = 1.0 / (1.0 + math.exp(-public))
    lo, hi = 0.0, 1.0
    for _ in range(200):
        p0 = (lo + hi) / 2.0
        excess = p * math.exp(k) / (p0 * math.exp(k) + 1.0 - p0) + (1.0 - p) / (p0 + (1.0 - p0) * math.exp(k)) - 1.0
        if excess > 0.0:
            lo = p0
        else:
            hi = p0
    p0 = (lo + hi) / 2.0
    return p0 * math.exp(k) / (p0 * math.exp(k) + 1.0 - p0), p0 / (p0 + (1.0 - p0) * math.exp(k))


def inattentive_sequence(n: int, cost: float, rng: random.Random, state: int = 1) -> list[float]:
    """The public log-odds for + after each of n rationally inattentive members answers in turn (ri_choice), with
    information costing `cost` per nat and the true state `state`, each later member updating on the exact
    likelihood of the earlier answers; drawn from rng."""
    x, out = 0.0, []
    for _ in range(n):
        plus, minus = ri_choice(x, cost)
        if plus != minus:
            if rng.random() < (plus if state == 1 else minus):
                x += math.log(plus / minus)
            else:
                x += math.log((1.0 - plus) / (1.0 - minus))
        out.append(x)
    return out


def inattentive_runs(n: int, precision: float, trials: int, seed: int) -> tuple[float, float]:
    """Sequences of n rationally inattentive members whose full attention from an even start makes them right with
    `precision`, the true state +: (the share of runs whose public belief ends on the wrong side, the mean number of
    members who bought any information); trials drawn from seed."""
    rng = random.Random(seed)
    cost = 1.0 / attention_threshold(precision)
    wrong = attending = 0
    for _ in range(trials):
        x = 0.0
        for _ in range(n):
            plus, minus = ri_choice(x, cost)
            if plus == minus:
                continue
            attending += 1
            if rng.random() < plus:
                x += math.log(plus / minus)
            else:
                x += math.log((1.0 - plus) / (1.0 - minus))
        wrong += x < 0
    return wrong / trials, attending / trials


def loafing_panel(n: int, precision: float, rho: float, loaf: float, n_ref: int = 1) -> float:
    """The chance that the majority of a panel of n errs when each member's attention, and so their precision,
    falls with the size of the room: a member of a panel of n_ref (alone, by default) has `precision`, and one of a
    panel of n holds
    information(precision) * (n_ref / n) ** loaf nats. Errors share one factor at correlation rho
    (exact_majority_error)."""
    q = precision_from_information(information(precision) * (n_ref / n) ** loaf)
    return exact_majority_error(n, 1.0 - q, rho)
