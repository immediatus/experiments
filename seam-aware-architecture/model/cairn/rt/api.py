"""The interface every Cairn component is written against, shared by both runtimes.

A component touches the world only through a per-node runtime object (`rt`): time, tasks, seeded
randomness, RPC, local disk, spans and metrics. Media such as the log, the bucket, the cache and gossip
are components themselves, written over this interface, so they run unchanged in simulation and in real
mode. The runtime never exposes the ground-truth recorder: instruments must find the media from
configuration, traces and history, the way an engineer would.
"""
from __future__ import annotations

__all__ = ['Cancelled', 'CloseConnection', 'RpcError', 'RpcTimeout', 'RpcUnavailable', 'DiskError']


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
