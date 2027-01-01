"""The ingester: one TSDB per tenant, an in-memory head behind a write-ahead log.

Read from Mimir 3.2.7 (`pkg/ingester/ingester.go`, `user_tsdb.go`, `errors.go`, `pkg/distributor/errors.go`)
and the Prometheus TSDB it vendors (`tsdb/head_append.go`, `tsdb/head.go`, `tsdb/wlog/wlog.go`,
`tsdb/record/record.go`). Defaults are Mimir's, flag names in the comments.

**Push.** While the ingester is starting, or past `-ingester.instance-limits.max-inflight-push-requests`
(30,000), a push is refused with 503 (instance limit, which the distributor answers as 503). Otherwise
each entry is checked against its tenant's head:
- too old: before `max(min valid time, head max time - block range / 2)` (`appendableMinValidTime`);
- out of order: before its series' last sample; a repeated timestamp is ignored;
- a new series past the tenant's series limit. Without overrides it is a local limit per ingester
  (Cortex 1.0's `-ingester.max-series-per-user` default of 5,000,000). With them (v5) it is this
  ingester's share of the tenant's global limit, worked out at every new series from the ring and the
  overrides as this process sees them: the global limit times the replication factor, over the ingesters
  that hold tokens or the tenant's shard if that is smaller. A global limit of 0, or a ring seen empty, is
  no limit. Not modelled: the division by zone, and the owned-series count (off by default).
These are soft errors: the accepted entries are written to the WAL, applied, and the push answers 400
with the first error (bad data and tenant limit both map to 400).

**WAL.** One `Log` call per push, holding a series record for the new series and a samples record. The
call ends with the bytes in the page cache; a segment is fsynced only when the next one is cut, in the
background. A record that would not fit in the segment's remaining space cuts a new segment first
(128 MiB, `-blocks-storage.tsdb.wal-segment-size-bytes`). Records are sized by Prometheus's encoding
(the files hold a compact stand-in), uncompressed as `-blocks-storage.tsdb.wal-compression-enabled`
defaults to false. Opening the WAL starts a new segment after the last one found.

**Restart.** The ingester replays every segment, in order, before it accepts pushes. A record cut short
by a crash ends the replay of its segment: the segment is truncated there and any later segment is
deleted, as Prometheus repairs a corrupt WAL.

**Blocks.** Every minute (first after a random part of half a minute, the jitter Mimir draws for one
zone) each tenant's head is compacted under its append lock: while it spans more than 1.5 block ranges,
its oldest 2 h range is cut into a block (Prometheus `DB.Compact`, timely compaction off); a head idle
for an hour plus up to 25% (drawn once per ingester) is cut whole. A block is written to local disk,
synced, and its samples leave the head, whose min valid time moves to the block's end; series without
samples left are dropped. The WAL is then checkpointed as Prometheus's `truncateWAL` does: of the
segments before the open one, the oldest two thirds are replaced by a checkpoint holding the live series
and the samples not yet in a block. A restart loads the local blocks first and replays only samples at
or after the newest block's end.

**Shipping.** Every minute (+-1%, drawn once), up to 10 tenants at a time, Mimir's shipper uploads each
unshipped block, oldest first, with meta.json last; a block whose meta.json is already in the bucket is
recorded as shipped; an upload error moves on to the next block; the shipped set is written to a file
after every sync. A shipped block is deleted locally once it is beyond the time retention behind the
newest block (Prometheus `BeyondTimeRetention`) and was shipped more than 13 h ago (Mimir
`blocksToDelete`), checked every minute. A tenant idle for 13 h, with an empty head and nothing
unshipped, is closed and its files deleted (checked every 5 minutes; only with a bucket).

**Partition reader (v6, ingest storage).** Given a consumer, the ingester reads its partition (Mimir's
`pkg/storage/ingest/reader.go`) and refuses pushes (`-ingester.push-grpc-method-enabled=false`, gRPC
Unimplemented, 501 here). Start: replay the WAL, start compaction, start the consumer at the last committed
offset, then catch up before it is ready: consume up to a last produced offset fetched directly and repeat
until the time since that fetch is at most the maximum lag (15 s); above the target lag (2 s), try for the
target for at most twice the maximum; if that timed out, the maximum again. A fetch's records are applied as
pushes were (same CPU per sample); a client error (4xx) is counted and the rest goes on, any other error
retries the whole fetch, backing off from 250 ms to 2 s. The records go through Mimir's parallel pusher: every
tenant of a fetch is ingested on shards of its own, side by side, max(1, min(samples / batch size / target
flushes per shard, max)) of them (8, 150, 40), each series hashed to one shard, so a backlog spreads over the
cores and a trickle does not (Mimir estimates the samples from the records' bytes; here they are counted). Before
each offset commit every tenant's open WAL
segment is fsynced (`NotifyPreCommit`); a failed fsync does not stop the commit. The last produced offset is
polled every 0.5 s (the jsonnet's value); a strong read waits until the partition is consumed up to the offset
the request carries for it, or else up to the result of the next poll, for at most 20 s, then fails with 500.
The read consistency comes from the request, else the tenant's `ingest_storage_read_consistency`. With a
partition ring the series limit is the global limit over the active partitions of the tenant's write shard,
with no replication factor (`partitionRingLimiterStrategy`). Without shipping (zone c under the jsonnet) a block
is deleted 13 h after its creation, and an idle tenant is closed without the unshipped check. Not modelled:
the batching queues inside a shard (a shard's share of a record is ingested as one request), `EnforceReadMaxDelay`, the offset file, the instance ring.

**Cost.** Mimir's capacity planning gives 2.5 GB of memory and 1 core per 300,000 in-memory series. The
memory is read as the heap goal of a Go runtime at GOGC 100, so each series retains half of 2.5 GB /
300,000; the CPU is read at a 15 s scrape, 50 microseconds per sample. Replay costs a tenth of that per
sample (an Estimate).
"""
from __future__ import annotations

import bisect
import json
import zlib
from typing import Any

from .. import blockfmt
from ..media.bucket import BucketClient, BucketError
from ..media.kv import Backoff, ConsensusClient
from ..media.log import NotLeader
from ..media.partition_ring import KEY as PARTITION_KEY
from ..media.partition_ring import PartitionLifecycler, effective_write_shard_size
from ..media.ring import ACTIVE, ClassicLifecycler, RingClient
from ..media.sync import Gate, Signal, Ticker, wait_for
from ..rt.api import Cancelled, DiskError, RpcError, RpcTimeout, RpcUnavailable
from ..series import HttpError

MIN = float('-inf')
INF = float('inf')

DEFAULTS = {
    'block_range': 2 * 3600 * 1000,          # -blocks-storage.tsdb.block-ranges-period, ms
    'wal_segment_size': 128 * 1024 * 1024,   # -blocks-storage.tsdb.wal-segment-size-bytes
    'max_series_per_user': 5_000_000,        # Cortex 1.0 -ingester.max-series-per-user
    'replication_factor': 3,                 # -ingester.ring.replication-factor, for the share of a global limit
    'heartbeat_timeout': 60.0,               # -ingester.ring.heartbeat-timeout
    'max_inflight_push_requests': 30_000,    # -ingester.instance-limits.max-inflight-push-requests
    'bytes_per_series': 2.5e9 / 300_000 / 2,  # capacity planning, live heap at GOGC 100
    'cpu_per_sample': 1.0 / (300_000 / 15.0),  # capacity planning, 1 core per 300,000 series at 15 s
    'replay_cpu_per_sample': 0.1 / (300_000 / 15.0),  # Estimate
    'compaction_cpu_per_sample': 1e-6,       # Estimate
    'block_bytes_per_sample': 1.5,           # Prometheus storage docs: 1 to 2 bytes per sample
    'compaction_interval': 60.0,             # -blocks-storage.tsdb.head-compaction-interval
    'compaction_idle_timeout': 3600.0,       # -blocks-storage.tsdb.head-compaction-idle-timeout, +25% jitter
    'ship_interval': 60.0,                   # -blocks-storage.tsdb.ship-interval, +-1% jitter
    'ship_concurrency': 10,                  # -blocks-storage.tsdb.ship-concurrency
    'ingestion_concurrency_max': 8,          # -ingest-storage.kafka.ingestion-concurrency-max (0: one by one)
    'ingestion_concurrency_batch_size': 150,  # -ingest-storage.kafka.ingestion-concurrency-batch-size
    'ingestion_concurrency_target_flushes_per_shard': 40,  # ...-ingestion-concurrency-target-flushes-per-shard
    'retention': 13 * 3600.0,                # -blocks-storage.tsdb.retention-period
    'close_idle_tsdb_timeout': 13 * 3600.0,  # -blocks-storage.tsdb.close-idle-tsdb-timeout
    'close_idle_tsdb_interval': 300.0,       # DefaultCloseIdleTSDBInterval
    'bucket_timeout': 120.0,                 # -blocks-storage.s3.http.response-header-timeout
    'query_cpu_per_sample': 1e-7,            # Estimate: 100 ns per sample scanned
    'delete_inactive_partition_after': 13 * 3600.0,  # -ingester.partition-ring.delete-inactive-partition-after
    'alloc_per_sample': 256.0,               # Estimate: short-lived bytes a pushed sample allocates (decode, copies)
}

RECORD_HEADER = 7
NO_SAMPLE = -(2 ** 63)  # Prometheus marks a series without samples with math.MinInt64  # wlog: type byte, length (2) and CRC32 (4) per record fragment


def _varint(z: int) -> int:
    n = 1
    while z >= 0x80:
        z >>= 7
        n += 1
    return n


def _zigzag_bytes(lo: int, hi: int) -> int:
    """Bytes of signed (zigzag) varints for every integer in [lo, hi). A zigzag value fits k bytes when
    it is below 2^(7k), which holds for exactly the integers in [-2^(7k-1), 2^(7k-1))."""
    total, prev, k = 0, 0, 1
    while prev < hi - lo:
        half = 1 << (7 * k - 1)
        inside = max(0, min(hi, half) - max(lo, -half))
        total += k * (inside - prev)
        prev, k = inside, k + 1
    return total


def samples_record_bytes(runs: list) -> int:
    """A Prometheus samples record: a type byte, the first sample's ref and time (8 bytes each), then per
    sample the zigzag varints of its ref and time deltas and the 8-byte value. `runs` holds
    (first ref, series count, time delta ms) per entry, in order; deltas are from the first entry."""
    if not runs:
        return 0
    base = runs[0][0]
    total = 1 + 16
    for ref, n, dt in runs:
        total += _zigzag_bytes(ref - base, ref - base + n) + n * (_varint(2 * dt if dt >= 0 else -2 * dt - 1) + 8)
    return total


def series_record_bytes(labels: list, n: int) -> int:
    """A series record for n series sharing a label set: a type byte, then per series its 8-byte ref and
    the labels as uvarint-prefixed strings after a uvarint count."""
    each = 8 + _varint(len(labels))
    for name, value in labels:
        each += _varint(len(name.encode())) + len(name.encode()) + _varint(len(value.encode())) + len(value.encode())
    return 1 + n * each


class _Series:
    __slots__ = ('labels', 'n', 'ref', 'last_t', 'ts')

    def __init__(self, labels: list, n: int, ref: int, last_t: int):
        self.labels, self.n, self.ref, self.last_t = labels, n, ref, last_t
        self.ts: list[int] = []  # sample timestamps in the head, shared by the label set's n series


def _matches(labels: list, matchers: dict) -> bool:
    have = dict(labels)
    return all(have.get(k) == v for k, v in matchers.items())


class _TSDB:
    def __init__(self, rt: Any, tenant: str, now_wall: float):
        self.tenant = tenant
        self.series: dict[str, _Series] = {}
        self.by_ref: dict[int, _Series] = {}
        self.num_series = 0
        self.samples = 0
        self.min_t: float = MIN
        self.max_t: float = MIN
        self.min_valid_t: float = MIN
        self.ranges: dict[int, dict] = {}  # range start -> {'samples', 'series': {ref: n}}
        self.next_ref = 0
        self.segment = 0
        self.seg_bytes: dict[int, int] = {0: 0}
        self.seg_samples: dict[int, int] = {0: 0}
        self.blocks: dict[str, dict] = {}
        self.block_series: dict[str, list] = {}  # ulid -> [[labels, n, timestamps]], as Prometheus mmaps chunks
        self.shipped: dict[str, int] = {}  # ulid -> wall ms
        self.lock = Gate(rt, 1)
        self.discarded: dict[str, int] = {}
        self.last_update = now_wall

    def appendable_min_valid(self, block_range: int) -> float:
        cw = self.max_t - block_range // 2 if self.max_t != MIN else MIN
        return max(cw, self.min_valid_t)

    def path(self, seg: int) -> str:
        return 'wal/%s/%08d' % (self.tenant, seg)

    def block_dir(self, ulid: str) -> str:
        return 'tsdb/%s/%s/' % (self.tenant, ulid)


def _segment_number(path: str) -> int | None:
    name = path.rsplit('/', 1)[1]
    return int(name) if name.isdigit() else None


def _checkpoint_number(path: str) -> int | None:
    name = path.rsplit('/', 1)[1]
    return int(name[11:]) if name.startswith('checkpoint.') and name[11:].isdigit() else None


class Ingester:
    def __init__(self, rt: Any, bucket: str | None = None, kv: Any = None, ring_key: str = 'collectors/ring',
                 instance_id: str | None = None, zone: str = '', overrides: Any = None, *,
                 consumer: Any = None, partitions: Any = None, ship: bool = True,
                 partition_kv: Any = None, partition_key: str = PARTITION_KEY,
                 target_lag: float = 2.0,     # -ingest-storage.kafka.target-consumer-lag-at-startup
                 max_lag: float = 15.0,       # -ingest-storage.kafka.max-consumer-lag-at-startup
                 lpo_poll: float = 0.5,       # -ingest-storage.kafka.last-produced-offset-poll-interval (jsonnet)
                 strong_wait: float = 20.0,   # -ingest-storage.kafka.wait-strong-read-consistency-timeout
                 **params: Any):
        if overrides is not None and kv is None and partitions is None:
            raise ValueError('an ingester needs its ring to take its share of a global limit')
        unknown = set(params) - set(DEFAULTS)
        if unknown:
            raise TypeError('unknown ingester parameters: %s' % sorted(unknown))
        self.rt = rt
        self.p = dict(DEFAULTS, **params)
        self.bucket = BucketClient(rt, bucket, self.p['bucket_timeout'], attempts=10) if bucket else None  # minio-go MaxRetry
        self.tsdbs: dict[str, _TSDB] = {}
        self.state = 'starting'
        self.inflight = 0
        self.stats = {'torn_bytes': 0, 'uploads': 0, 'upload_failures': 0, 'compactions': 0}
        self.rng = rt.rng('ingester')
        self.idle_timeout = self.p['compaction_idle_timeout'] * (1 + 0.25 * self.rng.random())
        self.ship_interval = self.p['ship_interval'] * (1 + 0.01 * (2 * self.rng.random() - 1))
        self.last_ulid = (0, 0)
        self.gauges: dict[str, float] = {}
        self.kv = None if kv is None else ConsensusClient(rt, kv) if isinstance(kv, str) else kv(rt)
        self.ring_key, self.instance_id, self.zone = ring_key, instance_id or rt.name, zone
        self.lifecycler: ClassicLifecycler | None = None
        self.overrides = overrides
        self.ring = None if overrides is None or partitions is not None else RingClient(
            rt, self.kv, ring_key, self.p['heartbeat_timeout'], self.p['replication_factor'])
        self.consumer, self.partitions, self.ship = consumer, partitions, ship
        self.partition_kv = None if partition_kv is None else (
            ConsensusClient(rt, partition_kv) if isinstance(partition_kv, str) else partition_kv(rt))
        self.partition_key = partition_key
        self.partition_lifecycler: PartitionLifecycler | None = None
        self.prepared = False       # prepare-shutdown was called: flush, unregister and give up the partition
        self._consume_task: Any = None
        self.target_lag, self.max_lag, self.lpo_poll, self.strong_wait = target_lag, max_lag, lpo_poll, strong_wait
        self.consumed_offset = -1
        self.startup_lag: float | None = None   # the lag the startup passes ended with (Mimir logs current_lag)
        self._consumed = Signal(rt)
        self._lpo_next = rt.event()   # the result of the next last produced offset fetch
        self._lpo_value: Any = None
        if consumer is not None:
            consumer.pre_commit = self._pre_commit
        rt.serve('ingester_push', self.push)
        rt.serve('ingester_query', self.query)
        rt.serve('ingester_prepare_shutdown', self.prepare_shutdown)
        rt.spawn(self._start(), 'ingester.start')

    def _wall_ms(self) -> int:
        return int(self.rt.wall() * 1000)

    def series_limit(self, tenant: str) -> float:
        """The in-memory series this ingester allows the tenant now."""
        if self.overrides is None:
            return self.p['max_series_per_user']
        total = self.overrides.get(tenant, 'max_global_series_per_user')
        if self.partitions is not None:  # Mimir's partitionRingLimiterStrategy: no replication factor
            size = effective_write_shard_size(self.overrides.get(tenant, 'ingestion_partitions_tenant_shard_size'),
                                              self.overrides.get(tenant, 'ingestion_partitions_tenant_write_shard_size'))
            share = self.partitions.ring().shuffle_shard_size(size)
            return int(total / share) or INF if share and total else INF
        size = self.overrides.get(tenant, 'ingestion_tenant_shard_size')
        share = self.ring.ring.writable_instances_with_tokens_count()
        if size > 0:
            share = min(share, size)
        return int(total * self.p['replication_factor'] / share) or INF if share else INF

    # -- inspection, for tests and instruments that read the process from outside

    def head(self, tenant: str) -> dict | None:
        db = self.tsdbs.get(tenant)
        if db is None or db.num_series == 0:
            return None
        return {'series': db.num_series, 'samples': db.samples, 'min_t': db.min_t, 'max_t': db.max_t}

    def discarded(self, tenant: str) -> dict:
        return dict(self.tsdbs[tenant].discarded)

    def wal_samples(self, tenant: str) -> list[int]:
        return [v for _, v in sorted(self.tsdbs[tenant].seg_samples.items())]

    def wal_logical_sizes(self, tenant: str) -> list[int]:
        return [v for _, v in sorted(self.tsdbs[tenant].seg_bytes.items())]

    def shipped(self, tenant: str) -> list[str]:
        return sorted(self.tsdbs[tenant].shipped)

    # -- start: load blocks, replay the WAL, then run the loops

    async def _start(self) -> None:
        tenants = {p.split('/')[1] for p in await self.rt.disk.list('wal/')}
        tenants |= {p.split('/')[1] for p in await self.rt.disk.list('tsdb/')}
        for tenant in sorted(tenants):
            db = self._tsdb(tenant)
            await self._load_blocks(db)
            await self._replay(db)
        if self.consumer is not None:  # Mimir starts compaction, then the partition reader, before the lifecycler
            self.rt.spawn(self._compaction_loop(), 'ingester.compaction')
            await self.consumer.start()
            self.consumed_offset = self.consumer.position - 1
            self.rt.spawn(self._lpo_loop(), 'ingester.lpo')
            await self._catch_up()
            self._consume_task = self.rt.spawn(self._consume_loop(), 'ingester.consume')
        self.state = 'running'
        self._head_gauges()
        if self.kv is not None:  # Mimir opens the TSDBs before it starts the lifecycler
            self.lifecycler = ClassicLifecycler(self.rt, self.kv, self.ring_key, self.instance_id, zone=self.zone)
        if self.partition_kv is not None and self.consumer is not None:
            self.rt.spawn(self._start_partition_lifecycler(), 'ingester.partition-lifecycler')
        if self.consumer is None:
            self.rt.spawn(self._compaction_loop(), 'ingester.compaction')
        if self.bucket is not None:
            if self.ship:
                self.rt.spawn(self._ship_loop(), 'ingester.ship')
            self.rt.spawn(self._close_idle_loop(), 'ingester.close-idle')

    async def _load_blocks(self, db: _TSDB) -> None:
        paths = await self.rt.disk.list('tsdb/%s/' % db.tenant)
        dirs = sorted({'/'.join(p.split('/')[:3]) + '/' for p in paths if p.count('/') >= 3})
        for d in dirs:
            meta = d + 'meta.json'
            if meta in paths:
                m = json.loads(await self.rt.disk.read(meta))
                db.blocks[m['ulid']] = m
                db.block_series[m['ulid']] = blockfmt.read_chunks(await self.rt.disk.read(d + 'chunks/000001'))
                db.min_valid_t = max(db.min_valid_t, m['max_t'])
            else:  # a block whose write did not finish
                for f in paths:
                    if f.startswith(d):
                        await self.rt.disk.delete(f)
        shipper = 'tsdb/%s/shipper.json' % db.tenant
        if shipper in paths:
            db.shipped = {u: t for u, t in json.loads(await self.rt.disk.read(shipper)).items() if u in db.blocks}

    async def _replay(self, db: _TSDB) -> None:
        paths = await self.rt.disk.list('wal/%s/' % db.tenant)
        checkpoints = sorted(n for n in map(_checkpoint_number, paths) if n is not None)
        segs = sorted(n for n in map(_segment_number, paths) if n is not None)
        if checkpoints:
            data = await self.rt.disk.read('wal/%s/checkpoint.%08d' % (db.tenant, checkpoints[-1]))
            for line in data.split(b'\n')[:-1]:
                rec = json.loads(line)
                self._apply(db, rec['s'], rec['x'])
            segs = [n for n in segs if n > checkpoints[-1]]
        db.seg_bytes, db.seg_samples = {}, {}
        for i, seg in enumerate(segs):
            data = await self.rt.disk.read(db.path(seg))
            good, samples, size = 0, 0, 0
            for line in data.split(b'\n')[:-1]:
                try:
                    rec = json.loads(line)
                except ValueError:
                    break
                good += len(line) + 1
                samples += self._apply(db, rec['s'], rec['x'])
                size += rec['b']
            torn = good < len(data)
            if torn:  # keep the good prefix, drop every later segment
                self.stats['torn_bytes'] += len(data) - good
                await self.rt.disk.write(db.path(seg), data[:good])
                for later in segs[i + 1:]:
                    await self.rt.disk.delete(db.path(later))
            await self.rt.compute(self.p['replay_cpu_per_sample'] * samples)
            db.seg_bytes[seg], db.seg_samples[seg] = size, samples
            if torn:
                segs = segs[:i + 1]
                break
        last = max(segs + checkpoints) if segs or checkpoints else -1
        db.segment = last + 1
        db.seg_bytes[db.segment], db.seg_samples[db.segment] = 0, 0

    def _tsdb(self, tenant: str) -> _TSDB:
        db = self.tsdbs.get(tenant)
        if db is None:
            db = self.tsdbs[tenant] = _TSDB(self.rt, tenant, self.rt.wall())
        return db

    def _apply(self, db: _TSDB, new: list, samples: list) -> int:
        """Apply a WAL record's new series and samples to the head, skipping samples a local block already
        holds; returns the samples applied."""
        R = self.p['block_range']
        for labels, n, ref in new:
            if ref in db.by_ref:
                continue
            key = json.dumps(labels, separators=(',', ':'))
            db.series[key] = db.by_ref[ref] = _Series(labels, n, ref, NO_SAMPLE)
            db.num_series += n
            db.next_ref = max(db.next_ref, ref + n)
            self.rt.retain(n * self.p['bytes_per_series'])
        count = 0
        for ref, n, t in samples:
            if t < db.min_valid_t or ref not in db.by_ref:
                continue
            s = db.by_ref[ref]
            s.last_t = max(s.last_t, t)
            if not s.ts or t > s.ts[-1]:
                s.ts.append(t)
            else:
                bisect.insort(s.ts, t)
            db.samples += n
            count += n
            db.min_t = t if db.min_t == MIN else min(db.min_t, t)
            db.max_t = max(db.max_t, t)
            r = db.ranges.setdefault(t - t % R, {'samples': 0, 'series': {}})
            r['samples'] += n
            r['series'][ref] = n
        return count

    async def _start_partition_lifecycler(self) -> None:
        """Mimir's starting: wait until this instance is ACTIVE in its ring (dskit WaitInstanceState, backing off
        from 100 ms to 1 s), then start the partition lifecycler, which creates the partition and owns it."""
        if self.lifecycler is not None:
            backoff = Backoff(self.rt.rng('ingester-wait-active'), 0.1, 1.0)
            while self.lifecycler.state != ACTIVE:
                await self.rt.sleep(backoff.next_delay())
        self.partition_lifecycler = PartitionLifecycler(self.rt, self.partition_kv, self.consumer.partition,
                                                        self.instance_id, key=self.partition_key,
                                                        create_on_startup=not self.prepared,
                                                        remove_owner_on_shutdown=self.prepared,
                                                        delete_inactive_after=self.p['delete_inactive_partition_after'])

    async def prepare_shutdown(self, caller: str, req: dict) -> dict:
        """Mimir's `POST /ingester/prepare-shutdown`: the next shutdown flushes the head to the bucket, leaves the
        ring, and gives up the partition (no partition is created at a later start). Refused unless running. The
        marker file that re-applies it after a crash is not modelled."""
        if self.state != 'running':
            raise HttpError(503, 'ingester is %s' % self.state)
        self.prepared = True
        if self.partition_lifecycler is not None:
            self.partition_lifecycler.create_on_startup = False
            self.partition_lifecycler.remove_owner_on_shutdown = True
        return {}

    async def _flush(self) -> None:
        """Mimir's Flush: compact the whole head of every tenant into blocks, then ship them."""
        R = self.p['block_range']
        for tenant in sorted(self.tsdbs):
            db = self.tsdbs[tenant]
            await db.lock.acquire()
            try:
                while db.samples > 0:
                    start = int(db.min_t) - int(db.min_t) % R
                    await self._cut(db, start, min(start + R, int(db.max_t) + 1))
            finally:
                db.lock.release()
            if self.ship and self.bucket is not None:
                await self._sync_blocks(db)

    async def shutdown(self) -> None:
        """A graceful stop: the lifecycler leaves the ring, then every TSDB is closed, which syncs its WAL
        (blocks are not flushed: `-blocks-storage.tsdb.flush-blocks-on-shutdown` is false)."""
        self.state = 'stopping'
        if self.consumer is not None:  # the partition reader stops first, committing what was consumed
            if self._consume_task is not None:
                self._consume_task.cancel()
            await self.consumer.stop()
        if self.partition_lifecycler is not None:
            await self.partition_lifecycler.stop()
        flush = self._flush if self.prepared else None
        if self.lifecycler is not None:
            await self.lifecycler.stop(flush)
        elif flush is not None:
            await flush()
        for tenant in sorted(self.tsdbs):
            db = self.tsdbs[tenant]
            if await self.rt.disk.exists(db.path(db.segment)):
                await self.rt.disk.fsync(db.path(db.segment))

    # -- query

    async def query(self, caller: str, req: dict) -> dict:
        """Mimir's QueryStream over the tenant's whole TSDB: local blocks and the head."""
        if self.state != 'running':
            raise HttpError(503, 'ingester not running')
        if self.consumer is not None:
            await self._enforce_read_consistency(req)
        db = self.tsdbs.get(req['tenant'])
        if db is None:
            return {'series': []}
        start, end, matchers = req['start'], req['end'], req['matchers']
        found: dict[str, list] = {}
        chunks = 0  # the ChunkCount of every streamed series: each block's chunks and the head's
        for ulid in sorted(db.blocks, key=lambda u: (db.blocks[u]['min_t'], u)):
            m = db.blocks[ulid]
            if m['max_t'] <= start or m['min_t'] > end:
                continue
            for labels, n, ts in db.block_series[ulid]:
                if _matches(labels, matchers):
                    entry = found.setdefault(json.dumps(labels, separators=(',', ':')), [labels, n, []])
                    entry[2].extend(t for t in ts if start <= t <= end)
                    chunks += n * blockfmt.chunks_in_range(ts, start, end)
        for key in sorted(db.series):
            s = db.series[key]
            if _matches(s.labels, matchers):
                entry = found.setdefault(key, [s.labels, s.n, []])
                entry[2].extend(t for t in s.ts if start <= t <= end)
                chunks += s.n * blockfmt.chunks_in_range(s.ts, start, end, window=self.p['block_range'])
        series = [[labels, n, sorted(set(ts))] for labels, n, ts in (found[k] for k in sorted(found)) if ts]
        scanned = sum(n * len(ts) for _, n, ts in series)  # integer sum
        await self.rt.compute(self.p['query_cpu_per_sample'] * scanned)
        return {'series': series, 'chunks': chunks}

    # -- push

    async def push(self, caller: str, req: dict) -> dict:
        """The push handler of the classic write path: 501 when the ingester consumes a partition instead, 503 unless
        running or at the in-flight push limit, otherwise the samples go into the head."""
        if self.consumer is not None:  # -ingester.push-grpc-method-enabled=false: codes.Unimplemented
            raise HttpError(501, 'the push method is disabled')
        if self.state != 'running':
            raise HttpError(503, 'ingester not running')
        if self.inflight >= self.p['max_inflight_push_requests']:
            raise HttpError(503, 'max in-flight push requests reached')
        self.inflight += 1
        self._gauge('cortex_ingester_inflight_push_requests', self.inflight)
        try:
            return await self._ingest(req)
        finally:
            self.inflight -= 1
            self._gauge('cortex_ingester_inflight_push_requests', self.inflight)
            self._head_gauges()

    async def _ingest(self, req: dict) -> dict:
        total = sum(e['n'] for e in req['series'])  # integer sum
        await self.rt.compute(self.p['cpu_per_sample'] * total, alloc=self.p['alloc_per_sample'] * total)
        db = self._tsdb(req['tenant'])
        await db.lock.acquire()
        try:
            return await self._append(db, req['series'])
        finally:
            db.lock.release()

    # -- the partition reader (ingest storage)

    async def _pre_commit(self) -> None:
        """NotifyPreCommit: fsync every tenant's open WAL segment before the offset is committed."""
        for tenant in sorted(self.tsdbs):
            db = self.tsdbs[tenant]
            if await self.rt.disk.exists(db.path(db.segment)):
                await self.rt.disk.fsync(db.path(db.segment))

    async def _consume(self, records: list) -> None:
        """One fetch, as Mimir's consumeFetches: a client error (4xx) is logged and the rest goes on; any
        other error retries the whole fetch, backing off from 250 ms to 2 s, forever."""
        backoff = Backoff(self.rt.rng('ingester-consume'), 0.25, 2.0)
        while True:
            try:
                if self.p['ingestion_concurrency_max'] == 0:
                    await self._push_records([value for _, value, _ in records])
                else:
                    await self._push_in_parallel(records)
                break
            except (HttpError, DiskError, OSError):
                self.rt.metric('cortex_ingest_storage_reader_requests_failed_total', 1, cause='server')
                await self.rt.sleep(backoff.next_delay())
        self._head_gauges()
        last = records[-1][0]
        self.consumer.consumed(last)
        self.consumed_offset = last
        self.rt.metric('cortex_ingest_storage_reader_last_consumed_offset', last, partition=self.consumer.partition)
        self._consumed.notify()

    async def _push_records(self, values: list) -> None:
        """Records one after another, as the sequential pusher does: a client error (4xx) is counted and skipped."""
        for value in values:
            try:
                await self._ingest(value)
            except HttpError as e:
                if not 400 <= e.status < 500:
                    raise
                self.rt.metric('cortex_ingest_storage_reader_requests_failed_total', 1, cause='client')

    async def _push_in_parallel(self, records: list) -> None:
        """parallelStoragePusher: shards per tenant, sized by the tenant's samples in this fetch, run side by side;
        a series always lands on the same shard, so its samples stay in order. The fetch fails if any shard did."""
        by_tenant: dict[str, list] = {}
        for _, value, _ in records:
            by_tenant.setdefault(value['tenant'], []).append(value)
        per_shard = self.p['ingestion_concurrency_batch_size'] * self.p['ingestion_concurrency_target_flushes_per_shard']
        tasks, shards = [], 0
        for tenant, values in by_tenant.items():
            samples = sum(e['n'] for v in values for e in v['series'])  # integer sum
            n = max(1, min(int(samples // per_shard), self.p['ingestion_concurrency_max']))
            work: list[list] = [[] for _ in range(n)]
            for v in values:
                parts: list[list] = [[] for _ in range(n)]
                for e in v['series']:
                    parts[zlib.crc32(json.dumps(e['labels']).encode('utf-8')) % n if n > 1 else 0].append(e)
                for k in range(n):
                    if parts[k]:
                        work[k].append(dict(v, series=parts[k]))
            tasks += [self.rt.spawn(self._push_records(w), 'ingester.pusher') for w in work]
            shards += n
        self.rt.metric('cortex_ingest_storage_reader_shards_per_push', shards)
        failure = None
        try:
            for task in tasks:
                try:
                    await task
                except (HttpError, DiskError, OSError) as e:
                    failure = failure or e
        except Cancelled:
            for task in tasks:
                task.cancel()
            raise
        if failure is not None:
            raise failure

    async def _consume_once(self) -> None:
        records = await self.consumer.poll()
        if records:
            await self._consume(records)

    async def _consume_loop(self) -> None:
        while True:
            await self._consume_once()

    async def _until_lag(self, max_lag: float, deadline: float | None) -> float | None:
        """processNextFetchesUntilLagHonored: consume up to a last produced offset fetched directly, and
        measure the lag as the time since that fetch; repeat until it is at most `max_lag`. None when the
        deadline passed first."""
        backoff = Backoff(self.rt.rng('ingester-lag'), 0.1, 1.0)
        while deadline is None or self.rt.monotonic() < deadline:
            requested = self.rt.monotonic()
            try:
                start, last = await self.consumer.offsets()
            except (NotLeader, RpcError, RpcTimeout, RpcUnavailable):
                await self.rt.sleep(backoff.next_delay())
                continue
            if start > last:  # every record deleted: nothing to consume
                return 0.0
            while self.consumed_offset < last:
                if deadline is not None and self.rt.monotonic() >= deadline:
                    return None
                await self._consume_once()
            lag = self.rt.monotonic() - requested
            self.startup_lag = lag
            if lag <= max_lag:
                return lag
        return None

    async def _catch_up(self) -> None:
        """processNextFetchesUntilTargetOrMaxLagHonored: the maximum lag first; above the target, the target
        for at most twice the maximum; if that timed out, the maximum again."""
        if self.target_lag <= 0 or self.max_lag <= 0:
            return
        lag = await self._until_lag(self.max_lag, None)
        if lag is not None and lag <= self.target_lag:
            return
        if await self._until_lag(self.target_lag, self.rt.monotonic() + 2 * self.max_lag) is None:
            await self._until_lag(self.max_lag, None)

    async def _lpo_loop(self) -> None:
        """The partition offset reader: every poll interval the next result's waiters are handed over to a
        fetch that starts now, and later callers wait for the fetch after it. dskit's timer service: at start,
        then on a ticker, so a slow fetch drops ticks and never shifts the grid."""
        ticker = Ticker(self.rt, self.lpo_poll, self.rt.monotonic() + self.lpo_poll)
        while True:
            ev, self._lpo_next = self._lpo_next, self.rt.event()
            try:
                self._lpo_value = (await self.consumer.offsets())[1]
                self.rt.metric('cortex_ingest_storage_reader_last_produced_offset_requests_total', 1)
            except (NotLeader, RpcError, RpcTimeout, RpcUnavailable) as e:
                self._lpo_value = e
                self.rt.metric('cortex_ingest_storage_reader_last_produced_offset_failures_total', 1)
            ev.value = self._lpo_value
            ev.set()
            await ticker.wait()

    async def _enforce_read_consistency(self, req: dict) -> None:
        """enforceReadConsistency: a strong read waits until the partition is consumed up to the offset the
        request carries for it, or else up to the next fetched last produced offset; at most strong_wait."""
        level = req.get('consistency')
        if level is None and self.overrides is not None:
            level = self.overrides.get(req['tenant'], 'ingest_storage_read_consistency')
        if level != 'strong':
            return
        offsets = {int(p): o for p, o in (req.get('offsets') or {}).items()}  # keys arrive as text on the wire
        with_offset = self.consumer.partition in offsets
        start = self.rt.monotonic()
        deadline = start + self.strong_wait
        self.rt.metric('cortex_ingest_storage_strong_consistency_requests_total', 1, with_offset=with_offset)
        try:
            if with_offset:
                offset = offsets[self.consumer.partition]
            else:
                ev = self._lpo_next
                if not await wait_for(self.rt, ev, deadline - self.rt.monotonic()):
                    raise HttpError(500, 'wait for read consistency: timeout waiting for the last produced offset')
                offset = ev.value
                if isinstance(offset, Exception):
                    raise HttpError(500, 'wait for read consistency: %s' % offset)
            while self.consumed_offset < offset:
                left = deadline - self.rt.monotonic()
                if left <= 0 or not await self._consumed.wait(left) and self.consumed_offset < offset:
                    raise HttpError(500, 'wait for read consistency: wait strong read consistency timeout exceeded')
        except HttpError:
            self.rt.metric('cortex_ingest_storage_strong_consistency_failures_total', 1, with_offset=with_offset)
            raise
        finally:
            self.rt.metric('cortex_ingest_storage_strong_consistency_wait_duration_seconds',
                           self.rt.monotonic() - start, with_offset=with_offset)

    def _gauge(self, name: str, value: float) -> None:
        """A gauge, exported whenever it changes (Prometheus reads it at scrape time)."""
        if self.gauges.get(name) != value:
            self.gauges[name] = value
            self.rt.metric(name, value)

    def _head_gauges(self) -> None:
        """cortex_ingester_memory_series (the TSDB's memory_series under the cortex_ingester_ prefix),
        cortex_ingester_memory_users (the open TSDBs) and cortex_ingester_tsdb_head_max_timestamp_seconds
        (the newest head sample across tenants; 0 when there is none)."""
        self._gauge('cortex_ingester_memory_series', sum(db.num_series for db in self.tsdbs.values()))  # integer sum
        self._gauge('cortex_ingester_memory_users', len(self.tsdbs))
        newest = max((db.max_t for db in self.tsdbs.values() if db.max_t != MIN), default=None)
        self._gauge('cortex_ingester_tsdb_head_max_timestamp_seconds', 0 if newest is None else newest / 1000)

    async def _append(self, db: _TSDB, entries: list) -> dict:
        first_error = None
        floor = db.appendable_min_valid(self.p['block_range'])
        new, accepted, series_bytes, pending = [], [], 0, {}
        for e in entries:
            key = json.dumps(e['labels'], separators=(',', ':'))
            s = db.series.get(key) or pending.get(key)
            reason = None
            if e['t'] < floor:
                reason = 'sample-timestamp-too-old'
            elif s is not None and e['t'] < s.last_t:
                reason = 'sample-out-of-order'
            elif s is not None and e['t'] == s.last_t:
                continue
            elif s is None and db.num_series + sum(x[1] for x in new) + e['n'] > self.series_limit(db.tenant):  # integer sum
                reason = 'per_user_series_limit'
            if reason:
                db.discarded[reason] = db.discarded.get(reason, 0) + e['n']
                first_error = first_error or reason
                continue
            if s is None:
                s = pending[key] = _Series(e['labels'], e['n'], db.next_ref + sum(x[1] for x in new), NO_SAMPLE)  # integer sum
                new.append([e['labels'], e['n'], s.ref])
                series_bytes += series_record_bytes(e['labels'], e['n']) - 1
            s.last_t = e['t']
            accepted.append([s.ref, e['n'], e['t']])
        if accepted:
            base_t = accepted[0][2]
            size = samples_record_bytes([(ref, n, t - base_t) for ref, n, t in accepted]) + RECORD_HEADER
            if new:
                size += 1 + series_bytes + RECORD_HEADER
            await self._log(db, {'s': new, 'x': accepted, 'b': size}, size)
            self._apply(db, new, accepted)
            db.last_update = self.rt.wall()
        if first_error:
            raise HttpError(400, first_error)
        return {}

    async def _log(self, db: _TSDB, rec: dict, size: int) -> None:
        if db.seg_bytes[db.segment] > 0 and db.seg_bytes[db.segment] + size > self.p['wal_segment_size']:
            prev = db.path(db.segment)
            db.segment += 1
            db.seg_bytes[db.segment], db.seg_samples[db.segment] = 0, 0
            self.rt.spawn(self._sync(prev), 'ingester.wal.sync')
        line = (json.dumps(rec, separators=(',', ':')) + '\n').encode()
        await self.rt.disk.append(db.path(db.segment), line)
        db.seg_bytes[db.segment] += size
        db.seg_samples[db.segment] += sum(n for _, n, _ in rec['x'])  # integer sum

    async def _sync(self, path: str) -> None:
        await self.rt.disk.fsync(path)

    # -- head compaction

    async def _compaction_loop(self) -> None:
        interval = self.p['compaction_interval']
        await self.rt.sleep(interval + self.rng.random() * interval / 2)
        tick = self.rt.monotonic()
        while True:
            for tenant in sorted(self.tsdbs):
                db = self.tsdbs.get(tenant)
                if db is None:
                    continue
                await db.lock.acquire()
                try:
                    await self._compact(db)
                finally:
                    db.lock.release()
                await self._apply_retention(db)
            tick += interval
            while tick <= self.rt.monotonic():
                tick += interval  # a Go ticker drops the ticks a slow iteration missed
            await self.rt.sleep(tick - self.rt.monotonic())

    async def _compact(self, db: _TSDB) -> None:
        if db.num_series == 0:
            return
        R = self.p['block_range']
        if self.rt.wall() - db.last_update > self.idle_timeout:
            while db.samples > 0:
                start = int(db.min_t) - int(db.min_t) % R
                await self._cut(db, start, min(start + R, int(db.max_t) + 1))
            return
        while db.samples > 0 and db.max_t - db.min_t > R // 2 * 3:
            start = int(db.min_t) - int(db.min_t) % R
            await self._cut(db, start, start + R)

    def _ulid(self) -> str:
        ms, rand = self._wall_ms(), self.rng.getrandbits(80)
        if ms <= self.last_ulid[0]:
            ms, rand = self.last_ulid[0], self.last_ulid[1] + 1  # monotonic within a millisecond
        self.last_ulid = (ms, rand)
        return '%012X%020X' % (ms, rand)

    async def _cut(self, db: _TSDB, start: int, end: int) -> None:
        inside = sorted(r for r in db.ranges if start <= r < end)
        samples = sum(db.ranges[r]['samples'] for r in inside)  # integer sum
        refs: dict[int, int] = {}
        for r in inside:
            refs.update(db.ranges[r]['series'])
        if samples:
            await self.rt.compute(self.p['compaction_cpu_per_sample'] * samples)
            ulid = self._ulid()
            meta = {'ulid': ulid, 'tenant': db.tenant, 'min_t': max(start, int(db.min_t)), 'max_t': end,
                    'series': sum(refs.values()), 'samples': samples,  # integer sum
                    'bytes': int(samples * self.p['block_bytes_per_sample']), 'level': 1, 'sources': [ulid],
                    'created': self._wall_ms()}
            body = sorted([db.by_ref[ref].labels, n, [t for t in db.by_ref[ref].ts if start <= t < end]]
                          for ref, n in refs.items())
            index, chunks = blockfmt.write(body)
            d = db.block_dir(ulid)
            for name, data in (('chunks/000001', chunks), ('index', index),
                               ('meta.json', json.dumps(meta, sort_keys=True).encode())):
                await self.rt.disk.write(d + name, data)
                await self.rt.disk.fsync(d + name)
            await self.rt.disk.fsync_dir()
            db.blocks[ulid] = meta
            db.block_series[ulid] = body
            self.stats['compactions'] += 1
        # truncate the head at the block's end
        for r in inside:
            del db.ranges[r]
        db.samples -= samples
        db.min_valid_t = max(db.min_valid_t, end)
        for key in sorted(db.series):
            s = db.series[key]
            s.ts = [t for t in s.ts if t >= end]
            if s.last_t < end:
                del db.series[key]
                del db.by_ref[s.ref]
                db.num_series -= s.n
                self.rt.release(s.n * self.p['bytes_per_series'])
        db.min_t = end if db.samples > 0 else MIN
        self._head_gauges()
        await self._truncate_wal(db, end)

    async def _truncate_wal(self, db: _TSDB, mint: int) -> None:
        paths = await self.rt.disk.list('wal/%s/' % db.tenant)
        segs = sorted(n for n in map(_segment_number, paths) if n is not None)
        if not segs:
            return
        first, last = segs[0], max(segs[-1], db.segment) - 1  # never the open segment
        last = first + (last - first) * 2 // 3
        if last <= first:
            return
        kept = []
        for seg in segs:
            if seg > last:
                break
            for line in (await self.rt.disk.read(db.path(seg))).split(b'\n')[:-1]:
                rec = json.loads(line)
                kept += [x for x in rec['x'] if x[2] >= mint and x[0] in db.by_ref]
        old = [n for n in map(_checkpoint_number, paths) if n is not None]
        for n in old:
            if n > last:
                return
        live = [[s.labels, s.n, s.ref] for _, s in sorted(db.series.items())]
        path = 'wal/%s/checkpoint.%08d' % (db.tenant, last)
        await self.rt.disk.write(path, (json.dumps({'s': live, 'x': kept, 'b': 0}, separators=(',', ':')) + '\n').encode())
        await self.rt.disk.fsync(path)
        await self.rt.disk.fsync_dir()
        for n in old:
            await self.rt.disk.delete('wal/%s/checkpoint.%08d' % (db.tenant, n))
        for seg in segs:
            if seg <= last:
                await self.rt.disk.delete(db.path(seg))
                db.seg_bytes.pop(seg, None)
                db.seg_samples.pop(seg, None)

    # -- local retention

    async def _apply_retention(self, db: _TSDB) -> None:
        if not db.blocks:
            return
        newest_first = sorted(db.blocks.values(), key=lambda m: (-m['max_t'], m['ulid']))
        retention_ms = int(self.p['retention'] * 1000)
        beyond = []
        for i, m in enumerate(newest_first):
            if i > 0 and newest_first[0]['max_t'] - m['max_t'] >= retention_ms:
                beyond = newest_first[i:]
                break
        deadline = self._wall_ms() - retention_ms
        for m in beyond:
            # with a shipper, 13 h after the upload; without one, 13 h after the block's creation (its ULID time)
            shipped = db.shipped.get(m['ulid']) if self.ship else m['created']
            if shipped is not None and shipped < deadline:
                for f in await self.rt.disk.list(db.block_dir(m['ulid'])):
                    await self.rt.disk.delete(f)
                del db.blocks[m['ulid']]
                del db.block_series[m['ulid']]
                db.shipped.pop(m['ulid'], None)

    # -- shipping

    async def _ship_loop(self) -> None:
        tick = self.rt.monotonic()
        while True:
            tick += self.ship_interval
            while tick <= self.rt.monotonic():
                tick += self.ship_interval
            await self.rt.sleep(tick - self.rt.monotonic())
            gate = Gate(self.rt, self.p['ship_concurrency'])
            tasks = []
            for tenant in sorted(self.tsdbs):
                await gate.acquire()
                tasks.append(self.rt.spawn(self._ship_tenant(self.tsdbs[tenant], gate), 'ingester.ship.tenant'))
            for task in tasks:
                await task

    async def _ship_tenant(self, db: _TSDB, gate: Gate) -> None:
        try:
            await self._sync_blocks(db)
        finally:
            gate.release()

    async def _sync_blocks(self, db: _TSDB) -> None:
        shipped = {}
        failures = 0
        try:
            for m in sorted(db.blocks.values(), key=lambda m: (m['min_t'], m['ulid'])):
                ulid = m['ulid']
                if ulid in db.shipped:
                    shipped[ulid] = db.shipped[ulid]
                    continue
                if m['samples'] == 0 or m['level'] > 1:
                    continue
                key = '%s/%s/' % (db.tenant, ulid)
                if await self.bucket.head(key + 'meta.json') is not None:
                    shipped[ulid] = self._wall_ms()  # the last upload must have failed after meta.json
                    continue
                try:
                    for name in ('chunks/000001', 'index', 'meta.json'):
                        await self.bucket.put(key + name, await self.rt.disk.read(db.block_dir(ulid) + name))
                except (BucketError, RpcTimeout, RpcUnavailable):
                    failures += 1
                    continue
                shipped[ulid] = self._wall_ms()
                self.stats['uploads'] += 1
                self.rt.metric('cortex_ingester_shipper_uploads_total', 1)
        except Cancelled:
            raise
        except (BucketError, RpcTimeout, RpcUnavailable):
            return  # the existence check failed: nothing is recorded this time
        finally:
            self.stats['upload_failures'] += failures
        db.shipped = {u: t for u, t in shipped.items() if u in db.blocks}
        path = 'tsdb/%s/shipper.json' % db.tenant
        await self.rt.disk.write(path + '.tmp', json.dumps(db.shipped, sort_keys=True).encode())
        await self.rt.disk.fsync(path + '.tmp')
        await self.rt.disk.rename(path + '.tmp', path)
        await self.rt.disk.fsync_dir()

    # -- closing idle tenants

    async def _close_idle_loop(self) -> None:
        while True:
            await self.rt.sleep(self.p['close_idle_tsdb_interval'])
            for tenant in sorted(self.tsdbs):
                db = self.tsdbs[tenant]
                if self.rt.wall() - db.last_update <= self.p['close_idle_tsdb_timeout']:
                    continue
                if db.num_series > 0 or self.ship and any(u not in db.shipped for u in db.blocks):
                    continue
                await db.lock.acquire()
                try:
                    for f in await self.rt.disk.list('wal/%s/' % tenant) + await self.rt.disk.list('tsdb/%s/' % tenant):
                        await self.rt.disk.delete(f)
                    await self.rt.disk.fsync_dir()
                    del self.tsdbs[tenant]
                    self._head_gauges()
                finally:
                    db.lock.release()
