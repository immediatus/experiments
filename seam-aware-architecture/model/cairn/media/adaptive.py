"""Envoy's adaptive concurrency limit (the gradient controller), as a client-side limit on one copy's requests.

Read from Envoy's source (`source/extensions/filters/http/adaptive_concurrency/controller/gradient_controller.cc`
at commit b12dbfaae98b, the main branch's file when read on 2026-12-25) and its filter documentation. With the
optional `min_concurrency_limit` unset, the floor and the limit held during a minRTT window are both
`min_concurrency`, which is the case modeled:
- **Admission.** A request is forwarded while the requests outstanding are fewer than the limit, and blocked
  otherwise; the filter answers a blocked request with a local 503.
- **Sample windows.** Each window (`concurrency_update_interval`) the latency samples are reduced to one quantile
  (`sample_aggregate_percentile`, default 50) and the limit is recomputed: the gradient
  `(minRTT + minRTT * buffer) / sampleRTT` clamped to [0.5, 2.0], then `limit * gradient`, plus the square root of
  that product as burst headroom, truncated to an integer and kept in [min_concurrency, max_concurrency_limit]
  (defaults 3 and 1000; buffer 25%). A window with no samples changes nothing.
- **minRTT.** At start and every `interval` plus up to `jitter` of it (default 15%), the limit is pinned to the
  floor until `request_count` samples (default 50) have completed; minRTT is their quantile, and the limit held
  before the window is restored. Opening the window clears the samples and sets an epoch: a request sent before
  the epoch is never a sample (`recordLatencySample` returns when `rq_send_time < min_rtt_epoch_`).

Envoy re-arms its window on a timer; here a window closes at the first look after its end, which is the same
for every window that holds a sample. A completed request is released with its send time, as Envoy records it;
a cancelled one is released with None and is no sample.

**Share (ruling M10-c of the M10 design note).** With `share` m above 1 the copy is one of m that pool one policy without a coordinator: it
runs the update on the pool's limit and admits the whole part of one m-th of it, so the pool probes with the headroom
of one controller and its copies together never admit more than its limit. A per-copy policy is share 1, where the
pool's limit is the copy's. The share is the configured number of copies.
"""
from __future__ import annotations

import math
from typing import Any

GRADIENT_MIN, GRADIENT_MAX = 0.5, 2.0


def quantile(values: list[float], q: float) -> float:
    """The `q` quantile of `values`, by linear interpolation between the closest ranks."""
    s = sorted(values)
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


class Gradient:
    def __init__(self, rt: Any, *, floor: int = 3, ceiling: int = 1000, buffer: float = 0.25, q: float = 0.5,
                 window: float = 0.1, min_rtt_interval: float = 60.0, min_rtt_requests: int = 50,
                 jitter: float = 0.15, share: int = 1):
        if share < 1:
            raise ValueError('a pool needs at least one copy, got share %r' % share)
        self.rt, self.floor, self.ceiling, self.buffer, self.q = rt, floor, ceiling, buffer, q
        self.window, self.interval, self.requests, self.jitter = window, min_rtt_interval, min_rtt_requests, jitter
        self.share = share
        self.rng = rt.rng('adaptive')
        self.pool = floor * share  # the pool's limit, an integer as Envoy keeps it
        self.outstanding = 0
        self.samples: list[float] = []
        self.min_rtt: float | None = None
        self.pinned = True
        self.restore = self.pool
        self.epoch = rt.monotonic()
        self.window_end = self.epoch + window
        self.next_min_rtt = math.inf

    def _jittered(self) -> float:
        return self.interval * (1.0 + self.jitter * self.rng.random())

    def _update(self, sample_rtt: float) -> None:
        # Envoy divides in doubles: an instant round trip gives an infinite gradient, which the clamp makes 2
        raw = self.min_rtt * (1.0 + self.buffer) / sample_rtt if sample_rtt > 0 else math.inf
        limit = self.pool * max(GRADIENT_MIN, min(GRADIENT_MAX, raw))
        self.pool = max(self.floor * self.share, min(self.ceiling * self.share, int(limit + math.sqrt(limit))))

    def _roll(self) -> None:
        now = self.rt.monotonic()
        if self.pinned:
            return
        if now >= self.window_end:
            if self.samples:
                self._update(quantile(self.samples, self.q))
                self.samples.clear()
            self.window_end = now + self.window
        if now >= self.next_min_rtt:
            self.pinned, self.restore = True, self.pool
            self.samples.clear()
            self.epoch = now

    def limit(self) -> int:
        """The requests this copy may have outstanding now: the floor while a minimum-RTT window is open, otherwise
        the whole part of its share of the pool's limit."""
        self._roll()
        return self.floor if self.pinned else self.pool // self.share

    def try_acquire(self) -> bool:
        if self.outstanding < self.limit():
            self.outstanding += 1
            return True
        return False

    def release(self, sent: float | None) -> None:
        """End one request sent at monotonic time `sent` (None for a request that never went out). Its round trip joins
        the samples unless it was sent before the current epoch. While the limit is pinned for a minimum-RTT
        measurement, the samples' quantile becomes the new minimum RTT once enough have arrived, and the limit
        returns to the value it had before the pin."""
        self.outstanding -= 1
        if sent is None:
            return
        self._roll()
        if sent < self.epoch:
            return
        self.samples.append(self.rt.monotonic() - sent)
        if self.pinned and len(self.samples) >= self.requests:
            self.min_rtt = quantile(self.samples, self.q)
            self.samples.clear()
            self.pinned, self.pool = False, self.restore
            now = self.rt.monotonic()
            self.window_end = now + self.window
            self.next_min_rtt = now + self._jittered()
