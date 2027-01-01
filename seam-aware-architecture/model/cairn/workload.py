"""The tenants and their writers.

Tenant sizes are heavy-tailed: Pareto draws scaled to the total (an Estimate, since no public tenant-size
distribution exists for this family).

A `Writer` is one target scraped by Prometheus and one remote-write shard, as the Prometheus that Mimir
3.2.7 vendors configures them (`config.DefaultQueueConfig`, `storage/remote/queue_manager.go`,
`scrape/target.go`):
- the target is scraped every interval at a fixed offset inside it (Prometheus hashes the target);
- samples join the shard's batch; a batch of `max_samples_per_send` (2,000) is sent at once, and a
  partial one when the `batch_send_deadline` timer (5 s, reset after every send and every firing)
  fires;
- one request at a time per shard, so a batch being retried holds later samples back, in order;
- a 5xx or a network error is retried forever, sleeping 30 ms first, then twice the last sleep, capped at
  5 s, with no jitter; any other status (429 included, `retry_on_http_429` being false by default) drops
  the batch;
- `remote_timeout` 30 s; requests ride HTTP/1.1 connections kept by Go's Transport (keep-alive on,
  `DefaultRemoteWriteHTTPClientConfig` without HTTP/2). A connection is dialed inside the request's
  deadline (conntrack's dialer has no timeout of its own) to the distributors' Service name, which picks a
  distributor per connection (`round_robin_dns` off); later requests reuse it. A timeout or reset closes
  it, so the retry dials afresh. The distributor's server closes a connection idle for 120 s
  (`-server.http-idle-timeout`).

Simplifications, stated: one shard (Prometheus reshards between 1 and 50; more writers per tenant stand
in for more shards); samples reach the shard the moment they are scraped (Prometheus reads them back
from its WAL); one sample per series per scrape.

Series churn is the exogenous driver the GitLab incidents name (pods rotating): each stripe is replaced
as a Poisson process at `churn_per_h` per hour, and `rollout(fraction)` replaces a fraction at once.
A replaced stripe gets a new `pod` label, so its series are new series to the ingesters.

Labels follow a scrape target's: `{__name__, instance, pod}`, sorted by name. A stripe differs from its
neighbours in `instance`, in the middle, and pods are named `tally-` followed by five random characters
from Kubernetes's alphabet (matching `_pod_name`). This matters because the token is FNV-1, which xors the last byte in
last: label sets that differ only in their final characters land side by side on the ring, so a varying
label at the end would pile a tenant onto a few replica sets, which real targets do not.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Callable

from .media.sync import Signal
from .rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable
from .series import http_status


@dataclass(frozen=True)
class Tenant:
    name: str
    active_series: int
    churn_per_h: float = 0.0


def pareto(rng: Any, alpha: float) -> float:
    """One Pareto draw from `rng` with minimum 1 and tail index `alpha`: the single heavy-tail transform every caller
    uses."""
    return rng.paretovariate(alpha)


def tenants(rng: Any, n: int, total_series: int, alpha: float, churn_per_h: float = 0.0) -> list[Tenant]:
    """`n` tenants whose sizes are Pareto(`alpha`) draws from `rng` scaled to sum to `total_series`, each at least 1
    (largest-remainder rounding), each stripe replaced at `churn_per_h` per hour."""
    raw = [pareto(rng, alpha) for _ in range(n)]
    scale = (total_series - n) / math.fsum(raw)
    shares = [r * scale for r in raw]
    sizes = [1 + int(s) for s in shares]
    short = total_series - sum(sizes)  # integer sum
    order = sorted(range(n), key=lambda i: (-(shares[i] - int(shares[i])), i))
    for i in order[:short]:
        sizes[i] += 1
    return [Tenant('tenant-%04d' % i, sizes[i], churn_per_h) for i in range(n)]


def endpoints(targets: list[str] | Callable[[], list[str]]) -> list[str]:
    """The processes a new connection may go to, from `targets`: a fixed list, or a function that gives those behind a
    Kubernetes Service now. With none behind it, kube-proxy refuses the connection."""
    names = targets() if callable(targets) else targets
    if not names:
        raise RpcUnavailable('connection refused: the service has no endpoints')
    return names


class Writer:
    def __init__(self, rt: Any, distributors: list[str] | Callable[[], list[str]], tenant: Tenant, interval: float = 15.0,
                 stripes: int | None = None, max_samples_per_send: int = 2000, batch_send_deadline: float = 5.0,
                 min_backoff: float = 0.03, max_backoff: float = 5.0, remote_timeout: float = 30.0,
                 record_acks: bool = False, idle_timeout: float = 120.0):
        self.rt, self.distributors, self.tenant = rt, distributors, tenant
        self.interval, self.max_samples = interval, max_samples_per_send
        self.deadline, self.min_backoff, self.max_backoff = batch_send_deadline, min_backoff, max_backoff
        self.remote_timeout = remote_timeout
        k = stripes if stripes is not None else min(tenant.active_series, 100)
        base, extra = divmod(tenant.active_series, k)
        self.sizes = [base + (1 if i < extra else 0) for i in range(k)]
        self.rng_pods = rt.rng('writer.pods')
        self.pods = [self._pod_name() for _ in range(k)]
        self.pending: list[dict] = []
        self.pending_samples = 0
        self.arrived = Signal(rt)
        self.stats = {'retries': 0, 'dropped_samples': 0, 'sent_samples': 0, 'churned': 0}
        # what was acknowledged, per label set: [n, timestamps]; kept only when asked (scenarios compare it)
        self.acked: dict[str, list] | None = {} if record_acks else None
        self.rng_lb, self.rng_churn = rt.rng('writer.lb'), rt.rng('writer.churn')
        self.pool = rt.http_pool(idle_timeout)
        self.offset = rt.rng('writer.offset').random() * interval
        rt.spawn(self._scrape_loop(), 'writer.scrape')
        rt.spawn(self._shard(), 'writer.shard')
        if tenant.churn_per_h > 0:
            rt.spawn(self._churn_loop(), 'writer.churn')

    def _pod_name(self) -> str:
        # k8s.io/apimachinery/pkg/util/rand's alphabet, which names a Deployment's pods. The pod prefix, the
        # metric name below and the rule groups of the v4 to v6 configurations keep the specimen's working name,
        # tally: label values enter the series token (series.series_token) and a group's namespace and name enter
        # its ruler token (components.ruler.token_for_group), so renaming them would move every frozen result.
        return 'tally-' + ''.join(self.rng_pods.choice('bcdfghjklmnpqrstvwxz2456789') for _ in range(5))

    def labels(self, i: int) -> list[list[str]]:
        return [['__name__', 'tally_series'], ['instance', 'i%d' % i], ['pod', self.pods[i]]]

    def _replace(self, i: int) -> None:
        self.pods[i] = self._pod_name()
        self.stats['churned'] += 1

    def rollout(self, fraction: float) -> None:
        k = round(fraction * len(self.sizes))
        for i in sorted(self.rng_churn.sample(range(len(self.sizes)), k)):
            self._replace(i)

    async def _churn_loop(self) -> None:
        rate = self.tenant.churn_per_h * len(self.sizes) / 3600.0
        while True:
            await self.rt.sleep(self.rng_churn.expovariate(rate))
            self._replace(self.rng_churn.randrange(len(self.sizes)))

    async def _scrape_loop(self) -> None:
        start = self.rt.monotonic() + self.offset
        k = 0
        while True:
            await self.rt.sleep(max(0.0, start + k * self.interval - self.rt.monotonic()))
            t = int(self.rt.wall() * 1000)
            for i, n in enumerate(self.sizes):
                self.pending.append({'labels': self.labels(i), 'n': n, 't': t})
                self.pending_samples += n
            self.arrived.notify()
            k += 1

    def _take(self) -> list[dict]:
        batch, total = [], 0
        while self.pending and (not batch or total + self.pending[0]['n'] <= self.max_samples):
            e = self.pending.pop(0)
            batch.append(e)
            total += e['n']
        self.pending_samples -= total
        return batch

    async def _shard(self) -> None:
        due = self.rt.monotonic() + self.deadline
        while True:
            if self.pending_samples >= self.max_samples:
                await self._send(self._take())
                due = self.rt.monotonic() + self.deadline
                continue
            if await self.arrived.wait(max(0.0, due - self.rt.monotonic())):
                continue
            if self.pending:
                await self._send(self._take())
            due = self.rt.monotonic() + self.deadline

    def _pick(self) -> str:
        names = endpoints(self.distributors)
        return names[self.rng_lb.randrange(len(names))]

    async def _send(self, batch: list[dict]) -> None:
        req = {'tenant': self.tenant.name, 'series': batch}
        samples = sum(e['n'] for e in batch)  # integer sum
        backoff = self.min_backoff
        while True:
            try:
                await self.pool.rpc(self._pick, 'push', req, self.remote_timeout)
                self.stats['sent_samples'] += samples
                if self.acked is not None:
                    for e in batch:
                        self.acked.setdefault(json.dumps(e['labels'], separators=(',', ':')), [e['n'], []])[1].append(e['t'])
                return
            except Cancelled:
                raise
            except (RpcTimeout, RpcUnavailable):
                pass
            except RpcError as e:
                status = http_status(e)
                if status is not None and status // 100 != 5:
                    self.stats['dropped_samples'] += samples
                    return
            self.stats['retries'] += 1
            sleep = backoff
            await self.rt.sleep(sleep)
            backoff = min(sleep * 2, self.max_backoff)
