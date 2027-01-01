"""A host's CPU in the simulation: processor time shared by every job on the host, and the garbage collector's
work. It holds the tasks it runs only as tokens to hand back: World charges it, and it asks World to wake each task
whose work is done.
"""
from __future__ import annotations

import math
from typing import Any, Callable  # `world` is the sim.World that owns the host, `task` one of its Tasks


class Cpu:
    """One host's processor-sharing CPU, with an optional CFS-style quota.

    n runnable jobs share min(cores, n) cores equally. While a garbage collector's mark phase runs it
    takes GC_SHARE of the cores (the Go runtime's dedicated mark workers) and the jobs share the rest.
    With a quota, the host may use at most `quota` CPU-seconds per `period` (periods aligned at time
    zero), marking included; once used up, everything waits for the next period, and the waiting time
    is counted as throttled time, as the kernel's cpu.stat counts it. One pending event at a time: the
    next completion, end of marking, quota exhaustion or period boundary.
    """
    _EPS = 1e-12
    GC_SHARE = 0.25

    def __init__(self, world: Any, name: str, cores: float, quota: float | None, period: float):
        if cores <= 0 or period <= 0 or (quota is not None and quota <= 0):
            raise ValueError('cores, period and quota must be positive')
        self.world, self.name, self.cores, self.quota, self.period = world, name, float(cores), quota, float(period)
        self.jobs: dict[int, list] = {}  # job id -> [remaining CPU-seconds, task, token]
        self._ids = 0
        self.last = world._now
        self.period_start = math.floor(world._now / self.period) * self.period
        self.used = 0.0
        self.throttled = False
        self.usage = self.throttled_time = 0.0
        self.nr_throttled = 0
        self.gen = 0
        self.gc_left = 0.0  # CPU-seconds of marking still to do
        self.gc_done: Callable[[], None] | None = None
        self._capacity()

    def _capacity(self) -> None:
        """The cores the guest has from `last` until the next steal boundary (cpu.steal)."""
        share, self.boundary = self.world._steal(self.name, self.last)
        self.cap = self.cores * (1.0 - share)

    def _busy(self) -> bool:
        return bool(self.jobs) or self.gc_left > self._EPS

    def _gc_rate(self) -> float:
        return 0.0 if self.throttled or self.gc_left <= self._EPS else self.GC_SHARE * self.cap

    def _rate(self) -> float:
        return 0.0 if self.throttled or not self.jobs else min(self.cap - self._gc_rate(), len(self.jobs))

    def _advance(self, now: float) -> None:
        dt = now - self.last
        if dt > 0 and self._busy():
            rate, gc = self._rate(), self._gc_rate()
            if rate + gc > 0:
                if self.jobs:
                    share = rate / len(self.jobs)
                    for job in self.jobs.values():
                        job[0] -= dt * share
                self.gc_left -= dt * gc
                self.used += dt * (rate + gc)
                self.usage += dt * (rate + gc)
            else:
                self.throttled_time += dt
        self.last = now
        self._capacity()
        if self.quota is not None and now >= self.period_start + self.period - self._EPS:
            self.period_start = math.floor((now + self._EPS) / self.period) * self.period
            self.used, self.throttled = 0.0, False

    def _check_quota(self) -> None:
        """Throttle once the period's quota is used, if any job is still waiting to run. Called after
        finished jobs have left, so a period whose work ends exactly at the quota is not throttled."""
        if self.quota is not None and not self.throttled and self._busy() and self.used >= self.quota - self._EPS:
            self.throttled = True
            self.nr_throttled += 1

    def _reschedule(self) -> None:
        self.gen += 1
        if not self._busy():
            return
        boundary = self.period_start + self.period - self.last
        if self.throttled:
            delay = boundary
        else:
            rate, gc = self._rate(), self._gc_rate()
            candidates = []
            if self.jobs:
                # rate > 0: not throttled, and a steal episode leaves the host some cores (test_drivers pins this)
                candidates.append(min(job[0] for job in self.jobs.values()) / (rate / len(self.jobs)))
            if gc > 0:
                candidates.append(self.gc_left / gc)
            if self.quota is not None:
                candidates += [(self.quota - self.used) / (rate + gc), boundary]
            candidates.append(self.boundary - self.last)  # capacity changes at a steal boundary
            delay = min(candidates)
        gen = self.gen
        self.world._schedule(max(delay, 0.0), self._tick, lambda: self.gen == gen)

    def _tick(self) -> None:
        self._advance(self.world._now)
        finished = [jid for jid, job in self.jobs.items() if job[0] <= self._EPS]
        wake = [self.jobs.pop(jid) for jid in finished]
        marked = None
        if self.gc_done is not None and self.gc_left <= self._EPS:
            self.gc_left, marked, self.gc_done = 0.0, self.gc_done, None
        self._check_quota()
        self._reschedule()
        if marked is not None:
            marked()
        for _, task, token in wake:
            task.abandon = None
            self.world._schedule(0.0, lambda t=task, k=token: self.world._wake(t, k))

    def add(self, task: Any, token: int, work: float) -> int:
        self._advance(self.world._now)
        self._ids += 1
        self.jobs[self._ids] = [float(work), task, token]
        self._check_quota()
        self._reschedule()
        return self._ids

    def stop_gc(self) -> None:
        """The process whose heap was being marked is gone: its marking stops with it."""
        if self.gc_left > 0 or self.gc_done is not None:
            self._advance(self.world._now)
            self.gc_left, self.gc_done = 0.0, None
            self._check_quota()
            self._reschedule()

    def refresh(self) -> None:
        """Re-plan after a change of capacity (a driver level set mid-run)."""
        self._advance(self.world._now)
        self._reschedule()

    def start_gc(self, work: float, done: Callable[[], None]) -> None:
        """Run a mark phase of `work` CPU-seconds beside the jobs; call done() when it ends."""
        self._advance(self.world._now)
        self.gc_left, self.gc_done = float(work), done
        self._check_quota()
        self._reschedule()

    def remove(self, jid: int) -> None:
        if jid in self.jobs:
            self._advance(self.world._now)
            del self.jobs[jid]
            self._check_quota()
            self._reschedule()

    def stats(self, now: float) -> dict[str, float]:
        """cpu.stat at `now`, computed without touching the state, so watching changes nothing."""
        usage, throttled = self.usage, self.throttled_time
        dt = now - self.last
        if dt > 0 and self._busy():
            rate = self._rate() + self._gc_rate()
            if rate > 0:
                usage += dt * rate
            else:
                throttled += dt
        return {'usage': usage, 'throttled_time': throttled, 'nr_throttled': self.nr_throttled}
