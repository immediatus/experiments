"""The simulated network's conditions: propagation, packet loss, reachability, interface bandwidth, the transports'
constants, and the JSON encoding every message crosses. World carries the messages (World._stream, World._datagram).
"""
from __future__ import annotations

import json
import random
from typing import Any, Callable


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
