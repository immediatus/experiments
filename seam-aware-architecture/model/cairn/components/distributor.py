"""Cairn's distributor: validate, rate limit, and replicate each series to its ring owners.

The structure is Cortex 1.0's (April 2020, `pkg/distributor/distributor.go` Push), which v1 is modelled on;
every default that still exists comes from Mimir 3.2.7's configuration descriptor.

**Push.** The request's samples cost CPU first (Mimir's capacity planning: 1 core per 25,000 samples/s).
Each series is then validated: one whose sample is more than the creation grace period ahead of this
distributor's clock is dropped, and its error kept. If no series is left, that error is the answer. The
tenant's valid samples are then taken from a token bucket local to this distributor (Cortex 1.0's default
`local` strategy, which Mimir has since dropped for `global`); past it the whole push is refused with 429.

**Replication.** Each valid series is sent to the owners of its token in the ingester ring (dskit's
DoBatch). The ring drops unhealthy owners and refuses the push when fewer than a quorum are left, before
anything is sent. One write per ingester carries that ingester's series; each has its own remote timeout
and runs to its end whatever the push answers. The push returns once every series has a quorum of
successes, or as soon as one series has more failures than its replication set allows, with that error.
A push whose writes succeed answers the kept validation error, if any (400).

**One limit, many distributors (v5).** With the `global` strategy, Mimir's only one, a tenant's rate is the whole
deployment's. Each distributor registers in the distributors' ring, counts the ACTIVE members it finds healthy at its
own heartbeat (15 s), and enforces the rate divided by that count, or the whole rate while the count is zero. The
distributors share nothing else, so the sum is the tenant's rate only while they agree on the count and the load is
spread evenly. Three more facts of the source:
- the burst is not divided, so the deployment's burst grows with its distributors;
- a tenant's bucket takes a new rate, burst or count only when a push finds its last reread 10 s old, so a change
  waits for the overrides' delivery, the reload and this reread in turn;
- a refusal names the tenant's whole rate, not the share that refused it.
A distributor inside a ruler joins no ring and limits nothing (`infinite`). Tokens idle for 24 h are not cleaned up.

**Shards (v5).** With a positive `ingestion_tenant_shard_size` a tenant's series go to the owners of their tokens
within its shuffle shard of the ingester ring, as this distributor sees the ring and the size.

**Partitions (v6).** With ingest storage the push goes to the log in place of the ingesters (Mimir's
`sendWriteRequestToPartitions`). The tenant's write shard of the partition ring, as this distributor's watcher sees
it, is drawn with the write shard size, clamped to the read shard size, or the read shard size when unset (both
from the overrides; 0 is every active partition). Each series goes to the next ACTIVE partition clockwise from
its token, one record per partition, and every record goes out in one synchronous produce (`MultiWriteSync`, franz-go's
ProduceSync): the linger is skipped, the push's remote timeout is each record's context, and the push waits for
every record's result. Any failure is the push's answer, a 500. Replication is the log's.

**Dual write (v6, the migration).** With `send_to_ingesters` the push goes to the ingesters as before and to the
partitions, in parallel, and waits for both. A partition error is the answer unless `ignore_ingest_errors`, else
the ingesters' answer, so a soft refusal from an ingester (a 4xx) is returned though the log kept the samples.
With `ingest_max_wait` above 0 the partition write gets that deadline in place of the remote timeout.

**Memory.** The decoded request is held until the last ingester write ends: its labels and samples, sized
from their content (16 bytes a sample, plus the label bytes, per series).
"""
from __future__ import annotations

from typing import Any

from ..media.kv import ConsensusClient
from ..media.log import ProduceFailed
from ..media.partition_ring import PartitionRing, effective_write_shard_size
from ..media.ring import ACTIVE, WRITE, BoundedCount, EmptyRing, Lifecycler, Ring, RingClient, TooFewReplicas
from ..rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable
from ..series import HttpError, http_status, series_token

DEFAULTS = {
    'ingestion_rate': 10_000,          # -distributor.ingestion-rate-limit
    'ingestion_burst_size': 200_000,   # -distributor.ingestion-burst-size
    'remote_timeout': 2.0,             # -distributor.remote-timeout
    'creation_grace_period': 600.0,    # -validation.create-grace-period
    'replication_factor': 3,           # -ingester.ring.replication-factor
    'heartbeat_timeout': 60.0,         # -ingester.ring.heartbeat-timeout
    'heartbeat_period': 15.0,          # -distributor.ring.heartbeat-period
    'ingestion_tenant_shard_size': 0,  # -distributor.ingestion-tenant-shard-size, 0 is the whole ring
    'ingestion_partitions_tenant_shard_size': 0,        # -ingest-storage.ingestion-partition-tenant-shard-size
    'ingestion_partitions_tenant_write_shard_size': 0,  # -ingest-storage.ingestion-partition-tenant-write-shard-size
    'cpu_per_sample': 1 / 25_000.0,    # Mimir capacity planning: 1 core per 25,000 samples/s
    # M10, v6-SA (not Mimir): the count a global limit is divided by
    'membership': 'seen',              # 'seen' (Mimir's) or 'bounded' (BoundedCount)
    'membership_replicas': 0,          # the configured distributors, for 'bounded'
    'membership_floor': 0.5,
    'membership_hold': 120.0,
}
MEMBERSHIP = ('seen', 'bounded')
RECHECK = 10.0  # Mimir gives dskit's RateLimiter 10 s
STRATEGIES = ('local', 'global', 'infinite')


class _Bucket:
    """golang.org/x/time/rate's Limiter as AllowN uses it: full at first, refilled at `rate`, never past
    `burst`; a request that does not fit takes nothing."""

    def __init__(self, rate: float, burst: int, now: float):
        self.rate, self.burst, self.tokens, self.last = rate, burst, float(burst), now
        self.recheck_at = now + RECHECK

    def _advance(self, now: float) -> None:
        self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
        self.last = now

    def set(self, now: float, rate: float, burst: int) -> None:
        """A new rate counts from now on; a new burst moves the ceiling and adds no token."""
        self._advance(now)
        self.rate, self.burst, self.recheck_at = rate, burst, now + RECHECK

    def allow(self, now: float, n: int) -> bool:
        self._advance(now)
        if n > self.burst or self.tokens < n:
            return False
        self.tokens -= n
        return True


class _Item:
    __slots__ = ('min_success', 'max_failures', 'succeeded', 'failed')

    def __init__(self, min_success: int, max_failures: int):
        self.min_success, self.max_failures, self.succeeded, self.failed = min_success, max_failures, 0, 0


def _request_bytes(series: list) -> int:
    return sum(e['n'] * (16 + sum(len(k) + len(v) for k, v in e['labels'])) for e in series)  # integer sum


class Distributor:
    def __init__(self, rt: Any, kv: Any, ring_key: str = 'collectors/ring', overrides: Any = None,
                 ingestion_rate_strategy: str = 'local', distributor_ring_key: str = 'distributor',
                 ingest: Any = None,                  # the log's Producer: -ingest-storage.enabled
                 partitions: Any = None,              # the partition ring's watcher
                 send_to_ingesters: bool = False,     # -ingest-storage.migration.distributor-send-to-ingesters-enabled
                 ignore_ingest_errors: bool = False,  # -ingest-storage.migration.ignore-ingest-storage-errors
                 ingest_max_wait: float = 0.0,        # -ingest-storage.migration.ingest-storage-max-wait-time
                 **params: Any):
        if ingest is not None and partitions is None:
            raise ValueError('ingest storage needs the partition ring')
        if ingestion_rate_strategy not in STRATEGIES:
            raise ValueError('unknown ingestion rate strategy %r' % ingestion_rate_strategy)
        unknown = set(params) - set(DEFAULTS)
        if unknown:
            raise TypeError('unknown distributor parameters: %s' % sorted(unknown))
        self.rt, self.overrides, self.strategy = rt, overrides, ingestion_rate_strategy
        self.ingest, self.partitions = ingest, partitions
        self.send_to_ingesters, self.ignore_ingest_errors = send_to_ingesters, ignore_ingest_errors
        self.ingest_max_wait = ingest_max_wait
        self.p = dict(DEFAULTS, **params)
        if self.p['membership'] not in MEMBERSHIP:
            raise ValueError('membership must be one of %r, got %r' % (MEMBERSHIP, self.p['membership']))
        client = ConsensusClient(rt, kv) if isinstance(kv, str) else kv(rt)
        self.ring = RingClient(rt, client, ring_key, self.p['heartbeat_timeout'],
                               replication_factor=self.p['replication_factor'])
        self.buckets: dict[str, _Bucket] = {}
        self._discarded: dict[str, dict[str, int]] = {}
        self.lifecycler: Lifecycler | None = None
        self.peers: RingClient | None = None
        if ingestion_rate_strategy == 'global':
            mine = ConsensusClient(rt, kv) if isinstance(kv, str) else kv(rt)
            self.lifecycler = Lifecycler(rt, mine, distributor_ring_key, rt.name, num_tokens=1,
                                         heartbeat_period=self.p['heartbeat_period'],
                                         heartbeat_timeout=self.p['heartbeat_timeout'])
            self.peers = RingClient(rt, mine, distributor_ring_key, self.p['heartbeat_timeout'], replication_factor=1)
        self.bounded: BoundedCount | None = None
        if self.p['membership'] == 'bounded':
            if self.lifecycler is None:
                raise ValueError('a bounded count needs the global strategy')
            self.bounded = BoundedCount(rt, self.lifecycler, replicas=self.p['membership_replicas'],
                                        floor=self.p['membership_floor'], hold=self.p['membership_hold'],
                                        timeout=self.p['heartbeat_timeout'])
        rt.serve('push', self.push)

    def running(self) -> bool:
        """Mimir's distributor starts once it sees itself ACTIVE in the distributors' ring."""
        if self.peers is None:
            return True
        me = self.peers.ring.desc['ingesters'].get(self.rt.name)
        return me is not None and me['state'] == ACTIVE

    async def stop(self) -> None:
        """Leave the distributors' ring, so that the others stop counting this one at their next heartbeat."""
        if self.lifecycler is not None:
            await self.lifecycler.stop()

    def _of(self, tenant: str, name: str) -> Any:
        return self.p[name] if self.overrides is None else self.overrides.get(tenant, name)

    def limit(self, tenant: str) -> float:
        """This distributor's share of the tenant's rate."""
        rate = self._of(tenant, 'ingestion_rate')
        if self.bounded is not None:
            return rate / self.bounded.count()
        count = self.lifecycler.healthy_instances_count if self.lifecycler is not None else 0
        return rate / count if count else rate

    def shard(self, tenant: str) -> Ring:
        """The ingesters this distributor writes the tenant to, as it sees their ring and the tenant's size."""
        return self.ring.shuffle_shard(tenant, self._of(tenant, 'ingestion_tenant_shard_size'))

    def partition_shard(self, tenant: str) -> PartitionRing:
        """The partitions this distributor writes the tenant to (Mimir's EffectiveIngestionPartitionsTenantWriteShardSize)."""
        size = effective_write_shard_size(self._of(tenant, 'ingestion_partitions_tenant_shard_size'),
                                          self._of(tenant, 'ingestion_partitions_tenant_write_shard_size'))
        return self.partitions.ring().shuffle_shard(tenant, size)

    def _allow(self, tenant: str, n: int) -> bool:
        if self.strategy == 'infinite':
            return True
        now, bucket = self.rt.monotonic(), self.buckets.get(tenant)
        if bucket is None:
            bucket = self.buckets[tenant] = _Bucket(self.limit(tenant), self._of(tenant, 'ingestion_burst_size'), now)
        elif now >= bucket.recheck_at:
            bucket.set(now, self.limit(tenant), self._of(tenant, 'ingestion_burst_size'))
        return bucket.allow(now, n)

    def discarded(self, tenant: str) -> dict:
        return dict(self._discarded.get(tenant, {}))

    def _discard(self, tenant: str, reason: str, n: int) -> None:
        d = self._discarded.setdefault(tenant, {})
        d[reason] = d.get(reason, 0) + n
        self.rt.metric('cortex_discarded_samples_total', n, reason=reason, user=tenant)

    async def push(self, caller: str, req: dict) -> dict:
        """The push handler: refuse while starting, charge CPU per sample, drop samples too far in the future (a
        partial 400 once the rest is written), apply the tenant's ingestion rate limit to what remains (429 when
        exceeded), then write the batch to the ingesters or partitions."""
        if not self.running():
            raise HttpError(503, 'distributor is unavailable (current state: Starting)')
        tenant, series = req['tenant'], req['series']
        samples = sum(e['n'] for e in series)  # integer sum
        self.rt.metric('cortex_distributor_samples_in_total', samples, user=tenant)
        await self.rt.compute(self.p['cpu_per_sample'] * samples)
        now_ms = self.rt.wall() * 1000
        grace_ms = self.p['creation_grace_period'] * 1000
        partial, valid = None, []
        for e in series:
            if e['t'] > now_ms + grace_ms:
                self._discard(tenant, 'too_far_in_future', e['n'])
                partial = HttpError(400, 'sample with timestamp too far in the future')
                continue
            valid.append(e)
        if not valid:
            if partial is not None:
                raise partial
            return {}
        n = sum(e['n'] for e in valid)  # integer sum
        if not self._allow(tenant, n):
            self._discard(tenant, 'rate_limited', samples)
            raise HttpError(429, 'ingestion rate limit (%s) exceeded while adding %d samples'
                            % (self._of(tenant, 'ingestion_rate'), samples))
        self.rt.metric('cortex_distributor_received_samples_total', n, user=tenant)  # after validation and limits
        await self._do_batch(tenant, valid)
        if partial is not None:
            raise partial
        return {}

    async def _do_batch(self, tenant: str, series: list) -> None:
        """Mimir's sendWriteRequestToBackends: the ingesters, the partitions, or both."""
        if self.ingest is None:
            return await self._to_ingesters(tenant, series)
        if not self.send_to_ingesters:
            return await self._to_partitions(tenant, series, self.p['remote_timeout'])
        wait = self.ingest_max_wait if self.ingest_max_wait > 0 else self.p['remote_timeout']
        errors: dict[str, HttpError] = {}
        done, left = self.rt.event(), [2]

        async def run(backend: str, coro: Any) -> None:
            try:
                await coro
            except HttpError as e:
                errors[backend] = e
            left[0] -= 1
            if left[0] == 0:
                done.set()
        self.rt.spawn(run('ingesters', self._to_ingesters(tenant, series)), 'distributor.ingesters')
        self.rt.spawn(run('partitions', self._to_partitions(tenant, series, wait)), 'distributor.partitions')
        await done.wait()
        # partition errors are hard errors and take precedence over a soft ingester refusal
        if 'partitions' in errors and not self.ignore_ingest_errors:
            raise errors['partitions']
        if 'ingesters' in errors:
            raise errors['ingesters']

    async def _to_partitions(self, tenant: str, series: list, wait: float) -> None:
        """Mimir's sendWriteRequestToPartitions and the writer's MultiWriteSync."""
        ring = self.partition_shard(tenant)
        groups: dict[int, list] = {}
        try:
            for e in series:
                groups.setdefault(ring.active_partition_for_key(series_token(tenant, e['labels'])), []).append(e)
        except LookupError as err:
            raise HttpError(500, 'send data to partitions: %s' % err) from None
        deadline = self.rt.monotonic() + wait
        held = _request_bytes(series)
        self.rt.retain(held)
        state: dict[str, Any] = {'left': len(groups), 'err': None}
        done = self.rt.event()

        async def write(partition: int, group: list) -> None:
            try:
                await self.ingest.produce(partition, {'tenant': tenant, 'series': group}, deadline=deadline,
                                          unlinger=True)
            except ProduceFailed as e:
                state['err'] = state['err'] or e
            state['left'] -= 1
            if state['left'] == 0:
                done.set()
        for partition in sorted(groups):
            self.rt.spawn(write(partition, groups[partition]), 'distributor.produce')
        await done.wait()   # ProduceSync waits for every record's result
        self.rt.release(held)
        if state['err'] is not None:
            raise HttpError(500, 'send data to partitions: failed pushing to partition: %s' % state['err'])

    async def _to_ingesters(self, tenant: str, series: list) -> None:
        ring = self.shard(tenant)
        items: list[_Item] = []
        by_instance: dict[str, list[int]] = {}
        for i, e in enumerate(series):
            try:
                rs = ring.get(series_token(tenant, e['labels']), WRITE)
            except (EmptyRing, TooFewReplicas) as err:
                raise HttpError(500, str(err)) from None
            items.append(_Item(len(rs.instances) - rs.max_errors, rs.max_errors))
            for inst in rs.instances:
                by_instance.setdefault(inst['addr'], []).append(i)
        state = {'pending': len(items), 'failed': False, 'err': None, 'open': len(by_instance)}
        done = self.rt.event()
        held = _request_bytes(series)
        self.rt.retain(held)

        def record(indexes: list[int], err: Exception | None) -> None:
            for i in indexes:
                it = items[i]
                if err is not None:
                    it.failed += 1
                    if it.failed <= it.max_failures:
                        continue
                    if not state['failed']:
                        state['failed'], state['err'] = True, err
                        done.set()
                else:
                    it.succeeded += 1
                    if it.succeeded != it.min_success:
                        continue
                    state['pending'] -= 1
                    if state['pending'] == 0:
                        done.set()

        async def send(addr: str, indexes: list[int]) -> None:
            err: Exception | None = None
            try:
                await self.rt.rpc(addr, 'ingester_push', {'tenant': tenant, 'series': [series[i] for i in indexes]},
                                  timeout=self.p['remote_timeout'])
            except Cancelled:
                raise
            except RpcError as e:
                status = http_status(e)
                err = HttpError(status, str(e)) if status else HttpError(500, str(e))
            except (RpcTimeout, RpcUnavailable) as e:
                err = HttpError(500, '%s: %s' % (type(e).__name__, e))
            record(indexes, err)
            state['open'] -= 1
            if state['open'] == 0:
                self.rt.release(held)

        for addr in sorted(by_instance):
            self.rt.spawn(send(addr, by_instance[addr]), 'distributor.send')
        await done.wait()
        if state['failed']:
            raise state['err']
