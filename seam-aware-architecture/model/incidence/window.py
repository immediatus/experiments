"""Part 2: the window of a simultaneous change of two parties a and b of one medium.

Every copy switches at its own moment, drawn uniformly from a period T and independently of the others, the model of
independent timers behind Part 1's view skew. Party a has `a` copies and writes data that stays in the medium for a
lifetime `ell` after it was written; party b has `b` copies and reads it. Under Proposition 3's hypothesis both mixed
configurations break the medium's condition: (new a, old b) is live from a's first switch to b's last, and (old a,
new b) from b's first switch until the last datum written under a's old value expires.

  exposure_mean(a, b, T, ell)  the expected time some mixed configuration is live, exact
  both_mean(a, b, T)           the expected time both are live together, without a lifetime, exact
  simulated_window(a, b, T, ell, trials, seed)  the same means from seeded draws, with their standard errors

Shared parameters:
- `a`: the copies of party a, the writer
- `b`: the copies of party b, the reader
- `T`: the period the switch moments are drawn from
- `ell`: the data's lifetime in the medium
- `trials`: the seeded draws
- `seed`: the seed of the run or of its random draws
"""
from __future__ import annotations

import math
import random
from fractions import Fraction


def _cdf_power_integral(a: int, b: int, T: Fraction, ell: Fraction) -> Fraction:
    """The integral over t of P(last b-switch <= t) * P(last a-switch <= t - ell), i.e. of
    min(1, t/T)^b * clamp((t - ell)/T)^a, over [ell, T + ell]."""
    total = Fraction(0)
    if ell < T:  # [ell, T]: (t/T)^b ((t - ell)/T)^a, expanded in powers of t
        for k in range(a + 1):
            coef = math.comb(a, k) * (-ell) ** (a - k) / T ** (a + b)
            p = b + k + 1
            total += coef * (T ** p - ell ** p) / p
    lo = max(ell, T)  # [max(ell, T), T + ell]: ((t - ell)/T)^a
    total += T / (a + 1) * (1 - ((lo - ell) / T) ** (a + 1))
    return total


def exposure_mean(a: int, b: int, T: float, ell: float) -> float:
    """E[max(last b-switch, last a-switch + ell) - first switch of any copy]: the span of all a + b moments when
    ell = 0, which is Part 1's view skew T(n - 1)/(n + 1) with n = a + b."""
    if a < 1 or b < 1 or T <= 0 or ell < 0:
        raise ValueError('need a, b >= 1, T > 0 and ell >= 0')
    Tf, lf = Fraction(T), Fraction(ell)
    last = Tf + lf - _cdf_power_integral(a, b, Tf, lf)
    first = Tf / (a + b + 1)
    return float(last - first)


def both_mean(a: int, b: int, T: float) -> float:
    """E[length of the overlap of a's span and b's span], the time both mixed configurations are live together:
    T [1 - 2/(a+1) - 2/(b+1) + 2/(a+b+1) + 2 a! b! / (a+b+1)!]."""
    if a < 1 or b < 1 or T <= 0:
        raise ValueError('need a, b >= 1 and T > 0')
    beta = Fraction(math.factorial(a) * math.factorial(b), math.factorial(a + b + 1))
    value = 1 - Fraction(2, a + 1) - Fraction(2, b + 1) + Fraction(2, a + b + 1) + 2 * beta
    return float(Fraction(T) * value)


def simulated_window(a: int, b: int, T: float, ell: float, trials: int, seed: int) -> dict:
    """Seeded draws of every copy's switch moment; the mean exposure and the mean time both mixed configurations are
    live, each with its standard error."""
    rng = random.Random(seed)
    exp, both = [], []
    for _ in range(trials):
        sa = [rng.uniform(0.0, T) for _ in range(a)]
        sb = [rng.uniform(0.0, T) for _ in range(b)]
        end_ab, end_ba = max(sb), max(sa) + ell  # (new a, old b) ends at b's last switch; (old a, new b) at expiry
        exp.append(max(end_ab, end_ba) - min(sa + sb))
        both.append(max(0.0, min(end_ab, end_ba) - max(min(sa), min(sb))))
    out = {}
    for key, xs in (('exposure', exp), ('both', both)):
        mean = math.fsum(xs) / trials
        var = math.fsum((x - mean) ** 2 for x in xs) / (trials - 1)
        out[key], out[key + '_se'] = mean, math.sqrt(var / trials)
    return out
