"""Drivers: the stochastic processes that move a medium's inside in production (modes design, Section 1).

A driver belongs to the simulation, never to a component: components cannot import this module, and
neither can instruments. Each driver has:
- the kinds of the medium equation's elements it moves (state, time-scale, signal, order, assumption);
- the medium it acts on;
- its own random stream, derived from the seed and the driver's name and keys, so it never shifts any
  other draw;
- four levels: 0 (off), 1 (low), 2 (production-typical), 3 (stressed). Level 0 draws nothing.

`source` says where each level's numbers come from. "estimate" marks figures chosen for this model and
not yet tied to evidence; they are Estimates until a cited figure replaces them.
"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from typing import Any, Callable

KINDS = ('state', 'time-scale', 'signal', 'order', 'assumption')


@dataclass(frozen=True)
class Driver:
    name: str
    kinds: tuple[str, ...]
    medium: str
    stream: str
    levels: dict[int, dict[str, float] | None] = field(compare=False)
    source: str
    doc: str


KERNEL = (
    Driver('clock', ('time-scale',), 'clock', 'driver/clock',
           {0: None,
            1: {'poll': 16.0, 'noise': 2e-5, 'freq': 1e-5, 'learned': 5e-8, 'wander': 5e-9, 'boot': 1e-3,
                'beta': 0.5, 'ratio': 3.0, 'maxslew': 5e-4},
            2: {'poll': 64.0, 'noise': 1e-4, 'freq': 2e-5, 'learned': 1e-7, 'wander': 1e-8, 'boot': 5e-3,
                'beta': 0.5, 'ratio': 3.0, 'maxslew': 5e-4},
            3: {'poll': 1024.0, 'noise': 5e-3, 'freq': 5e-5, 'learned': 1e-6, 'wander': 2e-8, 'boot': 0.1,
                'beta': 0.5, 'ratio': 3.0, 'maxslew': 5e-4}},
           'estimate',
           "Each host's oscillator and its time daemon (see clock.HostClock). poll: seconds between polls; "
           "noise: the offset measurement's standard deviation; freq: the oscillator's initial frequency "
           'error bound; learned: how far the daemon\'s learned frequency starts from it; wander: the '
           "frequency's random-walk step per poll; boot: the wall offset at boot; beta: the share of the "
           'frequency error learned per poll; ratio: polls over which an offset is slewed away; maxslew: '
           'the slew bound. Level 1 is a nearby cloud time service, 2 a typical datacentre source, 3 a '
           'distant public pool.'),
    Driver('ntp.loss', ('time-scale',), 'clock', 'driver/ntp.loss',
           {0: None,
            1: {'rate': 1 / 86400, 'mean': 600.0},
            2: {'rate': 1 / 21600, 'mean': 3600.0},
            3: {'rate': 1 / 86400, 'mean': 86400.0}},
           'estimate',
           "Outages of a host's time source: Poisson starts at `rate` per second, exponential durations of "
           'mean `mean` seconds. During an outage the daemon keeps its learned frequency and stops slewing.'),
    Driver('host.stall', ('state', 'time-scale'), 'host', 'driver/host.stall',
           {0: None,
            1: {'rate': 1 / (7 * 86400), 'mean': 0.1},
            2: {'rate': 1 / 86400, 'mean': 0.5},
            3: {'rate': 1 / 3600, 'mean': 2.0}},
           'estimate',
           'Freezes of a whole host (a hypervisor pause, a live-migration blackout): Poisson starts at '
           '`rate` per second, exponential durations of mean `mean` seconds. While stalled, none of the '
           "host's tasks or handlers run; its messages and timers wait. Garbage-collection pauses and CPU "
           'throttling are not drivers: they come from the memory and CPU models.'),
    Driver('cpu.steal', ('time-scale',), 'host', 'driver/cpu.steal',
           {0: None,
            1: {'rate': 1 / 3600, 'mean': 60.0, 'share': 0.1},
            2: {'rate': 1 / 600, 'mean': 120.0, 'share': 0.3},
            3: {'rate': 1 / 120, 'mean': 300.0, 'share': 0.5}},
           'estimate',
           "A noisy neighbour on the host's hypervisor: episodes start at `rate` per second (Poisson, after "
           'the previous one ends), last an exponential time of mean `mean` seconds, and take `share` of '
           "the host's cores while they last. Stolen time is neither the guest's usage nor throttling."),
    Driver('loss', ('time-scale',), 'network', 'loss',
           {0: None, 1: {'p': 0.001}, 2: {'p': 0.01}, 3: {'p': 0.05}},
           'estimate',
           'Packet loss with probability p, on every path and both transports. The stream transport turns '
           'it into time (retransmission timeouts, fast recovery, a throughput cap); the datagram transport '
           "into lost datagrams. Drawn from each sender's 'loss' stream, only while on."),
)


class Drivers:
    """The levels set for one world, and the random streams the drivers draw from."""

    def __init__(self, seed: int, on_change: Callable[[str], None]):
        self._seed = seed
        self._on_change = on_change
        self._catalog = {d.name: d for d in KERNEL}
        self._levels = {d.name: 0 for d in KERNEL}
        self._rngs: dict[str, random.Random] = {}
        self._used: list[str] = []

    def catalog(self) -> list[Driver]:
        return [self._catalog[name] for name in sorted(self._catalog)]

    def register(self, driver: Driver) -> None:
        """Add a medium's driver (later milestones)."""
        if driver.name in self._catalog:
            raise ValueError('driver %s exists' % driver.name)
        if not driver.kinds or not set(driver.kinds) <= set(KINDS) or sorted(driver.levels) != [0, 1, 2, 3]:
            raise ValueError('driver %s: kinds must be among %s and levels exactly 0 to 3' % (driver.name, KINDS))
        self._catalog[driver.name] = driver
        self._levels[driver.name] = 0

    def set(self, name: str, level: int) -> None:
        driver = self._catalog[name]
        if level not in driver.levels:
            raise ValueError('driver %s has no level %r' % (name, level))
        self._levels[name] = level
        self._on_change(name)

    def level(self, name: str) -> int:
        return self._levels[name]

    def catalog_entry(self, name: str) -> Driver:
        return self._catalog[name]

    def params(self, name: str) -> dict[str, float] | None:
        return self._catalog[name].levels[self._levels[name]]

    def rng(self, name: str, *key: Any) -> random.Random:
        """The stream of driver `name` for `key` (a node, an incarnation), created on first use."""
        ident = json.dumps([self._seed, 'driver', name, *key])
        if ident not in self._rngs:
            digest = hashlib.sha256(ident.encode('utf-8')).digest()
            self._rngs[ident] = random.Random(int.from_bytes(digest[:8], 'big'))
            if name not in self._used:
                self._used.append(name)
        return self._rngs[ident]

    def streams_used(self) -> list[str]:
        return sorted(self._used)
