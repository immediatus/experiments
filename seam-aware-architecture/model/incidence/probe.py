"""Part 3: Definition 9 on a single-server medium.

The medium is an M/M/1 queue with service rate 1, so its utilization equals its offered load and its steady-state mean
delay (wait plus service) is 1 / (1 - rho). A square-wave probe adds Poisson load u for the first half of every period
and nothing in the second, and the response is the difference in mean delay between requests that arrive in the two
halves. The slope it implies, that difference over u, estimates the local slope 1 / (1 - rho0)^2.

  signal(rho0, u)        the steady-state rise in mean delay
  slope(rho0)            the local slope of mean delay in utilization
  slope_bias(rho0, u)    signal / u - slope, the error of a long probe: u / ((1 - rho0)^2 (1 - rho0 - u))
  run_square_wave(rho0, u, period, cycles, seed, warm)  one seeded run by Lindley's recursion, the medium starting
      empty and `warm` periods (default 1) run first and dropped: per cycle, the mean delay of requests arriving in each half
  probe_runs(rho0, u, period, cycles, limit, runs, seed)  `runs` independent probes of `cycles` cycles: the mean
      implied slope, its root mean squared error against the local slope, the mean rise, and the risk, the share of
      on halves whose mean delay exceeded `limit`, and the share of probes detected, whose rise exceeds two
      standard errors of its cycles

Shared parameters:
- `rho0`: the medium's utilization without the probe
- `u`: the probe's added load during the on half
- `period`: the probe's period, in units of mean service
- `cycles`: the periods measured
- `seed`: the seed of the run or of its random draws
"""
from __future__ import annotations

import math
import random


def signal(rho0: float, u: float) -> float:
    """Steady-state rise in mean delay when the load goes from rho0 to rho0 + u."""
    if not (0 <= rho0 and rho0 + u < 1):
        raise ValueError('need 0 <= rho0 and rho0 + u < 1')
    return 1 / (1 - rho0 - u) - 1 / (1 - rho0)


def slope(rho0: float) -> float:
    """d/drho of 1 / (1 - rho) at rho0."""
    return 1 / (1 - rho0) ** 2


def slope_bias(rho0: float, u: float) -> float:
    """How far a long probe's implied slope lies above the local slope."""
    return signal(rho0, u) / u - slope(rho0)


def run_square_wave(rho0: float, u: float, period: float, cycles: int, seed: int, warm: int = 1) -> list[dict]:
    """Per cycle after `warm` warm-up periods: {'on': mean delay of on-half arrivals, 'off': of off-half arrivals}."""
    rng = random.Random(seed)
    half = period / 2
    t, wait, last = 0.0, 0.0, 0.0
    sums = [[0.0, 0, 0.0, 0] for _ in range(cycles + warm)]
    end = period * (cycles + warm)
    while True:
        phase_end = (math.floor(t / half) + 1) * half
        rate = rho0 + u if math.floor(t / half) % 2 == 0 else rho0
        step = rng.expovariate(rate) if rate > 0 else math.inf
        if t + step >= phase_end:
            t = phase_end
            if t >= end:
                break
            continue
        t += step
        wait = max(0.0, wait - (t - last))
        last = t
        service = rng.expovariate(1.0)
        delay = wait + service
        wait = delay
        cycle, on = int(t // period), (t % period) < half
        cell = sums[cycle]
        if on:
            cell[0] += delay
            cell[1] += 1
        else:
            cell[2] += delay
            cell[3] += 1
    return [{'on': c[0] / c[1] if c[1] else 0.0, 'off': c[2] / c[3] if c[3] else 0.0} for c in sums[warm:]]


def probe_runs(rho0: float, u: float, period: float, cycles: int, limit: float, runs: int, seed: int) -> dict:
    """Replicated probes; run i uses seed * 100003 + i.

    There are `runs` probes, and `limit` is the delay above which an on half counts toward the risk."""
    true = slope(rho0)
    slopes, rises, over, halves, detected = [], [], 0, 0, 0
    for i in range(runs):
        run = run_square_wave(rho0, u, period, cycles, seed * 100003 + i)
        diffs = [c['on'] - c['off'] for c in run]
        rise = math.fsum(diffs) / len(run)
        sd = math.sqrt(math.fsum((d - rise) ** 2 for d in diffs) / (len(run) - 1))
        detected += rise > 2 * sd / math.sqrt(len(run))
        rises.append(rise)
        slopes.append(rise / u)
        over += sum(c['on'] > limit for c in run)
        halves += len(run)
    return {'mean_slope': math.fsum(slopes) / runs, 'rmse': math.sqrt(math.fsum((s - true) ** 2 for s in slopes) / runs),
            'risk': over / halves, 'mean_rise': math.fsum(rises) / runs, 'detected': detected / runs}
