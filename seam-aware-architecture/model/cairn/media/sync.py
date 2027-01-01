"""Waiting helpers the media share, built on rt.event and rt.sleep only."""
from __future__ import annotations

import collections
import math
from typing import Any

from cairn.rt.api import Cancelled


async def wait_for(rt: Any, ev: Any, timeout: float) -> bool:
    """Wait on `rt` until `ev` is set or `timeout` seconds pass; True if it was set first. A timeout sets the event, so
    callers use a fresh event per wait."""
    if ev.is_set():
        return True
    if timeout <= 0:
        return False
    fired = [False]

    async def timer() -> None:
        await rt.sleep(timeout)
        fired[0] = True
        ev.set()
    handle = rt.spawn(timer(), 'wait-timer')
    try:
        await ev.wait()
    finally:
        handle.cancel()
    return not fired[0]  # on a timeout the event is left set, so a hand-over racing it is not lost


class Gate:
    """At most `limit` holders at a time; the rest wait in arrival order, optionally with a deadline."""

    def __init__(self, rt: Any, limit: int):
        self.rt, self.free = rt, limit
        self.waiting: collections.deque = collections.deque()

    async def acquire(self, timeout: float | None = None) -> bool:
        """Take one place, waiting in arrival order when none is free or others already wait. With `timeout`, give up
        after that many seconds and return False; a cancelled waiter leaves the queue."""
        if self.free > 0 and not self.waiting:
            self.free -= 1
            return True
        ev = self.rt.event()
        self.waiting.append(ev)
        try:
            if timeout is None:
                await ev.wait()
                got = True
            else:
                got = await wait_for(self.rt, ev, timeout)
        except Cancelled:
            self._abandon(ev)
            raise
        if not got:
            self._abandon(ev)
        return got

    def _abandon(self, ev: Any) -> None:
        if ev in self.waiting:
            self.waiting.remove(ev)
        elif ev.is_set():
            self.release()  # the slot was handed over just as the waiter gave up

    def release(self) -> None:
        if self.waiting:
            self.waiting.popleft().set()
        else:
            self.free += 1


class Ticker:
    """Go's time.Ticker as memberlist's loops read it: ticks on a fixed grid, and a channel that holds
    one tick, so a loop busy past several ticks runs again at once and the other ticks are lost."""

    def __init__(self, rt: Any, interval: float, first: float):
        self.rt, self.interval = rt, interval
        self.next = first  # monotonic time of the next tick

    async def wait(self) -> None:
        now = self.rt.monotonic()
        if now < self.next:
            await self.rt.sleep(self.next - now)
            self.next += self.interval
            return
        missed = math.floor((now - self.next) / self.interval)  # ticks that passed while busy
        self.next += (missed + 1) * self.interval


class Signal:
    """A broadcast: `notify` wakes everyone waiting now; each waiter has its own event, so one
    waiter's timeout never wakes or leaves anything set for the others (a Go sync.Cond with a
    deadline, as Kafka's delayed operations wait)."""

    def __init__(self, rt: Any):
        self.rt = rt
        self.waiters: list = []

    async def wait(self, timeout: float) -> bool:
        ev = self.rt.event()
        self.waiters.append(ev)
        try:
            return await wait_for(self.rt, ev, timeout)
        finally:
            if ev in self.waiters:
                self.waiters.remove(ev)

    def notify(self) -> None:
        waiters, self.waiters = self.waiters, []
        for ev in waiters:
            ev.set()
