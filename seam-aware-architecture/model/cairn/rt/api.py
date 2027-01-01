"""The interface every Cairn component is written against, shared by both runtimes.

A component touches the world only through a per-node runtime object (`rt`): time, tasks, seeded
randomness, RPC, local disk, spans and metrics. Media such as the log, the bucket, the cache and gossip
are components themselves, written over this interface, so they run unchanged in simulation and in real
mode. The runtime never exposes the ground-truth recorder: instruments must find the media from
configuration, traces and history, the way an engineer would.
"""
from __future__ import annotations

import random
from typing import Any, Awaitable, Callable, Coroutine, Protocol

__all__ = ['Cancelled', 'CloseConnection', 'RpcError', 'RpcTimeout', 'RpcUnavailable', 'DiskError', 'Runtime']


from asyncio import CancelledError as Cancelled  # noqa: E402 - one cancellation type for both runtimes

# Cancelled is asyncio's own CancelledError, a BaseException, so a component's `except Exception` does not
# swallow its own cancellation, and `except Cancelled` means the same thing in simulation and in real mode.


class RpcError(Exception):
    """The remote handler failed, or the method is unknown; the message names the remote exception."""


class RpcTimeout(Exception):
    """No reply arrived within the caller's timeout: lost, partitioned, slow, or a host that went
    silent are indistinguishable to the caller, as in production."""


class RpcUnavailable(Exception):
    """The connection was refused or reset: the target process is down on a live host, it crashed or
    restarted during the call, or retransmission gave up. The request may or may not have been applied."""


class CloseConnection(Exception):
    """Raised by an RPC handler: the server closes the connection without a reply, as an HTTP/1.1
    server does when it cannot write the response. The caller's call ends with RpcUnavailable."""


class DiskError(Exception):
    """A disk operation failed: a missing file, or an injected fault."""


Handler = Callable[[str, Any], Coroutine]


class Runtime(Protocol):
    """The per-node runtime a component receives as `rt`: what SimRuntime (rt/sim.py) and RealRuntime (rt/real.py)
    both offer, with the same parameters, which tests/test_discipline.py checks. Each runtime documents how it
    keeps these semantics in its own mode."""

    name: str          # the node's name, the address other nodes call it by
    zone: str          # its failure zone
    incarnation: int   # 0 for the first process on the node, one more for each restart
    alive: bool        # False once the process has stopped

    def spawn(self, coro: Coroutine, name: str) -> Any:
        """Run `coro` as a task of this process, named `name` in errors and traces."""

    def sleep(self, delay: float) -> Awaitable[None]:
        """Wait `delay` seconds of this host's time."""

    def monotonic(self) -> float:
        """This host's monotonic clock: for durations, timeouts and rates. Never stepped."""

    def wall(self) -> float:
        """This host's wall clock: for timestamps other processes read. Disciplined, and may step."""

    def event(self) -> Any:
        """A flag this process's tasks can wait on, with asyncio.Event's semantics."""

    def rng(self, name: str) -> random.Random:
        """The seeded generator `name` of this process incarnation: the same draws on every run of a seed."""

    def compute(self, cpu_seconds: float, alloc: float = 0.0) -> Awaitable[None]:
        """Use `cpu_seconds` of processor time on this host's CPU, allocating `alloc` bytes of garbage."""

    def retain(self, n: float) -> None:
        """Allocate `n` bytes that stay live (series in memory, caches, buffers)."""

    def release(self, n: float) -> None:
        """Let `n` live bytes become garbage; the next collection reclaims them."""

    def serve(self, method: str, handler: Handler) -> None:
        """Register `handler(caller, payload)` for `method`; its return value is the reply."""

    def handler(self, method: str) -> Handler:
        """The handler served for `method`, so that a scenario can wrap it with `serve` to observe the calls."""

    def caller_gone(self) -> Any:
        """Inside an RPC handler: an event set when the caller's side of the connection is reset."""

    def rpc(self, target: str, method: str, payload: Any, timeout: float,
            connect_timeout: float | None = None) -> Awaitable[Any]:
        """Call `method` on `target` and return its reply, or raise RpcError, RpcTimeout or RpcUnavailable. With
        `connect_timeout` the call dials a connection of its own first."""

    def http_pool(self, idle_timeout: float) -> Any:
        """HTTP/1.1 connections to the hosts behind one name, kept open for `idle_timeout` seconds."""

    def push(self, target: str, method: str, payload: Any, connect_timeout: float) -> Awaitable[None]:
        """Send `method` to `target` one way on a new stream connection; return once it is written."""

    def send(self, target: str, method: str, payload: Any) -> None:
        """Send one datagram to `target`, fire and forget."""

    def on(self, method: str, handler: Handler) -> None:
        """Register `handler(caller, payload)` for datagrams of `method`; its return value is ignored."""

    def span(self, name: str, **attrs: Any) -> Any:
        """A context manager that records a span `name` with `attrs` under the current one."""

    def metric(self, name: str, value: float, **labels: Any) -> None:
        """Record the metric `name` at `value` with `labels`, stamped with this host's wall clock."""

    def touch(self, medium: str, role: str) -> None:
        """The ground-truth tap: this process touched `medium` as `role` ('read' or 'write')."""
