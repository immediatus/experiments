"""The deterministic simulation runtime.

One World holds a single-threaded scheduler over a heap of (time, rank, sequence, action). Every
coroutine of every node is stepped by it, so two runs with the same seed and the same plan make the same
calls in the same order. Events due at one instant run in an order drawn from the world's `sched`
stream (the rank): production interleaves concurrent work differently from run to run, and order-mode
cracks are races, so the simulation must explore interleavings across seeds while replaying any one
exactly. Nothing here reads the wall clock, iterates a set, or calls hash().

A task suspends by yielding a _Suspend whose arm(task, token) registers how it will be woken. Every
suspension gets a fresh token, and a wake-up carrying an old token is ignored: that is how cancellation
and late timers stay harmless. A liveness predicate, once false, stays false, so dead entries can be
compacted out of the heap at any time without changing the run.
"""
from __future__ import annotations

import bisect
import collections
import hashlib
import heapq
import json
import math
import random
from dataclasses import dataclass
from typing import Any, Callable, Coroutine

from .api import Cancelled, CloseConnection, DiskError, RpcError, RpcTimeout, RpcUnavailable
from .drivers import Drivers
from .record import Recorder

_PENDING, _DONE, _FAILED, _CANCELLED = 'pending', 'done', 'failed', 'cancelled'


class _Suspend:
    """Yielded by an awaitable to hand the scheduler a way to wake the task later."""
    __slots__ = ('arm',)

    def __init__(self, arm: Callable[['Task', int], None]):
        self.arm = arm

    def __await__(self):
        return (yield self)


class Task:
    """A coroutine run by the World. Await it to get its result; cancel() to stop it."""

    def __init__(self, world: 'World', node: str, name: str, coro: Coroutine):
        self.world, self.node, self.name, self.coro = world, node, '%s/%s' % (node, name), coro
        self.state = _PENDING
        self.value: Any = None
        self.exc: BaseException | None = None
        self.token = 0
        self.started = False
        self.retrieved = False
        self.cancel_pending = False
        self.context: list[tuple[str, str]] = []  # (trace, span) stack; inherited at spawn
        self.caller_gone: Any = None  # the served call's caller_gone event, in an RPC handler's task only
        self.awaiters: list[tuple[Task, int]] = []
        self.owner: SimRuntime | None = None
        self.tid = 0
        self.abandon: Callable[[], None] | None = None  # releases what the current suspension holds

    def done(self) -> bool:
        return self.state != _PENDING

    def result(self) -> Any:
        if not self.done():
            raise RuntimeError('task %s is still running' % self.name)
        self.retrieved = True
        if self.exc is not None:
            raise self.exc
        return self.value

    def cancel(self) -> None:
        """Deliver one Cancelled into the task. A second call before delivery is a no-op; a call after
        delivery (say, during the task's cleanup) delivers another, as asyncio does."""
        if self.done() or self.cancel_pending:
            return
        self.token += 1  # any pending wake-up is now stale
        self._release()
        if not self.started:
            self.coro.close()
            self.world._finish(self, _CANCELLED, exc=Cancelled(self.name))
            return
        self.cancel_pending = True

        def deliver() -> None:
            self.cancel_pending = False
            self.world._step(self, exc=Cancelled(self.name))
        self.world._schedule(0.0, deliver)

    def kill(self) -> None:
        """End the task the way a process dies: no Cancelled is delivered and no cleanup code runs. The
        coroutine is kept referenced by the world, so garbage collection cannot run its finally blocks
        later, at a moment the simulation does not control."""
        if self.done():
            return
        self.token += 1
        self._release()
        if self.started:
            self.world._graveyard.append(self.coro)
        else:
            self.coro.close()  # it never ran, so closing it runs nothing
        self.world._finish(self, _CANCELLED, exc=Cancelled(self.name + ' (node crashed)'))

    def _release(self) -> None:
        if self.abandon is not None:
            release, self.abandon = self.abandon, None
            release()

    def __await__(self):
        waiter = self.world._running
        if waiter is not None and waiter.node != self.node:
            raise RuntimeError('task %s awaits %s on another node; processes cannot share task handles'
                               % (waiter.name, self.name))
        if not self.done():
            def arm(waiter: Task, token: int) -> None:
                self.awaiters.append((waiter, token))
            yield _Suspend(arm)
        return self.result()


class _Event:
    """asyncio.Event's semantics for the tasks of one process: `wait()` returns once the flag is set,
    `set()` wakes every waiter, `clear()` makes later waiters wait again. A waiter that is cancelled or
    killed leaves the event. Only tasks of the process that made the event may wait on it."""

    def __init__(self, world: 'World', node: str):
        self._world, self._node = world, node
        self._flag = False
        self._waiters: dict[Task, int] = {}

    def is_set(self) -> bool:
        return self._flag

    def set(self) -> None:
        if self._flag:
            return
        self._flag = True
        waiters, self._waiters = self._waiters, {}
        for task, token in waiters.items():
            task.abandon = None
            self._world._schedule(0.0, lambda t=task, k=token: self._world._wake(t, k))

    def clear(self) -> None:
        self._flag = False

    async def wait(self) -> bool:
        if self._flag:
            return True
        running = self._world._running
        if running is not None and running.node != self._node:
            raise RuntimeError('task %s waits on an event of %s; processes cannot share events'
                               % (running.name, self._node))

        def arm(task: Task, token: int) -> None:
            self._waiters[task] = token
            task.abandon = lambda: self._waiters.pop(task, None)
        await _Suspend(arm)
        return True


class _Cpu:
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

    def __init__(self, world: 'World', name: str, cores: float, quota: float | None, period: float):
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

    def add(self, task: 'Task', token: int, work: float) -> int:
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


class _Heap:
    """One process's heap and its garbage collector, after the Go runtime's pacer (see World.configure_memory).

    `live` bytes are reachable; `heap` adds the garbage allocated since the last mark. A cycle starts
    when the heap reaches the goal: live-at-last-mark * (1 + GOGC/100), at least MIN_HEAP * GOGC/100,
    capped at GOMEMLIMIT if set. Its mark phase scans the live bytes at `scan_rate` bytes per CPU-second
    on the host's CPU (instantly on a host without one). When it ends, the heap is the live bytes plus
    what was allocated during the mark. A heap past the container limit gets the process OOM-killed.
    """
    MIN_HEAP = 4 * 2 ** 20

    def __init__(self, world: 'World', rt: 'SimRuntime', config: dict):
        self.world, self.rt = world, rt
        self.limit, self.gogc, self.memlimit, self.scan_rate = (
            config['limit'], config['gogc'], config['memlimit'], config['scan_rate'])
        self.live = self.heap = self.marked = 0.0
        self.marking = False
        self.during = 0.0
        self.cycles: list[tuple[float, float]] = []

    def goal(self) -> float:
        goal = max(self.marked * (1.0 + self.gogc / 100.0), self.MIN_HEAP * self.gogc / 100.0)
        return goal if self.memlimit is None else min(goal, self.memlimit)

    def allocate(self, n: float, retain: bool) -> None:
        """Allocate `n` bytes on the heap, counted live too when `retain` is set and counted as allocated during
        marking while a collection marks. Past the memory limit the process is killed for running out of memory;
        otherwise a collection may start."""
        if n < 0:
            raise ValueError('negative size %r' % n)
        self.heap += n
        if retain:
            self.live += n
        if self.marking:
            self.during += n
        if self.limit is not None and self.heap > self.limit:
            self.world._oom(self.rt)
            return
        self._maybe_collect()

    def release(self, n: float) -> None:
        if n < 0:
            raise ValueError('negative size %r' % n)
        self.live = max(0.0, self.live - n)

    def _maybe_collect(self) -> None:
        if self.marking or self.heap < self.goal():
            return
        self.marking, self.during, start = True, 0.0, self.world._now
        cpu = self.world._cpus.get(self.rt.name)
        work = self.live / self.scan_rate
        if cpu is None or work <= 0:
            self._marked(start)
        else:
            cpu.start_gc(work, lambda: self._marked(start))

    def _marked(self, start: float) -> None:
        if not self.rt.alive:
            return
        self.marked = self.live
        self.heap = self.live + self.during
        self.marking = False
        self.cycles.append((start, self.world._now))
        if self.during > 0:
            self._maybe_collect()  # allocation during the mark may already have reached the next goal


class _HostClock:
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

    def __init__(self, world: 'World', name: str, params: dict | None, fixed: tuple[float, float] | None = None):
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
        return sum(d for at, d in self.steps if at <= t)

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


class Network:
    """Propagation, packet loss, reachability, interface bandwidth and the transports' constants.

    Loss is per packet and the same on both transports; what differs is the reaction (see World._stream
    and World._datagram). Reachability is per ordered pair of hosts and per transport, so a one-way cut
    and a UDP-only cut (a firewall rule, a security group) are both expressible. Latency is drawn from the
    sender's 'net' stream once per message; loss draws come from a separate 'loss' stream, and only while
    loss is on, so turning loss on shifts no latency draw.
    """
    MSS = 1448          # TCP payload per segment: 1500-byte MTU less IP, TCP and timestamp headers
    FRAGMENT = 1472     # UDP payload per IP fragment on a 1500-byte MTU
    DATAGRAM_MAX = 65507
    ENVELOPE = 64       # bytes a message carries besides its JSON payload: method, caller, trace context
    TRANSPORTS = ('stream', 'datagram')

    def __init__(self) -> None:
        self._latency: Callable[[random.Random, str, str], float] = lambda rng, src, dst: 0.001
        self._drop = 0.0
        self._groups: dict[str, list[frozenset[str]] | None] = {t: None for t in self.TRANSPORTS}
        self._blocked: set[tuple[str, str, str]] = set()
        self.rto_min, self.rto_max, self.retries = 0.2, 120.0, 15  # Linux: TCP_RTO_MIN, TCP_RTO_MAX, tcp_retries2
        self._bandwidth: float | None = 1.25e9  # 10 Gb/s
        self._host_bandwidth: dict[str, float | None] = {}

    def latency(self, fn: Callable[[random.Random, str, str], float]) -> None:
        self._latency = fn

    def drop_rate(self, p: float) -> None:
        """Packet loss probability, on every path and both transports."""
        if not 0.0 <= p <= 1.0:
            raise ValueError('drop rate %r outside [0, 1]' % p)
        self._drop = p

    SYN_RTO = 1.0      # Linux TCP_TIMEOUT_INIT: a lost SYN or SYN-ACK is retransmitted after 1 s, doubling
    SYN_RETRIES = 6    # net.ipv4.tcp_syn_retries
    SYN_SIZE = 60      # a SYN with its options, as on the wire
    ORPHAN_RETRIES = 8  # net.ipv4.tcp_orphan_retries 0 means 8: data on a socket its owner has closed

    def tcp(self, rto_min: float | None = None, rto_max: float | None = None, retries: int | None = None) -> None:
        if rto_min is not None:
            self.rto_min = float(rto_min)
        if rto_max is not None:
            self.rto_max = float(rto_max)
        if retries is not None:
            self.retries = int(retries)
        if self.rto_min <= 0 or self.rto_max < self.rto_min or self.retries < 0:
            raise ValueError('need 0 < rto_min <= rto_max and retries >= 0')

    def bandwidth(self, bytes_per_second: float | None, host: str | None = None) -> None:
        """Interface bandwidth, for every host or one; None means unlimited (no serialization delay)."""
        if bytes_per_second is not None and bytes_per_second <= 0:
            raise ValueError('bandwidth must be positive or None')
        if host is None:
            self._bandwidth = bytes_per_second
        else:
            self._host_bandwidth[host] = bytes_per_second

    def bw(self, host: str) -> float | None:
        return self._host_bandwidth.get(host, self._bandwidth)

    def _transports(self, transport: str | None) -> tuple[str, ...]:
        if transport is None:
            return self.TRANSPORTS
        if transport not in self.TRANSPORTS:
            raise ValueError('unknown transport %r' % transport)
        return (transport,)

    def partition(self, groups: list[set[str]], transport: str | None = None) -> None:
        """Only hosts in the same group can talk; a host in no group talks to nobody but itself."""
        for t in self._transports(transport):
            self._groups[t] = [frozenset(g) for g in groups]

    def block(self, src: str, dst: str, transport: str | None = None) -> None:
        """Cut one direction, src to dst."""
        for t in self._transports(transport):
            self._blocked.add((src, dst, t))

    def unblock(self, src: str, dst: str, transport: str | None = None) -> None:
        for t in self._transports(transport):
            self._blocked.discard((src, dst, t))

    def heal(self) -> None:
        self._groups = {t: None for t in self.TRANSPORTS}
        self._blocked.clear()

    def connected(self, src: str, dst: str, transport: str = 'stream') -> bool:
        if src == dst:
            return True
        if (src, dst, transport) in self._blocked:
            return False
        groups = self._groups[transport]
        return groups is None or any(src in g and dst in g for g in groups)

    def one_way(self, rng: random.Random, src: str, dst: str) -> float:
        delay = float(self._latency(rng, src, dst))
        if delay < 0:
            raise ValueError('negative latency %r' % delay)
        return delay

    @classmethod
    def wire_size(cls, payload: Any) -> int:
        return len(json.dumps(payload).encode('utf-8')) + cls.ENVELOPE

    @classmethod
    def encode(cls, payload: Any) -> tuple[Any, int]:
        """One message's encoding: what the receiver holds (the payload through JSON, so a sender can never share
        an object with a receiver) and its wire size, from a single json.dumps. TypeError for a payload JSON cannot
        carry. The size equals wire_size of the copy, since encoding the decoded text gives the text back."""
        text = json.dumps(payload)
        return json.loads(text), len(text.encode('utf-8')) + cls.ENVELOPE


class _Inode:
    """One file's contents. `dur` is the buffer object holding the durable bytes, `dur[:dur_len]`. An
    overwrite installs a new buffer and an append extends the current one in place, so while
    `buf is dur` the file has only grown since its last fsync, and an fsync costs no copy."""
    __slots__ = ('buf', 'dur', 'dur_len')

    def __init__(self, content: bytes = b'') -> None:
        self.buf = bytearray(content)
        self.dur: bytearray | None = None
        self.dur_len = 0

    def after_crash(self, rng: random.Random) -> '_Inode':
        """What a crash leaves. Synced bytes always survive. Unsynced appends survive as any prefix (a
        torn tail). An unsynced overwrite leaves the old contents, an empty file, or a prefix of the new
        contents, as delayed allocation can."""
        if self.buf is self.dur or self.dur is None and not self.buf:
            tail = len(self.buf) - self.dur_len
            content = bytes(self.buf[:self.dur_len + (rng.randint(0, tail) if tail else 0)])
        else:
            old = bytes(self.dur[:self.dur_len]) if self.dur is not None else b''
            choice = rng.randrange(3)
            content = old if choice == 0 else b'' if choice == 1 else bytes(self.buf[:rng.randint(0, len(self.buf))])
        fresh = _Inode(content)
        fresh.dur, fresh.dur_len = fresh.buf, len(content)
        return fresh


class SimDisk:
    """A node's local disk, durable across restarts, with the durability of a Linux host.

    Names map to inodes. A crash keeps what has reached the device and rolls the rest back.

    Without a clock the disk keeps only what POSIX promises: file contents become durable on
    fsync(path), the set of names (creations, renames, deletions) on fsync_dir(), and each file's unsynced
    changes survive a crash whole, in part or not at all, drawn from the given random stream (see
    _Inode.after_crash).

    With a clock and `writeback` parameters it is a Linux host on ext4 with default settings, which a
    World gives every node unless told otherwise:
    - the kernel's flusher wakes every `interval` seconds (dirty_writeback_centisecs, 5 s) at the host's
      `phase` and writes back every page first dirtied at least `expire` seconds before
      (dirty_expire_centisecs, 30 s), with whatever bytes the page holds then; a page is 4,096 bytes;
    - ext4 commits its journal every `commit` seconds (5 s) at `commit_phase`, which makes the names and
      the written-back sizes durable (data=ordered: a size is committed after its data);
    - fsync of a file commits the whole running transaction, so every pending name goes with it;
    - a rename over an existing name writes the renamed file's data with its commit (auto_da_alloc).
    History is folded into the durable state lazily, at each operation and at a crash, from the
    times of the writes; nothing runs in between. The flusher's device time is not charged.
    """

    PAGE = 4096

    def __init__(self, clock: Callable[[], float] | None = None, writeback: dict | None = None) -> None:
        self._names: dict[str, int] = {}
        self._durable_names: dict[str, int] = {}
        self._inodes: dict[int, _Inode] = {}
        self._next_inode = 0
        self._clock = clock if writeback is not None else None
        self._wb = writeback
        self._ops: collections.deque = collections.deque()  # (t, op, path, ino) not yet committed
        self._refs: dict[int, int] = {}  # names, durable names and pending ops that reach an inode
        self._appends: dict[int, collections.deque] = {}  # ino -> (t first dirtied, end) not written back
        self._rewritten: dict[int, float] = {}  # ino -> time of its last change, for overwritten files

    # -- references, so an inode lives as long as some name, now or after a crash, can reach it

    def _ref(self, ino: int, k: int = 1) -> None:
        self._refs[ino] = self._refs.get(ino, 0) + k
        if self._refs[ino] <= 0:
            del self._refs[ino]
            self._inodes.pop(ino, None)
            self._appends.pop(ino, None)
            self._rewritten.pop(ino, None)

    def _set_name(self, names: dict[str, int], path: str, ino: int | None) -> None:
        old = names.get(path)
        if old == ino:
            return
        if ino is None:
            del names[path]
        else:
            names[path] = ino
            self._ref(ino)
        if old is not None:
            self._ref(old, -1)

    def _log(self, op: str, path: str, ino: int | None) -> None:
        if self._clock is None:
            return
        if ino is not None:
            self._ref(ino)
        self._ops.append((self._clock(), op, path, ino))

    # -- the flusher and the journal

    def _last(self, t: float, period: float, phase: float) -> float | None:
        if t < phase:
            return None
        return phase + math.floor((t - phase) / period) * period

    def _commit_ops(self, upto: float) -> None:
        while self._ops and self._ops[0][0] <= upto:
            _, op, path, ino = self._ops.popleft()
            if op == 'set':
                self._set_name(self._durable_names, path, ino)
            elif op == 'del':
                if path in self._durable_names:
                    self._set_name(self._durable_names, path, None)
            elif op == 'flush':
                self._make_durable(ino)
            if ino is not None:
                self._ref(ino, -1)

    def _make_durable(self, ino: int) -> None:
        node = self._inodes.get(ino)
        if node is None:
            return
        node.dur, node.dur_len = node.buf, len(node.buf)
        self._appends.pop(ino, None)
        self._rewritten.pop(ino, None)

    def _fold(self) -> None:
        if self._clock is None:
            return
        wb, now = self._wb, self._clock()
        commit = self._last(now, wb['commit'], wb['commit_phase'])
        if commit is None:
            return
        tick = self._last(commit, wb['interval'], wb['phase'])
        if tick is not None:
            expired = tick - wb['expire']
            for ino in sorted(self._rewritten):
                if self._rewritten[ino] <= expired:
                    self._make_durable(ino)
            for ino in sorted(self._appends):
                hist, node = self._appends[ino], self._inodes[ino]
                last = None
                for t, end in hist:
                    if t <= expired:
                        last = (t, end)
                if last is None:
                    continue
                # the page holding the last expired byte went out at the first flush after it expired,
                # with what the file held then; bytes after that flush dirty the page again
                first = wb['phase'] + math.ceil((last[0] + wb['expire'] - wb['phase']) / wb['interval']) * wb['interval']
                length = max([node.dur_len] + [end for t, end in hist if t <= first])
                durable = min(length, -(-last[1] // self.PAGE) * self.PAGE)
                if durable > node.dur_len:
                    node.dur, node.dur_len = node.buf, durable
                while hist and (hist[0][0] <= expired or hist[0][1] <= node.dur_len):
                    hist.popleft()
                if not hist:
                    del self._appends[ino]
        self._commit_ops(commit)

    # -- crash

    def crash(self, rng: random.Random) -> None:
        """Lose everything not yet on the device. With a clock, the writeback state is folded up to now, pending
        journal operations are dropped, the names return to their last committed state and every file keeps only its
        durable bytes. Without one, the names return to the last fsync_dir and each file's unsynced changes survive
        whole, in part or not at all, drawn from `rng`."""
        if self._clock is not None:
            self._fold()
            for _, _, _, ino in self._ops:
                if ino is not None:
                    self._ref(ino, -1)
            self._ops.clear()
            self._appends.clear()
            self._rewritten.clear()
            for path in sorted(self._names):
                self._set_name(self._names, path, None)
            for path, ino in sorted(self._durable_names.items()):
                self._set_name(self._names, path, ino)
            fresh = {}
            for ino in sorted(set(self._names.values())):
                node = self._inodes[ino]
                content = bytes(node.dur[:node.dur_len]) if node.dur is not None else b''
                fresh[ino] = _Inode(content)
                fresh[ino].dur, fresh[ino].dur_len = fresh[ino].buf, len(content)
            for ino in sorted(self._inodes):
                if ino not in fresh:
                    self._refs.pop(ino, None)
            self._inodes = fresh
            return
        self._names = dict(self._durable_names)
        self._inodes = {ino: self._inodes[ino].after_crash(rng) for _, ino in sorted(self._names.items())}

    def inode_count(self) -> int:
        return len(self._inodes)

    def _inode(self, path: str) -> int:
        if path not in self._names:
            raise DiskError('no such file: %s' % path)
        return self._names[path]

    def _release(self, ino: int) -> None:
        if ino not in set(self._durable_names.values()):
            self._inodes.pop(ino, None)

    # -- operations

    def write(self, path: str, data: bytes) -> None:
        """Replace the contents of `path` with `data`, creating the file if needed. The bytes are volatile: with a
        clock a new file's bytes wait for writeback from now, and a rewritten file is marked rewritten so that only
        an fsync makes it durable."""
        self._fold()
        if path not in self._names:
            self._next_inode += 1
            ino = self._next_inode
            self._inodes[ino] = _Inode()
            if self._clock is not None:
                self._set_name(self._names, path, ino)
                self._log('set', path, ino)
            else:
                self._names[path] = ino
            node = self._inodes[ino]
            node.buf = bytearray(data)
            if self._clock is not None:
                node.dur, node.dur_len = node.buf, 0
                if data:
                    self._appends[ino] = collections.deque([(self._clock(), len(data))])
            return
        ino = self._names[path]
        self._inodes[ino].buf = bytearray(data)
        if self._clock is not None:
            self._appends.pop(ino, None)
            self._rewritten[ino] = self._clock()

    def append(self, path: str, data: bytes) -> None:
        """Append `data` to `path`, creating it if needed. With a clock, appended bytes join the file's writeback
        history at the current time, unless the file was rewritten since its last sync, in which case only an fsync
        makes them durable."""
        if path not in self._names:
            self.write(path, data)
            return
        self._fold()
        ino = self._names[path]
        node = self._inodes[ino]
        node.buf += data
        if self._clock is None or not data:
            return
        t = self._clock()
        if ino in self._rewritten or node.buf is not node.dur:
            self._rewritten[ino] = t
            return
        hist = self._appends.setdefault(ino, collections.deque())
        if hist and hist[-1][0] == t:
            hist[-1] = (t, len(node.buf))
        else:
            # bytes landing in a page an earlier append left dirty join that page, which keeps its first
            # dirtying time; _fold rounds the written-back end up to the page for that reason
            hist.append((t, len(node.buf)))

    def read(self, path: str, offset: int = 0, length: int | None = None) -> bytes:
        buf = self._inodes[self._inode(path)].buf
        return bytes(buf[offset:] if length is None else buf[offset:offset + length])

    def fsync(self, path: str) -> None:
        self.fsync_end(self.fsync_begin(path))

    def fsync_begin(self, path: str) -> tuple[int, bytearray, int, int]:
        """What an fsync called now covers: the inode, its current buffer and length, and the bytes it
        must write (the dirty bytes). The sync follows the inode, so a rename before it completes does
        not matter, and bytes written after the call stay volatile."""
        ino = self._inode(path)
        node = self._inodes[ino]
        dirty = len(node.buf) - node.dur_len if node.buf is node.dur else len(node.buf)
        return ino, node.buf, len(node.buf), dirty

    def fsync_end(self, covered: tuple[int, bytearray, int, int]) -> None:
        """Complete an fsync begun with `fsync_begin`: the covered bytes of the inode become durable and, with a clock,
        the running journal transaction commits, as on ext4. A file unlinked and released in the meantime, or one a
        later sync already covered, is left as it is."""
        ino, buf, length, _ = covered
        self._fold()
        node = self._inodes.get(ino)
        if node is None:
            return  # unlinked and released: nothing left to make durable
        if self._clock is not None:
            self._commit_ops(math.inf)  # ext4: an fsync commits the running transaction
        if node.dur is buf and node.dur_len >= length:
            return  # a later sync already covered it
        node.dur, node.dur_len = buf, length
        if self._clock is not None and node.buf is buf:
            hist = self._appends.get(ino)
            while hist and hist[0][1] <= length:
                hist.popleft()
            if hist is not None and not hist:
                del self._appends[ino]
            if len(buf) == length:
                self._rewritten.pop(ino, None)

    def size(self, path: str) -> int:
        return len(self._inodes[self._inode(path)].buf)

    def fsync_dir(self) -> None:
        if self._clock is not None:
            self._fold()
            self._commit_ops(math.inf)
            return
        self._durable_names = dict(self._names)
        durable = set(self._names.values())
        self._inodes = {ino: self._inodes[ino] for ino in sorted(self._inodes) if ino in durable}

    def rename(self, src: str, dst: str) -> None:
        """Rename `src` to `dst`, replacing any file at `dst`. With a clock, the change goes into the journal, with a
        flush of the renamed file's data when it replaces one (ext4's auto_da_alloc). Without one, the rename is
        durable only after fsync_dir."""
        self._fold()
        ino = self._inode(src)
        if src == dst:
            return
        old = self._names.get(dst)
        if self._clock is not None:
            self._set_name(self._names, dst, ino)
            self._set_name(self._names, src, None)
            self._log('set', dst, ino)
            self._log('del', src, None)
            if old is not None:
                self._log('flush', dst, ino)  # auto_da_alloc
            return
        self._names[dst] = ino
        del self._names[src]
        if old is not None:
            self._release(old)

    def delete(self, path: str) -> None:
        self._fold()
        ino = self._inode(path)
        if self._clock is not None:
            self._set_name(self._names, path, None)
            self._log('del', path, None)
            return
        del self._names[path]
        self._release(ino)

    def exists(self, path: str) -> bool:
        return path in self._names

    def list(self, prefix: str) -> list[str]:
        return sorted(p for p in self._names if p.startswith(prefix))


class _DiskView:
    """The async face of a SimDisk that one incarnation of a node sees.

    Writes, appends and metadata operations (rename, delete, exists, list) work on the page cache and
    directory cache and complete at once. fsync, fsync_dir and read go to the device (World._disk_io),
    sized by the dirty bytes, one metadata block, and the bytes read; reads have no page cache yet. An
    operation is applied when it completes, whether or not the caller is still waiting, unless the node
    has crashed in between. Data is copied when the call is made."""

    def __init__(self, world: 'World', rt: 'SimRuntime', disk: SimDisk):
        self._world, self._rt, self._disk = world, rt, disk

    def _op(self, fn: Callable[[], Any], io: Callable[[], int] | None = None) -> _Suspend:
        world, rt = self._world, self._rt

        def arm(task: Task, token: int) -> None:
            def complete(result: Callable[[], Any]) -> None:
                try:
                    value = result()
                except BaseException as e:  # noqa: BLE001 - delivered to the caller, as an I/O error would be
                    world._wake(task, token, exc=e)
                    return
                world._wake(task, token, value)
            try:
                size = io() if io is not None else None
            except BaseException as e:  # noqa: BLE001 - e.g. a missing file: fails at once
                def fail(err: BaseException = e) -> Any:
                    raise err
                world._schedule(0.0, lambda: complete(fail), lambda: rt.alive)
                return
            delay = 0.0 if size is None else world._disk_io(rt.name, size)
            world._schedule(delay, lambda: complete(fn), lambda: rt.alive)
        return _Suspend(arm)

    def write(self, path: str, data: bytes) -> _Suspend:
        data = bytes(data)
        return self._op(lambda: self._disk.write(path, data))

    def append(self, path: str, data: bytes) -> _Suspend:
        data = bytes(data)
        return self._op(lambda: self._disk.append(path, data))

    def read(self, path: str, offset: int = 0, length: int | None = None) -> _Suspend:
        def io() -> int:
            available = max(0, self._disk.size(path) - offset)
            return available if length is None else min(length, available)
        return self._op(lambda: self._disk.read(path, offset, length), io)

    def fsync(self, path: str) -> _Suspend:
        covered: list = []

        def io() -> int:
            covered.append(self._disk.fsync_begin(path))
            return covered[0][3]
        return self._op(lambda: self._disk.fsync_end(covered[0]), io)

    def fsync_dir(self) -> _Suspend:
        return self._op(self._disk.fsync_dir, lambda: 4096)

    def rename(self, src: str, dst: str) -> _Suspend:
        return self._op(lambda: self._disk.rename(src, dst))

    def delete(self, path: str) -> _Suspend:
        return self._op(lambda: self._disk.delete(path))

    def exists(self, path: str) -> _Suspend:
        return self._op(lambda: self._disk.exists(path))

    def list(self, prefix: str) -> _Suspend:
        return self._op(lambda: self._disk.list(prefix))


@dataclass
class Crack:
    """An interval during which a monitored condition's margin was zero or below."""
    name: str
    kind: str
    medium: str
    start: float
    end: float | None = None


class _Monitor:
    __slots__ = ('name', 'kind', 'medium', 'period', 'margin', 'next', 'open')

    def __init__(self, name: str, kind: str, medium: str, period: float, margin: Callable[[], float], start: float):
        self.name, self.kind, self.medium, self.period, self.margin = name, kind, medium, period, margin
        self.next, self.open = start, None


class World:
    """A simulated deployment: the clock, the scheduler and the nodes."""

    _COMPACT_MIN = 1024

    def __init__(self, seed: int):
        self.seed = seed
        self._now = 0.0
        self._seq = 0
        self._heap: list[tuple[float, float, int, Callable[[], None], Callable[[], bool] | None]] = []
        digest = hashlib.sha256(json.dumps([seed, 'sched']).encode('utf-8')).digest()
        self._sched = random.Random(int.from_bytes(digest[:8], 'big'))
        self._finished: list[Task] = []
        self.nodes: dict[str, SimRuntime] = {}
        self.net = Network()
        self._egress_free: dict[str, float] = {}
        self._ingress_free: dict[str, float] = {}
        self._conns: dict[tuple[str, int, str, int], float] = {}  # stream -> last delivery time
        self._calls: dict[int, tuple[str, str, int, Callable[[], None]]] = {}  # open calls
        self._served: dict[int, tuple[str, str, Any]] = {}  # calls being served: caller, callee, caller_gone event
        self._hosts_down: set[str] = set()
        self.disks: dict[str, SimDisk] = {}
        self._disk_default: dict[str, float] | None = dict(self.DISK_PROFILE)
        self._disk_profiles: dict[str, dict[str, float] | None] = {}
        self._disk_free: dict[str, float] = {}
        self._graveyard: list[Coroutine] = []
        self.recorder = Recorder()
        self._running: Task | None = None
        self._ids = 0
        self._events = 0
        self.drivers = Drivers(self.seed, self._driver_changed)
        self._clocks: dict[str, _HostClock] = {}
        self._monitors: list[_Monitor] = []
        self._cpus: dict[str, _Cpu] = {}
        self._steal_episodes: dict[str, list] = {}
        self._memory: dict[str, dict] = {}
        self._writeback: dict | None = None
        self.writeback()
        self.ooms: list[tuple[float, str]] = []
        self._restarts: dict[str, dict] = {}
        self._held: dict[str, dict] = {}
        self._deleted: set[str] = set()  # pods deleted for good: their names and volumes are free
        self.conditions: list[tuple[float, str, float]] = []
        self._cracks: list[Crack] = []
        self._compact_at = self._COMPACT_MIN
        self.errors: list[tuple[str, BaseException]] = []

    def now(self) -> float:
        """True time. A host sees its own clocks (SimRuntime.monotonic and wall)."""
        return self._now

    # drivers ------------------------------------------------------------------------------------

    def _driver_changed(self, name: str) -> None:
        if name == 'clock':
            self._clocks = {}
        elif name == 'cpu.steal':
            self._steal_episodes = {}
            for cpu_name in sorted(self._cpus):
                self._cpus[cpu_name].refresh()
        elif name == 'loss':
            params = self.drivers.params('loss')
            self.net.drop_rate(params['p'] if params else 0.0)

    def _clock(self, name: str) -> '_HostClock':
        if name not in self._clocks:
            self._clocks[name] = _HostClock(self, name, self.drivers.params('clock'))
        return self._clocks[name]

    def set_clock(self, name: str, offset: float, drift: float) -> None:
        """Fix one host's clock, undisciplined: monotonic = true time * (1 + drift), wall = offset +
        monotonic. For scenarios that need an exact clock; the clock driver is the production model."""
        if drift <= -1:
            raise ValueError('drift %r would stop or reverse the clock' % drift)
        self._clocks[name] = _HostClock(self, name, None, fixed=(float(offset), float(drift)))

    def time_source(self, name: str, reachable: bool, at: float | None = None) -> None:
        """Make host `name`'s time source reachable or not from true time `at` (default now) onwards."""
        at = self._now if at is None else float(at)
        if at < self._now:
            raise ValueError('cannot change the past: %r < %r' % (at, self._now))
        self._clock(name).reach.append((at, bool(reachable)))

    def clock_step(self, name: str, delta: float) -> None:
        """Step host `name`'s wall clock by `delta` seconds now (a VM migration, an operator, a leap)."""
        self._clock(name).steps.append((self._now, float(delta)))

    def _wall(self, name: str) -> float:
        return self._clock(name).wall(self._now)

    def _monotonic(self, name: str) -> float:
        return self._clock(name).monotonic(self._now)

    def _true_delay(self, name: str, delay: float) -> float:
        """A duration in host `name`'s monotonic seconds, in true seconds, at the current clock rate.
        The rate changes only at polls and by parts per million, so the error is negligible."""
        return delay / (1.0 + self._clock(name).rate(self._now))

    # A cloud block volume at its baseline (a general-purpose SSD volume: 3,000 IOPS, 125 MiB/s, about
    # a millisecond per access). The family runs on such volumes under Kubernetes; local NVMe is faster.
    DISK_PROFILE = {'latency': 0.001, 'iops': 3000.0, 'bandwidth': 125.0 * 2 ** 20}

    def disk_profile(self, profile: dict[str, float] | None, host: str | None = None) -> None:
        """Set the disk device for every host or one: {'latency', 'iops', 'bandwidth'}, or None for a
        disk whose operations cost nothing."""
        if profile is not None:
            profile = {k: float(profile[k]) for k in ('latency', 'iops', 'bandwidth')}
            if profile['latency'] < 0 or profile['iops'] <= 0 or profile['bandwidth'] <= 0:
                raise ValueError('need latency >= 0, iops > 0 and bandwidth > 0')
        if host is None:
            self._disk_default = profile
        else:
            self._disk_profiles[host] = profile

    def disk_profile_of(self, host: str) -> dict[str, float] | None:
        return self._disk_profiles.get(host, self._disk_default)

    def _disk_io(self, host: str, size: int) -> float:
        """Delay until a device operation of `size` bytes issued now completes. The device takes
        operations in order, each holding it for max(1 / iops, size / bandwidth); an operation
        completes its transfer and the access latency after it starts."""
        profile = self.disk_profile_of(host)
        if profile is None:
            return 0.0
        start = max(self._now, self._disk_free.get(host, 0.0))
        transfer = size / profile['bandwidth']
        self._disk_free[host] = start + max(1.0 / profile['iops'], transfer)
        return start + transfer + profile['latency'] - self._now

    def configure_cpu(self, name: str, cores: float, quota: float | None = None, period: float = 0.1) -> None:
        """Give host `name` a processor-sharing CPU. A host without one runs compute() at no cost."""
        self._cpus[name] = _Cpu(self, name, cores, quota, period)

    def _steal(self, host: str, t: float) -> tuple[float, float]:
        """The share of host's cores stolen at time t, and when that next changes. Episodes are drawn
        lazily, in order, from the driver's stream per host, so they add no events of their own."""
        params = self.drivers.params('cpu.steal')
        if params is None:
            return 0.0, math.inf
        episodes = self._steal_episodes.get(host)
        if episodes is None:
            rng = self.drivers.rng('cpu.steal', host)
            start = rng.expovariate(params['rate'])
            episodes = self._steal_episodes[host] = [rng, [(start, start + rng.expovariate(1 / params['mean']))]]
        rng, spans = episodes
        while spans[-1][1] <= t:
            start = spans[-1][1] + rng.expovariate(params['rate'])
            spans.append((start, start + rng.expovariate(1 / params['mean'])))
        i = bisect.bisect_right(spans, (t, math.inf))  # spans are disjoint and in order; the last ends after t
        if i > 0 and spans[i - 1][1] > t:
            return params['share'], spans[i - 1][1]
        return 0.0, spans[i][0]

    def stalls(self, host: str) -> list[tuple[float, float]]:
        """The stalls of host's current process that have begun (ground truth, for tests and monitors)."""
        return self.nodes[host]._stalls()

    def steal_episodes(self, host: str, until: float) -> list[tuple[float, float, float]]:
        """The steal episodes of host that began before `until`: (start, end, share)."""
        params = self.drivers.params('cpu.steal')
        if params is None:
            return []
        self._steal(host, until)
        return [(s, e, params['share']) for s, e in self._steal_episodes[host][1] if s < until]

    def cpu_stats(self, name: str) -> dict[str, float]:
        return self._cpus[name].stats(self._now)

    def writeback(self, expire: float | None = 30.0, interval: float = 5.0, commit: float = 5.0,
                  phase: float | None = None) -> None:
        """How the hosts created from now on make written data durable (see SimDisk). The defaults are
        Linux's dirty_expire_centisecs (30 s) and dirty_writeback_centisecs (5 s) and ext4's journal
        commit interval (5 s); each host's flusher and journal tick at their own phase, drawn per host,
        unless `phase` fixes both. writeback(None) keeps only what POSIX promises."""
        if expire is None:
            self._writeback = None
            return
        if expire < 0 or interval <= 0 or commit <= 0:
            raise ValueError('expire must be non-negative, interval and commit positive')
        self._writeback = {'expire': float(expire), 'interval': float(interval), 'commit': float(commit),
                           'phase': phase, 'commit_phase': phase, 'fixed_phase': phase}

    def disk_phase(self, name: str) -> float | None:
        """When host `name`'s kernel flusher ticks inside its interval (None for a POSIX-only disk)."""
        wb = self.disks[name]._wb
        return None if wb is None else wb['phase']

    def configure_memory(self, name: str, limit: float | None = None, gogc: float = 100.0,
                         memlimit: float | None = None, scan_rate: float = 1e9) -> None:
        """Give host `name`'s processes a garbage-collected heap (see _Heap). limit: the container's
        memory limit in bytes, past which the OOM killer acts (None: none); gogc and memlimit: the
        runtime's GOGC and GOMEMLIMIT; scan_rate: bytes marked per CPU-second (an Estimate). A host
        without it tracks no memory."""
        if gogc <= 0 or scan_rate <= 0 or (limit is not None and limit <= 0) or (memlimit is not None and memlimit <= 0):
            raise ValueError('gogc, scan_rate, limit and memlimit must be positive')
        self._memory[name] = {'limit': limit, 'gogc': float(gogc), 'memlimit': memlimit, 'scan_rate': float(scan_rate)}

    def memory_stats(self, name: str) -> dict | None:
        heap = self.nodes[name]._heap
        if heap is None:
            return None
        return {'live': heap.live, 'heap': heap.heap, 'cycles': list(heap.cycles)}

    def _oom(self, rt: 'SimRuntime') -> None:
        """The OOM killer acts asynchronously: the process is killed in an event of its own, never in
        the middle of the step that allocated."""
        def kill() -> None:
            if self.nodes[rt.name] is rt and rt.alive:
                self.ooms.append((self._now, rt.name))
                self.crash(rt.name)
        self._schedule(0.0, kill)

    # monitors -----------------------------------------------------------------------------------

    def monitor(self, name: str, *, kind: str, medium: str, period: float, margin: Callable[[], float]) -> None:
        """Sample `margin()` every `period` true seconds from now. A margin of zero or below opens a
        crack, a positive one closes it. A sample at time t sees every event at t. Kind 'contract' marks
        a component's own guarantee. Sampling
        adds no events, draws nothing and changes nothing: it is the ground truth's view."""
        if period <= 0:
            raise ValueError('monitor period must be positive')
        self._monitors.append(_Monitor(name, kind, medium, float(period), margin, self._now))

    def _sample_until(self, t: float, inclusive: bool) -> None:
        while self._monitors:
            m = min(self._monitors, key=lambda x: x.next)  # ties: registration order
            if m.next > t or (m.next == t and not inclusive):
                return
            value = float(m.margin())
            self.conditions.append((m.next, m.name, value))
            if value <= 0 and m.open is None:
                m.open = Crack(m.name, m.kind, m.medium, m.next)
                self._cracks.append(m.open)
            elif value > 0 and m.open is not None:
                m.open.end = m.next
                m.open = None
            m.next += m.period

    def cracks(self) -> list[Crack]:
        return list(self._cracks)

    def node(self, name: str, zone: str = 'z0', disk_of: str | None = None) -> 'SimRuntime':
        """A new host. A name freed by `delete` may be used again (a later pod of the same name, a new
        incarnation). With `disk_of`, the host takes over that deleted pod's volume instead of a new disk."""
        incarnation = 0
        if name in self.nodes:
            if name not in self._deleted:
                raise ValueError('node %s exists' % name)
            incarnation = self.nodes[name].incarnation + 1
            self._deleted.discard(name)
        if disk_of is not None:
            if disk_of not in self._deleted:
                raise ValueError('the volume of %s is attached to a running pod' % disk_of)
            self.disks[name] = self.disks.pop(disk_of)
            rt = SimRuntime(self, name, zone, incarnation=incarnation)
            self.nodes[name] = rt
            return rt
        wb = None
        if self._writeback is not None:
            wb = dict(self._writeback)
            digest = hashlib.sha256(('%d/%s/_writeback' % (self.seed, name)).encode('utf-8')).digest()
            draw = random.Random(int.from_bytes(digest[:8], 'big'))
            interval_phase, commit_phase = draw.random() * wb['interval'], draw.random() * wb['commit']
            if wb.pop('fixed_phase') is None:
                wb['phase'], wb['commit_phase'] = interval_phase, commit_phase
        self.disks[name] = SimDisk(self.now, wb)
        rt = SimRuntime(self, name, zone, incarnation=incarnation)
        self.nodes[name] = rt
        return rt

    def delete(self, name: str) -> None:
        """A pod deleted for good: its process stops, nothing restarts it, and its name and its volume are free."""
        self._restarts.pop(name, None)
        self.crash(name)
        self._deleted.add(name)

    def crash(self, name: str, host: bool = False) -> None:
        """Kill a node's process: its tasks stop without cleanup. The host's kernel survives: it closes the
        process's connections, so every caller waiting on it is reset one latency later if the path back
        is open, and it keeps the page cache, so everything the process wrote survives, synced or not.
        With host=True the whole host goes down instead: nothing is reset, nothing answers, callers
        time out, and the disk keeps only what was synced (POSIX crash semantics, SimDisk.crash)."""
        rt = self.nodes[name]
        if not rt.alive:
            return
        rt.alive = False
        if host:
            self._hosts_down.add(name)
        if name in self._cpus:
            self._cpus[name].stop_gc()
        for cid, (caller, callee, inc, reset) in sorted(self._calls.items()):
            if caller == name and not self.nodes[caller].alive:
                del self._calls[cid]
            elif (callee, inc) == (name, rt.incarnation) and not host and self.net.connected(name, caller):
                self._schedule(self.net.one_way(rt.rng('net'), name, caller), reset)
        for cid, (caller, callee, gone) in sorted(self._served.items()):
            if callee == name:  # the handler dies with its process
                del self._served[cid]
            elif caller == name:  # the dead process's kernel resets its side of the connection
                del self._served[cid]
                if not host and self.net.connected(name, callee):
                    self._schedule(self.net.one_way(rt.rng('net.rst'), name, callee), gone.set)
        for task in list(rt._tasks.values()):
            task.kill()
        rt._tasks = {}
        if host:
            self.disks[name].crash(rt.rng('_crash'))
        policy = self._restarts.get(name)
        if policy is not None and not host:
            if self._now - policy['started'] >= policy['reset_after']:
                policy['backoff'] = policy['initial']
            delay = policy['backoff']
            policy['backoff'] = min(policy['backoff'] * 2, policy['cap'])

            def again() -> None:
                if not self.nodes[name].alive and name not in self._hosts_down:
                    policy['started'] = self._now
                    self.restart(name, policy['main'])
            self._schedule(delay, again)

    def _caller_left(self, cid: int) -> None:
        """A live caller gave up on a call (deadline or cancellation): the reset reaches the handler's side
        one latency later, as gRPC's RST_STREAM does. A crashed caller is handled by `crash`."""
        entry = self._served.pop(cid, None)
        if entry is None:
            return
        caller, callee, gone = entry
        if self.nodes[caller].alive and self.net.connected(caller, callee):
            self._schedule(self.net.one_way(self.nodes[caller].rng('net.rst'), caller, callee), gone.set)

    def restart_policy(self, name: str, main: Callable[['SimRuntime'], Coroutine], initial: float = 10.0,
                       cap: float = 300.0, reset_after: float = 600.0) -> None:
        """The kubelet's restartPolicy Always for node `name`: after its process is killed (not its host), a
        new incarnation runs `main` on the surviving disk after a backoff of `initial` seconds, doubling up
        to `cap`, reset once an incarnation has run `reset_after` seconds (Kubernetes' documented 10 s,
        5 minutes and 10 minutes)."""
        self._restarts[name] = {'main': main, 'initial': initial, 'cap': cap, 'reset_after': reset_after,
                                'backoff': initial, 'started': self._now}

    def hold_down(self, name: str) -> dict:
        """Crash node `name` and keep it down, as a lost machine stays down: its restart policy is set aside
        until `bring_back`. Returns a copy of the policy as it stood."""
        policy = self._restarts.pop(name)
        self._held[name] = policy
        self.crash(name)
        return dict(policy)

    def bring_back(self, name: str) -> 'SimRuntime':
        """End a `hold_down`: restore the node's restart policy, counted as started now, and restart it."""
        policy = self._held.pop(name)
        self._restarts[name] = policy
        policy['started'] = self._now
        return self.restart(name, policy['main'])

    def restart(self, name: str, main: Callable[['SimRuntime'], Coroutine]) -> 'SimRuntime':
        """Start a new incarnation of a crashed node on its surviving disk and run `main(rt)`."""
        old = self.nodes[name]
        if old.alive:
            raise ValueError('node %s is running; crash it first' % name)
        rt = SimRuntime(self, name, old.zone, incarnation=old.incarnation + 1)
        self._hosts_down.discard(name)
        self.nodes[name] = rt
        self._spawn(rt, main(rt), 'main', from_world=True)
        return rt

    def after(self, delay: float, action: Callable[[], None], live: Callable[[], bool] | None = None) -> None:
        """Run `action` `delay` seconds from now. A `live` check that returns False when the event comes due
        drops it without moving the clock. Model code outside the simulator schedules through this or `at`."""
        self._schedule(delay, action, live)

    def at(self, moment: float, action: Callable[[], None], live: Callable[[], bool] | None = None) -> None:
        """Run `action` at the absolute simulated time `moment`, which must not be in the past."""
        if moment < self._now:
            raise ValueError('cannot schedule at %.6f s, the clock reads %.6f s' % (moment, self._now))
        self._schedule(moment - self._now, action, live)

    def _schedule(self, delay: float, action: Callable[[], None], live: Callable[[], bool] | None = None) -> None:
        """Run `action` after `delay`. If `live` is given and returns False when the event comes due, the
        event is dropped without moving the clock, so a cancelled timer leaves no trace in time."""
        self._seq += 1
        heapq.heappush(self._heap, (self._now + delay, self._sched.random(), self._seq, action, live))
        if len(self._heap) > self._compact_at:
            self._heap = [e for e in self._heap if e[4] is None or e[4]()]
            heapq.heapify(self._heap)
            self._compact_at = max(self._COMPACT_MIN, 2 * len(self._heap))

    def _lost(self, src: str, packets: int) -> bool:
        p = self.net._drop
        return p > 0 and self.drivers.rng('loss', src).random() < 1.0 - (1.0 - p) ** packets

    def _egress(self, src: str, size: int) -> float:
        """Reserve the sender's interface; return when the message starts to leave."""
        start = max(self._now, self._egress_free.get(src, 0.0))
        bw = self.net.bw(src)
        self._egress_free[src] = start + (size / bw if bw else 0.0)
        return start

    def _arrival(self, src: str, dst: str, t0: float, size: int, delay: float,
                 then: Callable[[float], None]) -> None:
        """Call then(t) with the time t at which a message leaving src at t0 has fully arrived at dst.
        Serialization is pipelined: the receiver's interface starts when the first bytes arrive (or
        when it is free) and cannot finish before the sender's has, so concurrent senders queue at a
        common receiver (incast). The interface is claimed when the first bytes arrive, in arrival
        order, so a far sender's message never holds it against a near one that arrives first."""
        bw_out, bw_in = self.net.bw(src), self.net.bw(dst)
        ser_out = size / bw_out if bw_out else 0.0
        ser_in = size / bw_in if bw_in else 0.0
        if not ser_in:
            then(t0 + ser_out + delay)
            return

        def head() -> None:
            in_start = max(self._now, self._ingress_free.get(dst, 0.0))
            self._ingress_free[dst] = in_start + ser_in
            then(max(in_start + ser_in, t0 + ser_out + delay))
        self._schedule(t0 + delay - self._now, head)

    def _recovery(self, src: str, dst: str, size: int, delay: float) -> float:
        """Extra time loss costs a multi-segment message that is not lost at its tail: fast retransmit
        recovers the segments lost before the tail in one round trip, and sustained loss caps the
        congestion window, so the transfer runs no faster than MSS / RTT * sqrt(3 / 2p) (Mathis and
        coauthors, 1997)."""
        p, segments = self.net._drop, math.ceil(size / self.net.MSS)
        if p == 0 or segments <= 1:
            return 0.0
        extra = 2 * delay if self._lost(src, segments - 1) else 0.0
        if delay > 0:
            rate = self.net.MSS / (2 * delay) * math.sqrt(1.5 / p)
            bw = min(b for b in (self.net.bw(src), self.net.bw(dst), math.inf) if b)
            extra += max(0.0, size / rate - size / bw)
        return extra

    def _stream(self, src: str, dst: str, size: int, action: Callable[[], None],
                live: Callable[[], bool] | None = None, reset: Callable[[], None] | None = None,
                rto: float | None = None, retries: int | None = None, stop: Callable[[], bool] | None = None,
                ordered: bool = True) -> None:
        """Carry one message on the stream (TCP) from src to dst.

        Loss and cuts cost time: an attempt whose tail segment is lost, or that meets a cut path or a
        silent host, is retransmitted after the retransmission timeout, starting at rto_min and doubling
        up to rto_max. After `retries` retransmissions the connection is declared dead one more timeout
        later and `reset` runs at the sender. A message reaching a process that is down, or a later
        incarnation than it was sent to, is answered by a reset, which reaches the sender one latency
        later. Messages from one incarnation to another arrive in the order sent, so a message waiting
        for retransmission holds back the ones behind it (head-of-line blocking). A sender that dies
        stops retransmitting; a message already delivered still arrives.

        A connection's opening segments retransmit on their own timer: `rto` (the first timeout) and
        `retries` replace the defaults, and `stop()` returning True abandons the attempt (a dial that
        timed out). A message that is alone on its connection (`ordered=False`) waits for nothing
        sent before it."""
        sender = self.nodes[src]
        if not sender.alive:
            return
        delay = self.net.one_way(sender.rng('net'), src, dst)
        target = self.nodes.get(dst)
        if target is None:
            return  # no such host: nothing ever answers
        start = self._egress(src, size)
        if ordered:
            order = self._order_slot((src, sender.incarnation, dst, target.incarnation))
        else:
            def order(at: float | None, fn: Callable[[], None] | None = None,
                      live: Callable[[], bool] | None = None) -> None:
                if at is not None:
                    self._schedule(at - self._now, fn, live)
        limit = self.net.retries if retries is None else retries

        def arrive() -> None:
            if dst in self._hosts_down:
                return  # a host that is down answers nothing
            if self.nodes[dst] is target and target.alive:
                action()
            elif reset is not None and self.net.connected(dst, src):
                self._schedule(delay, reset)

        def attempt(t0: float, rto: float, tries: int) -> None:
            if self.nodes[src] is not sender or not sender.alive or (stop is not None and stop()):
                order(None)
                return
            if (self.net.connected(src, dst) and dst not in self._hosts_down
                    and not self._lost(src, 1)):
                self._arrival(src, dst, t0, size, delay,
                              lambda done: order(done + self._recovery(src, dst, size, delay), arrive, live))
                return
            if tries >= limit:
                order(None)
                if reset is not None:
                    self._schedule(rto, reset)
                return
            self._schedule(rto, lambda: attempt(self._now, min(2 * rto, self.net.rto_max), tries + 1))
        attempt(start, self.net.rto_min if rto is None else rto, 0)

    def _dial(self, src: str, dst: str, given_up: Callable[[], bool], opened: Callable[[], None],
              refused: Callable[[], None]) -> None:
        """Open a new connection: a SYN to dst and a SYN-ACK back, each retransmitted on the SYN timer
        until `given_up()`. `opened` runs at the dialer when the SYN-ACK arrives, `refused` when the
        target process is down on a live host (a reset). A dial nobody waits for any more is ignored."""
        net = self.net

        def syn_ack_arrived() -> None:
            if not given_up():
                opened()

        def syn_arrived() -> None:
            self._stream(dst, src, net.SYN_SIZE, syn_ack_arrived, rto=net.SYN_RTO, retries=net.SYN_RETRIES,
                         stop=given_up, ordered=False)
        self._stream(src, dst, net.SYN_SIZE, syn_arrived, reset=refused, rto=net.SYN_RTO,
                     retries=net.SYN_RETRIES, stop=given_up, ordered=False)

    def _order_slot(self, key: tuple[str, int, str, int]) -> Callable[..., None]:
        """Reserve the next place on stream `key`; the returned function resolves it, with a delivery
        time and action, or with None for a message that will never arrive. Deliveries leave in order:
        no message is delivered before the one sent ahead of it."""
        queue = self._conns.setdefault(key, [0.0, collections.deque()])  # [last delivery, slots]
        slot: list = [False, None]
        queue[1].append(slot)

        def resolve(at: float | None, fn: Callable[[], None] | None = None,
                    live: Callable[[], bool] | None = None) -> None:
            slot[0], slot[1] = True, None if at is None else (at, fn, live)
            slots = queue[1]
            while slots and slots[0][0]:
                ready = slots.popleft()[1]
                if ready is None:
                    continue
                at, fn, live = ready
                queue[0] = at = max(at, queue[0])
                self._schedule(at - self._now, fn, live)
        return resolve

    def _datagram(self, src: str, dst: str, size: int, action: Callable[[], None]) -> None:
        """Carry one datagram (UDP): lost if any of its fragments is lost, if the path is cut when it is
        sent or when it arrives, or if the receiving process is not the one alive at sending. Never
        retransmitted, never ordered."""
        sender = self.nodes[src]
        if not sender.alive:
            return
        delay = self.net.one_way(sender.rng('net'), src, dst)
        target = self.nodes.get(dst)
        start = self._egress(src, size)
        if (target is None or dst in self._hosts_down or not self.net.connected(src, dst, 'datagram')
                or self._lost(src, math.ceil(size / self.net.FRAGMENT))):
            return

        def arrive() -> None:
            if self.nodes[dst] is target and target.alive and self.net.connected(src, dst, 'datagram'):
                action()
        self._arrival(src, dst, start, size, delay, lambda done: self._schedule(done - self._now, arrive))

    def run(self, until: float | None = None) -> None:
        """Run events in order until none is left or the next one lies after `until`. Failures nobody
        retrieved are reported when the run goes quiet, or at end(); a run stepped with `until` leaves
        a task time to retrieve its child's failure later."""
        while self._heap and (until is None or self._heap[0][0] <= until):
            when, _, _, action, live = heapq.heappop(self._heap)
            if live is not None and not live():
                continue
            self._sample_until(when, inclusive=False)
            self._now = when
            self._events += 1
            action()
        if until is not None and until > self._now:
            self._sample_until(float(until), inclusive=True)
            self._now = float(until)
        else:
            self._sample_until(self._now, inclusive=True)
        if not self._heap:
            self._report_unretrieved()

    def end(self) -> None:
        """End the run: every failure no task has retrieved becomes an error."""
        self._report_unretrieved()

    def _report_unretrieved(self) -> None:
        for task in self._finished:
            if task.state == _FAILED and not task.retrieved:
                task.retrieved = True
                self.errors.append((task.name, task.exc))
        self._finished = [t for t in self._finished if not t.retrieved]

    def _spawn(self, rt: 'SimRuntime', coro: Coroutine, name: str, from_world: bool = False) -> Task:
        running = self._running
        if running is not None and running.node != rt.name and not from_world:
            coro.close()
            raise RuntimeError('task %s cannot spawn onto node %s; send it a message' % (running.name, rt.name))
        task = Task(self, rt.name, name, coro)
        if running is not None and running.node == rt.name:
            task.context = list(running.context)
        if not rt.alive:
            coro.close()
            self._finish(task, _CANCELLED, exc=Cancelled(task.name + ' (node is down)'))
            return task
        self._seq += 1
        task.owner, task.tid = rt, self._seq
        rt._tasks[task.tid] = task
        self._schedule(0.0, lambda: self._step(task))
        return task

    @staticmethod
    def _current(task: Task, token: int) -> Callable[[], bool]:
        return lambda: not task.done() and token == task.token

    def _wake(self, task: Task, token: int, value: Any = None, exc: BaseException | None = None) -> None:
        if task.done() or token != task.token:
            return
        self._step(task, value, exc)

    def trace_hash(self) -> str:
        return self.recorder.digest(self.errors, self._now, self._events)

    def _new_id(self) -> str:
        self._ids += 1
        return '%016x' % self._ids

    def _open_span(self, node: str, name: str, kind: str, parent: tuple[str, str] | None, attrs: dict) -> dict:
        return {'trace': parent[0] if parent else self._new_id(), 'span': self._new_id(),
                'parent': parent[1] if parent else None, 'node': node, 'name': name, 'kind': kind,
                'start': self._wall(node), 'end': None, 'attrs': dict(attrs)}

    def _close_span(self, span: dict) -> None:
        if span['end'] is None:
            span['end'] = self._wall(span['node'])
            if self.recorder.detail:
                self.recorder.spans.append(span)

    def _step(self, task: Task, value: Any = None, exc: BaseException | None = None) -> None:
        if task.done():
            return
        task.abandon = None
        if task.owner is not None:
            resume = task.owner._paused_until(self._now)
            if resume is not None:  # the process is stopped: the step waits for it
                token = task.token
                self._schedule(resume - self._now, lambda: self._step(task, value, exc),
                               lambda: not task.done() and task.token == token)
                return
        task.started = True
        task.token += 1
        self._running = task
        try:
            yielded = task.coro.throw(exc) if exc is not None else task.coro.send(value)
        except StopIteration as stop:
            self._running = None
            self._finish(task, _DONE, value=stop.value)
            return
        except Cancelled as c:
            self._running = None
            self._finish(task, _CANCELLED, exc=c)
            return
        except BaseException as e:  # noqa: BLE001 - a component's failure is data, not a crash of the world
            self._running = None
            self._finish(task, _FAILED, exc=e)
            return
        self._running = None
        token = task.token
        if not isinstance(yielded, _Suspend):
            # thrown back in at the await, so the coroutine unwinds now and not at garbage collection
            exc = TypeError('task %s awaited a foreign awaitable of type %s' % (task.name, type(yielded).__name__))
            self._schedule(0.0, lambda: self._wake(task, token, exc=exc))
            return
        try:
            yielded.arm(task, token)
        except BaseException as e:  # noqa: BLE001 - e.g. a failing latency function: the caller's failure
            self._schedule(0.0, lambda err=e: self._wake(task, token, exc=err))

    def _finish(self, task: Task, state: str, value: Any = None, exc: BaseException | None = None) -> None:
        task.state, task.value, task.exc = state, value, exc
        if task.owner is not None:
            task.owner._tasks.pop(task.tid, None)
        # an awaiter resumes in Task.__await__ and calls result(), which marks the outcome retrieved;
        # a wake dropped because the awaiter was cancelled or crashed leaves it unretrieved
        for waiter, token in task.awaiters:
            self._schedule(0.0, lambda w=waiter, t=token: self._wake(w, t), self._current(waiter, token))
        task.awaiters = []
        if state == _FAILED:
            self._finished.append(task)


class _SpanScope:
    """`with rt.span(name, **attrs) as span:` inside a task; nests under the task's current span."""

    def __init__(self, world: World, node: str, name: str, attrs: dict):
        self._world, self._node, self._name, self._attrs = world, node, name, attrs
        self._span: dict | None = None
        self._task: Task | None = None

    def __enter__(self) -> dict:
        task = self._world._running
        if task is None:
            raise RuntimeError('span %s opened outside a task' % self._name)
        self._task = task
        parent = task.context[-1] if task.context else None
        self._span = self._world._open_span(self._node, self._name, 'internal', parent, self._attrs)
        task.context.append((self._span['trace'], self._span['span']))
        return self._span

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None and not issubclass(exc_type, Cancelled):
            self._span['attrs']['error'] = exc_type.__name__
        self._task.context.pop()
        self._world._close_span(self._span)
        return False


class _HttpPool:
    """One client's HTTP/1.1 connections to the hosts behind one name (Go's http.Transport).

    Each connection carries one request at a time, alone (no head-of-line blocking across requests). A call
    takes the most recently used idle connection (Transport's idle list is LIFO) or dials `pick()`, the
    dial counted inside the call's deadline. A reply, error status included, returns the connection to
    the idle list; a timeout, a reset or a cancellation closes it (persistConn.cancelRequest). An idle
    connection closes after `idle_timeout`, and when its peer's process exits on a live host whose path
    back is open (its FIN arrives; checked when the connection is next taken). A peer whose host is lost
    or cut off leaves the connection looking alive, and the call on it times out."""

    def __init__(self, rt: 'SimRuntime', idle_timeout: float):
        self.rt, self.idle_timeout = rt, idle_timeout
        self.idle: list[tuple[str, int, float]] = []  # (target, its incarnation, idle since), oldest first
        self.stats = {'dials': 0, 'reuses': 0}

    def _take(self) -> str | None:
        world, now = self.rt._world, self.rt._world.now()
        while self.idle:
            target, inc, since = self.idle.pop()
            if now - since >= self.idle_timeout:
                self.idle.clear()  # the newest has expired, so every older one has too
                return None
            peer = world.nodes.get(target)
            reachable = target not in world._hosts_down and world.net.connected(target, self.rt.name)
            if reachable and (peer is None or peer.incarnation != inc or not peer.alive):
                continue  # the peer's kernel closed it
            return target
        return None

    async def rpc(self, pick: Callable[[], str], method: str, payload: Any, timeout: float) -> Any:
        """Send one request through the pool: on a kept-alive connection when an idle one is still open, otherwise on a
        new one to the target `pick()` returns. The connection is kept for reuse after a reply or an error reply,
        and dropped on a timeout or an unreachable peer."""
        target = self._take()
        kept = target is not None
        if kept:
            self.stats['reuses'] += 1
        else:
            target = pick()
            self.stats['dials'] += 1
        try:
            out = await self.rt.rpc(target, method, payload, timeout, connect_timeout=timeout, _open=kept)
        except RpcError:
            self._keep(target)
            raise
        self._keep(target)
        return out

    def _keep(self, target: str) -> None:
        world = self.rt._world
        peer = world.nodes.get(target)
        if peer is not None:
            self.idle.append((target, peer.incarnation, world.now()))


class SimRuntime:
    """The runtime one simulated node sees."""

    def __init__(self, world: World, name: str, zone: str, incarnation: int):
        self._world, self.name, self.zone, self.incarnation = world, name, zone, incarnation
        self.alive = True
        self._tasks: dict[int, Task] = {}
        self.disk = _DiskView(world, self, world.disks[name])
        self._rngs: dict[str, random.Random] = {}
        self._handlers: dict[str, Callable[[str, Any], Coroutine]] = {}
        self._dgram_handlers: dict[str, Callable[[str, Any], Coroutine]] = {}
        self._born = world.now()
        config = world._memory.get(name)
        self._heap = _Heap(world, self, config) if config is not None else None
        self._pause: list | None = None  # [rng, rate, mean, start, end] of the next or current host stall
        self._pause_log: list[tuple[float, float]] = []

    def monotonic(self) -> float:
        """This host's monotonic clock: for durations, timeouts and rates. Never stepped."""
        return self._world._monotonic(self.name)

    def wall(self) -> float:
        """This host's wall clock: for timestamps other processes read. Disciplined, and may step."""
        return self._world._wall(self.name)

    def _paused_until(self, t: float) -> float | None:
        """End of the pause covering true time t, or None. Pauses are drawn lazily, in order, so they
        add no events and a run still goes quiet."""
        if self._pause is None:
            params = self._world.drivers.params('host.stall')
            if params is None:
                return None
            rng = self._world.drivers.rng('host.stall', self.name, self.incarnation)
            start = self._born + rng.expovariate(params['rate'])
            self._pause = [rng, params['rate'], params['mean'], start, start + rng.expovariate(1 / params['mean'])]
            self._pause_log.append((start, self._pause[4]))
        rng, rate, mean, start, end = self._pause
        while end <= t:
            start = end + rng.expovariate(rate)
            end = start + rng.expovariate(1 / mean)
            self._pause_log.append((start, end))
        self._pause[3:] = [start, end]
        return end if start <= t else None

    def _stalls(self) -> list[tuple[float, float]]:
        """The host stalls that have begun, in true time (ground truth: read through World.stalls)."""
        now = self._world.now()
        return [(s, e) for s, e in self._pause_log if s <= now]

    def sleep(self, delay: float) -> _Suspend:
        if delay < 0:
            raise ValueError('negative sleep %r' % delay)
        world = self._world

        def arm(task: Task, token: int) -> None:
            world._schedule(world._true_delay(self.name, float(delay)), lambda: world._wake(task, token),
                            world._current(task, token))
        return _Suspend(arm)

    def spawn(self, coro: Coroutine, name: str) -> Task:
        return self._world._spawn(self, coro, name)

    def event(self) -> _Event:
        """A flag this process's tasks can wait on, with asyncio.Event's semantics."""
        return _Event(self._world, self.name)

    def compute(self, cpu_seconds: float, alloc: float = 0.0) -> _Suspend:
        """Use `cpu_seconds` of processor time on this host's CPU, sharing it with every other job,
        allocating `alloc` bytes of short-lived memory as it starts."""
        if cpu_seconds < 0 or alloc < 0:
            raise ValueError('negative work %r or allocation %r' % (cpu_seconds, alloc))
        if alloc and self._heap is not None:
            self._heap.allocate(alloc, retain=False)
        world, cpu = self._world, self._world._cpus.get(self.name)

        def arm(task: Task, token: int) -> None:
            if cpu is None or cpu_seconds == 0:
                world._schedule(0.0, lambda: world._wake(task, token), world._current(task, token))
                return
            jid = cpu.add(task, token, cpu_seconds)
            task.abandon = lambda: cpu.remove(jid)
        return _Suspend(arm)

    def retain(self, n: float) -> None:
        """Allocate `n` bytes that stay live (series in memory, caches, buffers)."""
        if n < 0:
            raise ValueError('negative size %r' % n)
        if self._heap is not None:
            self._heap.allocate(n, retain=True)

    def release(self, n: float) -> None:
        """Let `n` live bytes become garbage; the next collection reclaims them."""
        if n < 0:
            raise ValueError('negative size %r' % n)
        if self._heap is not None:
            self._heap.release(n)

    def serve(self, method: str, handler: Callable[[str, Any], Coroutine]) -> None:
        """Register `handler(caller, payload)` for `method`; its return value is the reply."""
        self._handlers[method] = handler

    def handler(self, method: str) -> Callable[[str, Any], Coroutine]:
        """The handler served for `method`, so that a scenario can wrap it with `serve` to observe the calls."""
        return self._handlers[method]

    def rpc(self, target: str, method: str, payload: Any, timeout: float,
            connect_timeout: float | None = None, _open: bool = False) -> _Suspend:
        """Call `method` on `target` over the stream transport. The payload and the reply both pass
        through JSON, as on a wire. The call opens a client span under the caller's current span; the
        trace context travels in the message envelope, never in the payload. The call ends with the
        reply, RpcError, RpcTimeout at the deadline, or RpcUnavailable when the connection is reset.

        Without `connect_timeout` the call rides the long-lived connection between the two processes
        (as gRPC does). With it, the call dials a connection of its own first, failing with RpcTimeout
        if the handshake takes longer (a lost SYN waits for the 1 s SYN timer) and with RpcUnavailable
        if refused; the request and the reply then travel on that connection, behind nothing else, and
        once the caller has given up they are retransmitted only as an orphaned socket's are. Nothing
        is sent before the connection opens, so a call into a partition leaves nothing to arrive later."""
        body, size = Network.encode(payload)  # TypeError here, in the caller, for a non-JSON payload
        world, src = self._world, self.name

        def arm(task: Task, token: int) -> None:
            world.recorder.calls.append((world.now(), src, target, method))
            world.recorder.note_key(world.now(), src, target, method, body)
            parent = task.context[-1] if task.context else None
            span = world._open_span(src, method, 'client', parent, {'peer': target, 'method': method})
            live = world._current(task, token)
            world._seq += 1
            cid = world._seq
            ended = [False]

            def finish(value: Any, exc: BaseException | None) -> None:
                if ended[0]:
                    return
                ended[0] = True
                world._calls.pop(cid, None)
                if isinstance(exc, RpcTimeout):
                    world._caller_left(cid)  # the caller's deadline resets its stream
                if exc is not None:
                    span['attrs']['error'] = type(exc).__name__
                world._close_span(span)
                world._wake(task, token, value, exc)

            def reset() -> None:
                if live():
                    finish(None, RpcUnavailable('%s %s.%s: connection reset' % (src, target, method)))

            def reply(ok: bool, value: Any, size: int | None = None) -> None:
                out = (value, None) if ok else (None, RpcError(value))
                world._stream(target, src, Network.wire_size(value) if size is None else size,
                              lambda: finish(*out), live)

            def deliver() -> None:
                world.nodes[target]._handle(src, method, body, reply, (span['trace'], span['span']), cid)
            callee = world.nodes.get(target)
            if callee is not None:
                world._calls[cid] = (src, target, callee.incarnation, reset)
                def abandon() -> None:  # cancelled or killed: forget the call, and reset its stream
                    world._calls.pop(cid, None)
                    world._caller_left(cid)
                task.abandon = abandon
            if connect_timeout is None and not _open:
                world._stream(src, target, size, deliver, reset=reset)  # once sent, a request outlives its caller
            else:
                own = {'retries': world.net.ORPHAN_RETRIES, 'ordered': False}
                dialing = [True]

                def reply_own(ok: bool, value: Any, size: int | None = None) -> None:
                    out = (value, None) if ok else (None, RpcError(value))
                    world._stream(target, src, Network.wire_size(value) if size is None else size,
                                  lambda: finish(*out), live, **own)

                def deliver_own() -> None:
                    world.nodes[target]._handle(src, method, body, reply_own, (span['trace'], span['span']), cid)

                def opened() -> None:
                    dialing[0] = False
                    world._stream(src, target, size, deliver_own, reset=reset, **own)

                def refused() -> None:
                    if live():
                        finish(None, RpcUnavailable('%s %s.%s: connection refused' % (src, target, method)))
                if _open:  # a kept HTTP/1.1 connection: no handshake
                    opened()
                else:
                    world._dial(src, target, lambda: ended[0] or not live(), opened, refused)
                    world._schedule(world._true_delay(src, float(connect_timeout)),
                                    lambda: dialing[0] and finish(None, RpcTimeout('%s dial %s timed out after %ss'
                                                                                    % (src, target, connect_timeout))), live)
            world._schedule(world._true_delay(src, float(timeout)),
                            lambda: finish(None, RpcTimeout('%s %s.%s after %ss' % (src, target, method, timeout))), live)
        return _Suspend(arm)

    def http_pool(self, idle_timeout: float) -> '_HttpPool':
        """HTTP/1.1 connections to the hosts behind one name, kept as Go's Transport keeps them."""
        return _HttpPool(self, idle_timeout)

    def push(self, target: str, method: str, payload: Any, connect_timeout: float) -> _Suspend:
        """Send `method` to `target` one way, on a new stream connection, as memberlist's TCP transport
        sends each packet. The call returns once the connection is open and the message written:
        RpcTimeout if the handshake does not finish within `connect_timeout` (a lost SYN or SYN-ACK
        waits for the 1 s SYN timer), RpcUnavailable if the target process refuses it. The message then
        travels on its own connection, retransmitted as any stream data, behind nothing else; the
        handler's return value is discarded."""
        body, size = Network.encode(payload)
        world, src = self._world, self.name
        net = world.net

        def arm(task: Task, token: int) -> None:
            world.recorder.calls.append((world.now(), src, target, method))
            world.recorder.note_key(world.now(), src, target, method, body)
            parent = task.context[-1] if task.context else None
            span = world._open_span(src, method, 'client', parent, {'peer': target, 'method': method,
                                                                    'oneway': True})
            live = world._current(task, token)
            ended = [False]

            def finish(exc: BaseException | None) -> None:
                if ended[0]:
                    return
                ended[0] = True
                if exc is not None:
                    span['attrs']['error'] = type(exc).__name__
                world._close_span(span)
                world._wake(task, token, None, exc)

            def given_up() -> bool:
                return ended[0] or not live()

            def deliver() -> None:
                world.nodes[target]._handle(src, method, body, lambda ok, value, size=None: None,
                                            (span['trace'], span['span']))

            def opened() -> None:
                finish(None)
                world._stream(src, target, size, deliver, retries=net.ORPHAN_RETRIES, ordered=False)

            def refused() -> None:
                if live():
                    finish(RpcUnavailable('%s %s.%s: connection refused' % (src, target, method)))
            world._dial(src, target, given_up, opened, refused)
            world._schedule(world._true_delay(src, float(connect_timeout)),
                            lambda: finish(RpcTimeout('%s dial %s timed out after %ss'
                                                      % (src, target, connect_timeout))), live)
        return _Suspend(arm)

    def on(self, method: str, handler: Callable[[str, Any], Coroutine]) -> None:
        """Register `handler(caller, payload)` for datagrams of `method`. Its return value is ignored."""
        self._dgram_handlers[method] = handler

    def send(self, target: str, method: str, payload: Any) -> None:
        """Send one datagram to `target`, fire and forget. ValueError at the sender if it is larger than
        a UDP datagram can be."""
        body, size = Network.encode(payload)
        if size > Network.DATAGRAM_MAX:
            raise ValueError('datagram of %d bytes exceeds %d' % (size, Network.DATAGRAM_MAX))
        world, src = self._world, self.name

        def deliver() -> None:
            rt = world.nodes[target]
            handler = rt._dgram_handlers.get(method)
            if handler is not None:
                rt.spawn(handler(src, body), 'dgram:' + method)
        world._datagram(src, target, size, deliver)

    def _handle(self, caller: str, method: str, body: Any, reply: Callable[[bool, Any], None],
                parent: tuple[str, str], cid: int | None = None) -> None:
        handler = self._handlers.get(method)
        if handler is None:
            reply(False, 'unknown method %s on %s' % (method, self.name))
            return
        world = self._world
        gone = self.event() if cid is not None else None
        if gone is not None:
            if world.nodes[caller].alive:
                world._served[cid] = (caller, self.name, gone)
            else:  # the caller died while its request travelled: the connection is already reset
                gone.set()

        async def serve_one() -> None:
            world._running.caller_gone = gone
            span = world._open_span(self.name, method, 'server', parent, {'peer': caller, 'method': method})
            world._running.context.append((span['trace'], span['span']))
            try:
                result = await handler(caller, body)
                out, out_size = Network.encode(result)
            except CloseConnection:  # no reply: the close reaches the caller one latency later
                span['attrs']['error'] = 'CloseConnection'
                world._close_span(span)
                world._served.pop(cid, None)
                call = world._calls.get(cid)
                if call is not None and world.net.connected(self.name, caller):
                    world._schedule(world.net.one_way(self.rng('net.close'), self.name, caller), call[3])
                return
            except Exception as e:  # noqa: BLE001 - becomes the caller's RpcError, as on a wire
                span['attrs']['error'] = type(e).__name__
                world._close_span(span)
                world._served.pop(cid, None)
                reply(False, '%s: %s' % (type(e).__name__, e))
                return
            world._close_span(span)
            world._served.pop(cid, None)
            reply(True, out, out_size)
        self.spawn(serve_one(), 'rpc:' + method)

    def caller_gone(self) -> Any:
        """Inside an RPC handler: an event set when the caller's side of the connection is reset, one
        latency after the caller's process dies on a live host (its kernel closes the connection). A caller
        whose host is lost sends nothing: the event stays clear, and only a keepalive the component runs
        itself can tell. Not available to one-way pushes, whose sender has already closed its side."""
        gone = getattr(self._world._running, 'caller_gone', None)
        if gone is None:
            raise RuntimeError('caller_gone is only available inside an RPC handler')
        return gone

    def span(self, name: str, **attrs: Any) -> _SpanScope:
        return _SpanScope(self._world, self.name, name, attrs)

    def touch(self, medium: str, role: str) -> None:
        """The ground-truth tap (Recorder.touches): this process touched `medium` as `role`."""
        self._world.recorder.touch(self.name, medium, role)

    def metric(self, name: str, value: float, **labels: Any) -> None:
        if self._world.recorder.detail:
            self._world.recorder.metrics.append((self.wall(), self.name, name, dict(sorted(labels.items())), value))

    def rng(self, name: str) -> random.Random:
        if name not in self._rngs:
            who = self.name if self.incarnation == 0 else '%s#%d' % (self.name, self.incarnation)
            digest = hashlib.sha256(('%d/%s/%s' % (self._world.seed, who, name)).encode('utf-8')).digest()
            self._rngs[name] = random.Random(int.from_bytes(digest[:8], 'big'))
        return self._rngs[name]
