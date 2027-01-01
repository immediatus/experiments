"""Strategic voting at unanimous gates: g approvers who share one interest, each with a private binary signal of
precision q about whether the design is better, and adoption only if every one approves. Adopting a better design
pays +1, adopting a worse one -1, and rejecting 0, so an approver approves when the chance the design is better,
given their signal and the event that their vote decides, exceeds one half. That event is that every other approver
approved, which is itself evidence for the design (Feddersen and Pesendorfer).
"""
import math


def sincere_unanimity(g: int, q: float) -> tuple[float, float]:
    """The chances of adopting a better and a worse design when every approver votes their signal: q^g, (1-q)^g."""
    return q ** g, (1.0 - q) ** g


def pivotal_posterior(g: int, q: float, signal: int, approve_good: float, approve_bad: float) -> float:
    """The chance the design is better for an approver holding `signal` (+1 good, -1 bad) given that the other g - 1
    approved, when an approver approves with probability approve_good on a good signal and approve_bad on a bad one;
    signals have precision q and the prior is even."""
    plus = q * approve_good + (1.0 - q) * approve_bad
    minus = (1.0 - q) * approve_good + q * approve_bad
    own = q / (1.0 - q) if signal == 1 else (1.0 - q) / q
    odds = own * (plus / minus) ** (g - 1)
    return odds / (1.0 + odds)


def strategic_unanimity(g: int, q: float) -> tuple[float, float, float]:
    """The symmetric equilibrium: approvers with a good signal approve, and those with a bad signal approve with the
    probability that makes them indifferent when pivotal, (q - r(1 - q)) / (r q - (1 - q)) with
    r = (q / (1 - q)) ** (1 / (g - 1)), or 0 for one or two gates. Returns (that probability, the chance of
    adopting a better design, of adopting a worse one)."""
    mix = 0.0
    if g > 2:
        r = (q / (1.0 - q)) ** (1.0 / (g - 1))
        mix = min(1.0, max(0.0, (q - r * (1.0 - q)) / (r * q - (1.0 - q))))
    return mix, (q + (1.0 - q) * mix) ** g, ((1.0 - q) + q * mix) ** g


def logit_unanimity(g: int, q: float, lam: float, steps: int = 20000) -> tuple[float, float, float, float]:
    """The symmetric logit (quantal response) equilibrium of g approvers with signals of precision q: each approves
    with probability sigma(lam (2 P - 1)), P the pivotal_posterior of their signal, found by at most `steps` rounds of
    damped iteration. Returns (the chance
    of approving on a good signal, on a bad one, the chance of adopting a better design, of adopting a worse one)."""
    good, bad = 0.9, 0.1
    for _ in range(steps):
        new_good = 1.0 / (1.0 + math.exp(-lam * (2.0 * pivotal_posterior(g, q, 1, good, bad) - 1.0)))
        new_bad = 1.0 / (1.0 + math.exp(-lam * (2.0 * pivotal_posterior(g, q, -1, good, bad) - 1.0)))
        if abs(new_good - good) + abs(new_bad - bad) < 1e-15:
            good, bad = new_good, new_bad
            break
        good, bad = (good + new_good) / 2.0, (bad + new_bad) / 2.0
    plus = q * good + (1.0 - q) * bad
    minus = (1.0 - q) * good + q * bad
    return good, bad, plus ** g, minus ** g
