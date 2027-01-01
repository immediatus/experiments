"""A host's clocks in the simulation: the oscillator and the time daemon that disciplines its wall clock.
"""
from __future__ import annotations

import math
from typing import Any  # `world` is the sim.World that owns the host


class HostClock:
    """One host's clocks: an oscillator disciplined by a time daemon (audit C1).

    Between polls the clock runs at rate 1 + f - g + r, where f is the oscillator's frequency error (a
    random walk, one step per poll), g the frequency the daemon has learned, and r the slew it applies
    to remove the measured offset. At each poll with the source reachable, the daemon measures the wall
    offset with noise, learns the frequency (g moves a share `beta` toward f) and sets the slew to
    remove the offset over `ratio` polls, at most `maxslew`. Without the source it keeps g and stops
    slewing, so the offset follows the oscillator's wander. Monotonic time is the integral of the rate;
    wall time adds the boot offset and the steps. Polls are evaluated lazily, up to the time asked for,
    so the clock adds no events. With no clock driver and no fixed clock both clocks are true time and
    nothing is drawn.
    """

    def __init__(self, world: Any, name: str, params: dict | None, fixed: tuple[float, float] | None = None):
        self.world, self.name, self.params, self.fixed = world, name, params, fixed
        self.steps: list[tuple[float, float]] = []
        self.reach: list[tuple[float, bool]] = []
        self.outages: list[tuple[float, float]] = []
        if params is None:
            return
        rng = world.drivers.rng('clock', name)
        self.rng = rng
        self.f = rng.uniform(-params['freq'], params['freq'])
        self.g = self.f + rng.uniform(-params['learned'], params['learned'])
        self.e0 = rng.gauss(0.0, params['boot'])
        self.r = 0.0
        self.t_k = self.cum = 0.0
        self.next_poll = rng.uniform(0.0, params['poll'])

    def _steps_until(self, t: float) -> float:
        return math.fsum(d for at, d in self.steps if at <= t)

    def _reachable(self, t: float) -> bool:
        state = True
        for at, reachable in self.reach:
            if at <= t:
                state = reachable
        if not state:
            return False
        loss = self.world.drivers.params('ntp.loss')
        if loss is None:
            return True
        if not self.outages:
            self._outage_rng = self.world.drivers.rng('ntp.loss', self.name)
            start = self._outage_rng.expovariate(loss['rate'])
            self.outages.append((start, start + self._outage_rng.expovariate(1 / loss['mean'])))
        while self.outages[-1][1] <= t:
            start = self.outages[-1][1] + self._outage_rng.expovariate(loss['rate'])
            self.outages.append((start, start + self._outage_rng.expovariate(1 / loss['mean'])))
        return not any(s <= t < e for s, e in self.outages[-2:])

    def _advance(self, t: float) -> None:
        p = self.params
        while self.next_poll <= t:
            at = self.next_poll
            self.cum += (self.f - self.g + self.r) * (at - self.t_k)
            self.t_k = at
            self.f += self.rng.gauss(0.0, p['wander'])
            if self._reachable(at):
                measured = self.e0 + self.cum + self._steps_until(at) + self.rng.gauss(0.0, p['noise'])
                self.g += p['beta'] * (self.f - self.g)
                self.r = -max(-p['maxslew'], min(p['maxslew'], measured / (p['ratio'] * p['poll'])))
            else:
                self.r = 0.0
            self.next_poll += p['poll']

    def rate(self, t: float) -> float:
        if self.fixed is not None:
            return self.fixed[1]
        if self.params is None:
            return 0.0
        self._advance(t)
        return self.f - self.g + self.r

    def monotonic(self, t: float) -> float:
        if self.fixed is not None:
            return t * (1.0 + self.fixed[1])
        if self.params is None:
            return t
        self._advance(t)
        return t + self.cum + (self.f - self.g + self.r) * (t - self.t_k)

    def wall(self, t: float) -> float:
        if self.fixed is not None:
            return self.fixed[0] + self.monotonic(t) + self._steps_until(t)
        if self.params is None:
            return t + self._steps_until(t)
        return self.monotonic(t) + self.e0 + self._steps_until(t)
