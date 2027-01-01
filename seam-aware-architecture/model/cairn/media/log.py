"""The log medium: a Kafka-like broker, and the producer and consumer as Mimir 3.2.7 configures franz-go.

From Mimir 3's ingest storage on, distributors write each tenant's series to a partition of this log and
ingesters read their partition back. The log's inside is the replication protocol, the high watermark,
retention and the clients' batching and retries. Read from Apache Kafka's 4.x broker configuration
reference and design documentation, franz-go's `kgo/config.go`, and Mimir's `pkg/storage/ingest`
(`config.go`, `writer.go`, `writer_client.go`, `reader.go`, `reader_client.go`):

**Replication.** Each partition has a fixed leader and followers, with no election. Followers pull: a
replica fetch asks for records from the follower's log end and waits up to `replica.fetch.wait.max.ms`
(500 ms) for new data; its offset tells the leader how far that follower has come. The high watermark
is the lowest log end among the in-sync replicas, and consumers see only records below it. A follower
that has not fetched up to the leader's log end for `replica.lag.time.max.ms` (30 s) is dropped from the
in-sync set, checked every 15 s, and rejoins once it reaches the watermark.

**Writes.** A produce request with acks from all in-sync replicas appends at once and is answered when
the watermark passes its last record, or with an error at the request's timeout. Below
`min.insync.replicas` (1) in-sync replicas the leader refuses. An appended record stays in the log
whatever the producer is told: a write reported as failed can become visible later.

**Durability.** Nothing is fsynced per record (`log.flush.*` are off by default); a process crash loses
nothing, and a host crash loses what the page cache had not written back. A rolled segment is flushed
in the background, with the log directory. Between flushes the host's kernel and file system decide:
on ext4 with default settings (the World's disk), names are committed within 5 s and data within
about 35 s, so a host crash loses the last half minute or so; under POSIX's bare promise, which the
torn-tail test exercises, a segment's name is durable only after a roll. A leader restarting takes back what its
followers hold before it serves, a stand-in for failing over to a follower and moving leadership back
(a ruling in the plan); the high-watermark checkpoint is left out, as under that stand-in it changes
nothing a client can see.

**Segments and retention.** A segment rolls at 1 GiB or when its records span `log.roll.hours` (168 h).
Every `log.retention.check.interval.ms` (5 min, after a 30 s initial delay) whole segments whose newest
record timestamp is older than the retention (168 h) are deleted, never the active one, and the log
start moves to the next segment; the file goes a minute later. Record timestamps are the producer's
clock.

**The producer** (franz-go, as Mimir sets it): acks from all in-sync replicas, idempotence disabled,
50 ms linger, at most 20 produce requests in flight per broker, a 16 MB batch cap, and unlimited retries
with a jittered backoff (250 ms doubling to 5 s) until a record's 10 s delivery timeout, which fails every
record buffered for its partition. A request times out after the write timeout plus 2 s. With
idempotence off, a batch the leader appended before a failed answer is appended again on retry.
Mimir's writer calls ProduceSync with the push's context (franz-go `producer.go` and `sink.go` at the
vendored commit): it stops the linger of the partitions it wrote to, so the records go out at once,
and it waits for every record's result. A batch whose first record's context is done fails, with
every record buffered for its partition, when the client next looks at it: before sending it, or when
its request failed. A batch in flight runs to its answer, so the context does not bound the wait.

**The consumer** (Mimir's partition reader): fetches with at least 1 byte or a 5 s wait, up to 50 MB per
partition; starts after the last committed offset, or at the log start; commits the offset of the last
consumed record every second when it has moved; and on an offset below the log start resets to it.

Offsets are committed at the partition leader in a local log, not in a replicated offsets topic (a
ruling in the plan).
"""
from __future__ import annotations

import json
from typing import Any

from cairn.media.kv import Backoff
from cairn.media.sync import Gate, Signal, Ticker
from cairn.rt.api import DiskError, RpcError, RpcTimeout, RpcUnavailable

DEFAULTS = {
    'segment_bytes': 1 << 30,             # log.segment.bytes
    'roll_s': 168 * 3600.0,               # log.roll.hours
    'retention_s': 168 * 3600.0,          # log.retention.hours
    'retention_check_s': 300.0,           # log.retention.check.interval.ms (unverified on the page)
    'initial_task_delay_s': 30.0,         # log.initial.task.delay.ms
    'segment_delete_delay_s': 60.0,       # log.segment.delete.delay.ms
    'replica_lag_max_s': 30.0,            # replica.lag.time.max.ms
    'replica_fetch_wait_s': 0.5,          # replica.fetch.wait.max.ms
    'replica_fetch_backoff_s': 1.0,       # replica.fetch.backoff.ms
    'replica_fetch_max_bytes': 1 << 20,   # replica.fetch.max.bytes (unverified on the page)
    'replica_socket_timeout_s': 30.0,     # replica.socket.timeout.ms
    'min_insync_replicas': 1,             # min.insync.replicas
}


class NotLeader(Exception):
    """This broker does not lead the partition, or is still recovering it."""


class Loading(Exception):
    """The broker is still reading its logs back after a restart."""


class NotEnoughReplicas(Exception):
    """Fewer in-sync replicas than min.insync.replicas."""


class RequestTimedOut(Exception):
    """The high watermark did not pass the write within the request's timeout."""


class OffsetOutOfRange(Exception):
    """The fetch offset is below the log start or past the log end."""


class ProduceFailed(Exception):
    """A record was not acknowledged within its delivery timeout."""


_ERRORS = {c.__name__: c for c in (NotLeader, Loading, NotEnoughReplicas, RequestTimedOut, OffsetOutOfRange)}


def _remote(err: RpcError) -> Exception:
    name, _, msg = str(err).partition(': ')
    return _ERRORS[name](msg) if name in _ERRORS else err


def _line(record: list) -> bytes:
    return (json.dumps(record, separators=(',', ':')) + '\n').encode()


class _Segment:
    __slots__ = ('base', 'path', 'records', 'bytes', 'first_ts', 'max_ts')

    def __init__(self, base: int, path: str):
        self.base, self.path = base, path
        self.records: list[list] = []  # [offset, timestamp, value]
        self.bytes = 0
        self.first_ts: float | None = None
        self.max_ts = float('-inf')

    def add(self, record: list, size: int) -> None:
        self.records.append(record)
        self.bytes += size
        if self.first_ts is None:
            self.first_ts = record[1]
        self.max_ts = max(self.max_ts, record[1])


class _Replica:
    """One broker's copy of one partition."""

    def __init__(self, broker: 'LogBroker', partition: int, replicas: list[str]):
        rt = broker.rt
        self.broker, self.partition, self.replicas = broker, partition, list(replicas)
        self.leader = replicas[0]
        self.leading = self.leader == rt.name
        self.segments: list[_Segment] = []
        self.start = self.leo = self.hw = 0
        self.ready = False
        self.lock = Gate(rt, 1)  # appends reach the file in offset order
        self.data = Signal(rt)   # every append: wakes replica fetches
        self.moved = Signal(rt)  # the watermark moved: wakes produce requests and consumer fetches
        self.isr = set(self.replicas)
        self.follower_leo = {r: 0 for r in self.replicas if r != self.leader}
        self.caught_up = {r: rt.monotonic() for r in self.replicas if r != self.leader}
        self.groups: dict[str, int] = {}

    def dir(self) -> str:
        return 'log/%d/' % self.partition

    def records_from(self, offset: int, max_bytes: int, until: int) -> list[list]:
        """The records from `offset` up to but not including `until`, in order, stopping before the batch would exceed
        `max_bytes`; the first record is always returned, however large."""
        out, size = [], 0
        for seg in self.segments:
            if seg.records and seg.records[-1][0] < offset:
                continue
            for rec in seg.records:
                if rec[0] < offset:
                    continue
                if rec[0] >= until:
                    return out
                n = len(_line(rec))
                if out and size + n > max_bytes:
                    return out
                out.append(rec)
                size += n
        return out

    def notify_data(self) -> None:
        self.data.notify()

    def set_hw(self, hw: int) -> None:
        if hw > self.hw:
            self.hw = hw
            self.moved.notify()

    def update_hw(self) -> None:
        ends = [self.leo] + [self.follower_leo[r] for r in sorted(self.isr) if r != self.leader]
        self.set_hw(min(ends))


class LogBroker:
    """One Kafka broker. `assignment` maps each partition to its replicas, leader first; every broker
    gets the whole assignment and serves the partitions it holds."""

    def __init__(self, rt: Any, assignment: dict[int, list[str]], **params: Any):
        unknown = set(params) - set(DEFAULTS)
        if unknown:
            raise ValueError('unknown log broker parameters %s' % sorted(unknown))
        self.rt, self.p = rt, dict(DEFAULTS, **params)
        self.parts = {p: _Replica(self, p, r) for p, r in sorted(assignment.items()) if rt.name in r}
        self.stats = {'isr_shrinks': 0, 'isr_expands': 0, 'deleted_segments': 0, 'recovered_from_followers': 0,
                      'torn_bytes': 0}
        for method, handler in (('log_produce', self._produce), ('log_fetch', self._fetch),
                                ('log_replicate', self._replicate), ('log_tail', self._tail),
                                ('log_offsets', self._offsets), ('log_commit', self._commit),
                                ('log_committed', self._committed)):
            rt.serve(method, handler)
        self.loaded = False
        rt.spawn(self._start(), 'log-start')

    # --- views for tests and instruments --------------------------------------------------------

    def offsets(self, partition: int) -> tuple[int, int]:
        r = self.parts[partition]
        return r.start, r.hw

    def segment_bases(self, partition: int) -> list[int]:
        return [s.base for s in self.parts[partition].segments]

    def _export(self, r: _Replica) -> None:
        """Kafka's per-partition log gauges (LogEndOffset, Size) and the broker's count of led
        partitions with fewer in-sync replicas than replicas (UnderReplicatedPartitions)."""
        self.rt.metric('kafka_log_end_offset', r.leo, partition=r.partition)
        self.rt.metric('kafka_log_size_bytes', sum(seg.bytes for seg in r.segments), partition=r.partition)  # integer sum

    def _export_isr(self) -> None:
        under = sum(1 for r in self.parts.values() if r.leading and len(r.isr) < len(r.replicas))
        self.rt.metric('kafka_under_replicated_partitions', under)

    # --- start and recovery ---------------------------------------------------------------------

    async def _start(self) -> None:
        disk = self.rt.disk
        for p, r in sorted(self.parts.items()):
            await self._load(r)
        self.loaded = True
        try:
            offsets = (await disk.read('offsets.log')).decode()
        except DiskError:
            offsets = ''
        for line in offsets.split('\n'):
            try:
                group, p, offset = json.loads(line)
            except ValueError:
                continue
            if p in self.parts:
                self.parts[p].groups[group] = offset
        for p, r in sorted(self.parts.items()):
            if r.leading:
                await self._recover_from_followers(r)
                r.update_hw()
                r.ready = True
                self.rt.spawn(self._isr_loop(r), 'log-isr')
            else:
                r.ready = True
                self.rt.spawn(self._follow(r), 'log-follow')
        for r in self.parts.values():
            self._export(r)
        self._export_isr()
        self.rt.spawn(self._retention_loop(), 'log-retention')

    async def _load(self, r: _Replica) -> None:
        """Kafka's log recovery: read each segment and cut it at the first incomplete record."""
        disk = self.rt.disk
        for path in sorted(await disk.list(r.dir())):
            data = await disk.read(path)
            seg = _Segment(int(path.rsplit('/', 1)[1].split('.')[0]), path)
            good = 0
            for raw in data.split(b'\n')[:-1]:
                try:
                    rec = json.loads(raw)
                except ValueError:
                    break
                seg.add(rec, len(raw) + 1)
                good += len(raw) + 1
            if good < len(data):
                self.stats['torn_bytes'] += len(data) - good
                await disk.write(path, data[:good])
            if seg.records or not r.segments:
                r.segments.append(seg)
        r.segments = [s for s in r.segments if s.records] or r.segments
        if r.segments and r.segments[-1].records:
            r.leo = r.segments[-1].records[-1][0] + 1
            r.start = r.segments[0].base if r.segments[0].records else r.leo
        elif r.segments:
            r.start = r.leo = r.segments[-1].base

    async def _recover_from_followers(self, r: _Replica) -> None:
        """Ask each follower for what it holds past this log's end; a follower still loading its own
        log is asked again until it answers, an unreachable one is skipped."""
        best: dict | None = None
        for f in sorted(r.follower_leo):
            while True:
                try:
                    out = await self.rt.rpc(f, 'log_tail', {'partition': r.partition, 'offset': r.leo}, 2.0)
                    break
                except RpcError as e:
                    if not isinstance(_remote(e), Loading):
                        out = None
                        break
                    await self.rt.sleep(0.2)
                except (RpcTimeout, RpcUnavailable):
                    out = None
                    break
            if out is None:
                continue
            r.follower_leo[f] = out['leo']
            if best is None or out['leo'] > best['leo']:
                best = out
        if best is not None and best['records']:
            await self._append(r, best['records'])
            self.stats['recovered_from_followers'] += len(best['records'])
        for f in r.follower_leo:
            r.follower_leo[f] = min(r.follower_leo[f], r.leo)

    async def _tail(self, caller: str, p: dict) -> dict:
        if not self.loaded:
            raise Loading('%s is reading its logs back' % self.rt.name)
        r = self.parts[p['partition']]
        return {'leo': r.leo, 'records': r.records_from(p['offset'], 1 << 62, r.leo)}

    # --- the log --------------------------------------------------------------------------------

    async def _append(self, r: _Replica, records: list[list], number: bool = False) -> int:
        """Append records, rolling segments as Kafka does, and return the first one's offset. Replicated
        records carry their offsets; a leader's new records are given theirs here, under the lock, since
        each disk append lets another request's handler run."""
        disk = self.rt.disk
        await r.lock.acquire()
        try:
            base = r.leo
            if number:
                records = [[base + i] + rec for i, rec in enumerate(records)]
            for rec in records:
                line = _line(rec)
                seg = r.segments[-1] if r.segments else None
                if seg is None or seg.records and (seg.bytes + len(line) > self.p['segment_bytes']
                                                   or rec[1] - seg.first_ts > self.p['roll_s']):
                    if seg is not None and seg.records:
                        self.rt.spawn(self._flush(seg.path), 'log-flush')
                    if seg is None or seg.records:
                        seg = _Segment(rec[0], '%s%020d.log' % (r.dir(), rec[0]))
                        r.segments.append(seg)
                await disk.append(seg.path, line)
                seg.add(rec, len(line))
                r.leo = rec[0] + 1
        finally:
            r.lock.release()
        if not r.segments[0].records and len(r.segments) == 1:
            r.start = r.segments[0].base
        r.notify_data()
        self._export(r)
        return base

    async def _flush(self, path: str) -> None:
        """A rolled segment is flushed in the background, its name with it."""
        try:
            await self.rt.disk.fsync(path)
            await self.rt.disk.fsync_dir()
        except DiskError:
            pass  # deleted meanwhile

    async def _truncate(self, r: _Replica, offset: int) -> None:
        disk = self.rt.disk
        await r.lock.acquire()
        try:
            keep: list[_Segment] = []
            for seg in r.segments:
                if seg.base >= offset and keep:
                    await disk.delete(seg.path)
                    continue
                if seg.records and seg.records[-1][0] >= offset:
                    fresh = _Segment(seg.base, seg.path)
                    for rec in seg.records:
                        if rec[0] < offset:
                            fresh.add(rec, len(_line(rec)))
                    await disk.write(seg.path, b''.join(_line(rec) for rec in fresh.records))
                    seg = fresh
                keep.append(seg)
            r.segments = keep
            r.leo = min(r.leo, offset)
            r.hw = min(r.hw, r.leo)
        finally:
            r.lock.release()
        self._export(r)

    async def _reset(self, r: _Replica, start: int) -> None:
        """A follower whose log end is below the leader's log start drops its whole log and starts
        again at the leader's start (Kafka's handling of OFFSET_OUT_OF_RANGE for a replica)."""
        await r.lock.acquire()
        try:
            for seg in r.segments:
                await self.rt.disk.delete(seg.path)
            r.segments = []
            r.start = r.leo = r.hw = start
        finally:
            r.lock.release()
        self._export(r)

    # --- leader: produce, replica fetch, consumer fetch -----------------------------------------

    def _leader(self, partition: int) -> _Replica:
        r = self.parts.get(partition)
        if r is None or not r.leading or not r.ready:
            raise NotLeader('%s does not lead partition %d' % (self.rt.name, partition))
        return r

    async def _produce(self, caller: str, p: dict) -> dict:
        r = self._leader(p['partition'])
        if len(r.isr) < self.p['min_insync_replicas']:
            raise NotEnoughReplicas('in-sync replicas %s' % sorted(r.isr))
        t0 = self.rt.monotonic()
        base = await self._append(r, [[rec['ts'], rec['v']] for rec in p['records']], number=True)
        r.update_hw()
        last = base + len(p['records']) - 1
        while r.hw <= last:
            remaining = p['timeout'] - (self.rt.monotonic() - t0)
            if remaining <= 0 or not await r.moved.wait(remaining):
                raise RequestTimedOut('watermark %d did not pass %d' % (r.hw, last))
        if len(r.isr) < self.p['min_insync_replicas']:
            raise NotEnoughReplicas('in-sync replicas %s after append' % sorted(r.isr))
        return {'base_offset': base}

    async def _replicate(self, caller: str, p: dict) -> dict:
        r = self._leader(p['partition'])
        offset = p['offset']
        if offset > r.leo:
            return {'truncate': r.leo, 'records': [], 'hw': r.hw, 'start': r.start}
        if offset < r.start:
            return {'reset': r.start, 'records': [], 'hw': r.hw, 'start': r.start}
        now = self.rt.monotonic()
        r.follower_leo[caller] = offset
        if offset >= r.leo:
            r.caught_up[caller] = now
        if caller not in r.isr and offset >= r.hw:
            r.isr.add(caller)
            self.stats['isr_expands'] += 1
            self._export_isr()
        r.update_hw()
        if offset >= r.leo:
            await r.data.wait(p['wait'])
        return {'records': r.records_from(offset, self.p['replica_fetch_max_bytes'], r.leo), 'hw': r.hw,
                'start': r.start}

    async def _fetch(self, caller: str, p: dict) -> dict:
        r = self._leader(p['partition'])
        offset = p['offset']
        if offset < r.start or offset > r.leo:
            raise OffsetOutOfRange('offset %d outside [%d, %d]' % (offset, r.start, r.leo))
        if r.hw <= offset:
            await r.moved.wait(p['max_wait'])
        if offset < r.start:
            raise OffsetOutOfRange('offset %d below the log start %d' % (offset, r.start))
        return {'records': r.records_from(offset, p['max_bytes'], r.hw), 'hw': r.hw, 'start': r.start}

    async def _offsets(self, caller: str, p: dict) -> dict:
        r = self._leader(p['partition'])
        return {'start': r.start, 'end': r.hw}

    async def _commit(self, caller: str, p: dict) -> dict:
        r = self._leader(p['partition'])
        r.groups[p['group']] = p['offset']
        await self.rt.disk.append('offsets.log', _line([p['group'], p['partition'], p['offset']]))
        return {}

    async def _committed(self, caller: str, p: dict) -> dict:
        r = self._leader(p['partition'])
        return {'offset': r.groups.get(p['group'])}

    async def _isr_loop(self, r: _Replica) -> None:
        lag = self.p['replica_lag_max_s']
        ticker = Ticker(self.rt, lag / 2, self.rt.monotonic() + lag / 2)
        while True:
            await ticker.wait()
            now = self.rt.monotonic()
            for f in sorted(r.isr):
                if f != r.leader and now - r.caught_up[f] > lag:
                    r.isr.discard(f)
                    self.stats['isr_shrinks'] += 1
                    self._export_isr()
            r.update_hw()
            self.rt.metric('log_isr', len(r.isr), partition=r.partition)

    # --- follower -------------------------------------------------------------------------------

    async def _follow(self, r: _Replica) -> None:
        while True:
            try:
                out = await self.rt.rpc(r.leader, 'log_replicate',
                                        {'partition': r.partition, 'offset': r.leo,
                                         'wait': self.p['replica_fetch_wait_s']},
                                        self.p['replica_socket_timeout_s'])
            except (RpcError, RpcTimeout, RpcUnavailable):
                await self.rt.sleep(self.p['replica_fetch_backoff_s'])
                continue
            if 'truncate' in out:
                await self._truncate(r, out['truncate'])
                continue
            if 'reset' in out:
                await self._reset(r, out['reset'])
                continue
            if out['records']:
                await self._append(r, out['records'])
            r.hw = min(out['hw'], r.leo)

    # --- background tasks -----------------------------------------------------------------------

    async def _retention_loop(self) -> None:
        await self.rt.sleep(self.p['initial_task_delay_s'])
        ticker = Ticker(self.rt, self.p['retention_check_s'], self.rt.monotonic())
        while True:
            await ticker.wait()
            limit = self.rt.wall() - self.p['retention_s']
            for p, r in sorted(self.parts.items()):
                while len(r.segments) > 1 and r.segments[0].max_ts < limit:
                    seg = r.segments.pop(0)
                    r.start = r.segments[0].base
                    self.stats['deleted_segments'] += 1
                    self.rt.spawn(self._delete_later(seg.path), 'log-delete')
                self.rt.metric('log_start_offset', r.start, partition=p)
                self._export(r)

    async def _delete_later(self, path: str) -> None:
        await self.rt.sleep(self.p['segment_delete_delay_s'])
        try:
            await self.rt.disk.delete(path)
        except DiskError:
            pass


# --- clients ------------------------------------------------------------------------------------

class _Pending:
    __slots__ = ('value', 'size', 'ts', 'deadline', 'seq', 'ev', 'offset', 'error')

    def __init__(self, rt: Any, value: Any, size: int, deadline: float, seq: int):
        self.value, self.size, self.ts, self.deadline = value, size, rt.wall(), deadline  # size: JSON bytes, measured once
        self.seq = seq  # the order the producer took it in, which a retried record keeps
        self.ev = rt.event()
        self.offset: int | None = None
        self.error: str | None = None


class Producer:
    """franz-go's producer as Mimir's ingest-storage writer configures it."""

    def __init__(self, rt: Any, leaders: dict[int, str],
                 write_timeout: float = 10.0,              # -ingest-storage.kafka.write-timeout
                 request_timeout_overhead: float = 2.0,    # -ingest-storage.kafka.write-timeout-overhead
                 linger: float = 0.05,                     # defaultProducerLinger
                 max_inflight: int = 20,                   # defaultMaxInflightProduceRequests
                 batch_max_bytes: int = 16_000_000,        # producerBatchMaxBytes
                 max_buffered_bytes: int = 1 << 30):       # -ingest-storage.kafka.producer-max-buffered-bytes
        self.rt, self.leaders = rt, dict(leaders)
        self.write_timeout, self.overhead = write_timeout, request_timeout_overhead
        self.linger, self.batch_max_bytes = linger, batch_max_bytes
        self.max_buffered_bytes, self.buffered_bytes = max_buffered_bytes, 0
        self.inflight = {b: Gate(rt, max_inflight) for b in sorted(set(leaders.values()))}
        self.buffered: dict[int, list[_Pending]] = {}
        self.flushing: set[int] = set()
        self.fails: dict[int, int] = {}
        self.retry_at: dict[int, float] = {}
        self.wake: dict[int, Signal] = {}   # cuts a partition's linger short (ProduceSync's unlinger)
        self.rng = rt.rng('franz-go')
        self.stats = {'requests': 0, 'retries': 0, 'failed': 0}
        self.taken = 0  # records taken, which numbers them in order

    async def produce(self, partition: int, value: Any, deadline: float | None = None, unlinger: bool = False) -> int:
        """Write one record and return its offset. Mimir admits a write only if the bytes buffered and
        not yet acknowledged stay within the limit, and releases them when the record's result comes
        back, whether it succeeded or failed.

        `deadline` (monotonic) is the caller's context: the record fails once it is past it or past the
        delivery timeout, whichever comes first, but only when the client looks at its batch, before
        sending it or when its request failed; a batch in flight runs to its answer. `unlinger` is what
        ProduceSync does after buffering: the partition's linger stops and what it holds is sent now."""
        size = len(json.dumps(value))
        if self.max_buffered_bytes > 0 and self.buffered_bytes + size > self.max_buffered_bytes:
            self.stats['failed'] += 1
            raise ProduceFailed('max buffered produce bytes reached (%d)' % self.max_buffered_bytes)
        self._buffer(size)
        try:
            return await self._produce(partition, value, size, deadline, unlinger)
        finally:
            self._buffer(-size)

    def _buffer(self, delta: int) -> None:
        self.buffered_bytes += delta
        self.rt.metric('writer_buffered_produce_bytes', self.buffered_bytes)

    async def _produce(self, partition: int, value: Any, size: int, deadline: float | None, unlinger: bool) -> int:
        until = self.rt.monotonic() + self.write_timeout
        self.taken += 1
        rec = _Pending(self.rt, value, size, until if deadline is None else min(until, deadline), self.taken)
        self.buffered.setdefault(partition, []).append(rec)
        if unlinger and partition in self.flushing:
            self.wake.setdefault(partition, Signal(self.rt)).notify()
        else:
            self._drain_after(partition, 0.0 if unlinger else self.linger)
        await rec.ev.wait()
        if rec.error is not None:
            raise ProduceFailed(rec.error)
        return rec.offset

    def _backoff(self, fails: int) -> float:
        """franz-go's default retry backoff."""
        if fails <= 0:
            return 0.25
        if fails > 10:
            return 5.0
        return min(5.0, 0.25 * 2 ** (fails - 1) * (0.8 + 0.4 * self.rng.random()))

    def _drain_after(self, partition: int, delay: float) -> None:
        if partition not in self.flushing:
            self.flushing.add(partition)
            self.rt.spawn(self._drain(partition, delay), 'produce-drain')

    async def _drain(self, partition: int, delay: float) -> None:
        """Send what is buffered for the partition, in batches, after `delay` (the linger for new
        records, the backoff for a retry) and never before the partition's retry time."""
        try:
            if delay > 0:   # a linger or a backoff; an unlinger ends it, the retry time below still holds
                await self.wake.setdefault(partition, Signal(self.rt)).wait(delay)
            while self.buffered.get(partition):
                wait = self.retry_at.get(partition, 0.0) - self.rt.monotonic()
                if wait > 0:
                    await self.rt.sleep(wait)
                    continue
                batch, size = [], 0
                queue = self.buffered[partition]
                while queue and (not batch or size + queue[0].size <= self.batch_max_bytes):
                    rec = queue.pop(0)
                    batch.append(rec)
                    size += rec.size
                gate = self.inflight[self.leaders[partition]]
                await gate.acquire()
                if self.retry_at.get(partition, 0.0) > self.rt.monotonic():
                    # a request failed while this batch waited for a slot: the failed records went back to the head
                    # of the buffer, and this batch goes back behind them and waits their backoff
                    gate.release()
                    self._requeue(partition, batch)
                    continue
                if self.rt.monotonic() >= batch[0].deadline:   # maybeFailErr before the batch is written
                    gate.release()
                    self._fail_all(partition, batch, 'record timeout or context done before the batch was sent')
                    continue
                self.rt.spawn(self._send(partition, batch, gate), 'produce-send')
        finally:
            self.flushing.discard(partition)

    async def _send(self, partition: int, batch: list[_Pending], gate: Gate) -> None:
        self.stats['requests'] += 1
        payload = {'partition': partition, 'timeout': self.write_timeout,
                   'records': [{'v': rec.value, 'ts': rec.ts} for rec in batch]}
        try:
            out = await self.rt.rpc(self.leaders[partition], 'log_produce', payload,
                                    self.write_timeout + self.overhead)
        except (RpcError, RpcTimeout, RpcUnavailable) as e:
            gate.release()
            self._failed(partition, batch, '%s: %s' % (type(e).__name__, e))
            return
        gate.release()
        self.fails[partition] = 0
        for i, rec in enumerate(batch):
            rec.offset = out['base_offset'] + i
            rec.ev.set()

    def _failed(self, partition: int, batch: list[_Pending], error: str) -> None:
        """Retry the batch after the backoff, unless a record's delivery timeout has passed: then fail
        it and every record buffered for the partition (kgo.RecordDeliveryTimeout)."""
        now = self.rt.monotonic()
        if now >= batch[0].deadline:   # franz-go looks at the batch's first record
            self._fail_all(partition, batch, error)
            return
        self.fails[partition] = self.fails.get(partition, 0) + 1
        self.stats['retries'] += 1
        backoff = self._backoff(self.fails[partition])
        self.retry_at[partition] = now + backoff
        self._requeue(partition, batch)
        self._drain_after(partition, backoff)

    def _requeue(self, partition: int, batch: list[_Pending]) -> None:
        """Put records taken from the partition's buffer back into it, in the order the producer took them."""
        self.buffered[partition] = sorted(batch + self.buffered.get(partition, []), key=lambda rec: rec.seq)


    def _fail_all(self, partition: int, batch: list[_Pending], error: str) -> None:
        """kgo's failAllRecords: the batch and every record buffered for its partition fail together."""
        doomed = batch + self.buffered.pop(partition, [])
        for rec in doomed:
            rec.error = error
            rec.ev.set()
        self.stats['failed'] += len(doomed)

class Consumer:
    """Mimir's partition reader for one partition: franz-go fetches, and the partition committer."""

    def __init__(self, rt: Any, leaders: dict[int, str], group: str, partition: int,
                 commit_interval: float = 1.0,     # -ingest-storage.kafka.consumer-group-offset-commit-interval
                 fetch_max_wait: float = 5.0,      # -ingest-storage.kafka.fetch-max-wait
                 fetch_max_bytes: int = 50_000_000,  # kgo.FetchMaxPartitionBytes
                 request_timeout_overhead: float = 2.0,
                 pre_commit: Any = None):          # NotifyPreCommit: the ingester's WAL fsync before each commit
        self.rt, self.group, self.partition = rt, group, partition
        self.leader = leaders[partition]
        self.commit_interval, self.max_wait, self.max_bytes = commit_interval, fetch_max_wait, fetch_max_bytes
        self.overhead = request_timeout_overhead
        self.pre_commit = pre_commit
        self._committer: Any = None
        self.position = 0
        self.to_commit = -1
        self.committed = -1
        self.stats = {'fetches': 0, 'resets': 0, 'skipped': 0, 'errors': 0, 'commits': 0}

    async def _call(self, method: str, payload: dict, timeout: float) -> dict:
        try:
            return await self.rt.rpc(self.leader, method, dict(payload, partition=self.partition), timeout)
        except RpcError as e:
            raise _remote(e) from None

    async def start(self) -> None:
        """Start after the last committed offset, or at the log start (Mimir's getStartOffset): each
        attempt reads with the request overhead as its deadline, then dskit backoff from 100 ms to 2 s,
        ten attempts in all; the last error is raised."""
        backoff = Backoff(self.rt.rng('reader-start'), 0.1, 2.0)
        for attempt in range(10):
            try:
                out = await self._call('log_committed', {'group': self.group}, self.overhead)
                if out['offset'] is not None:
                    self.committed = self.to_commit = out['offset']
                    self.position = out['offset'] + 1
                else:
                    self.position = (await self._call('log_offsets', {}, self.overhead))['start']
                break
            except (NotLeader, RpcError, RpcTimeout, RpcUnavailable):
                delay = backoff.next_delay()
                if attempt == 9:
                    raise
                await self.rt.sleep(delay)
        self._committer = self.rt.spawn(self._commit_loop(), 'consumer-commit')

    async def last_produced(self) -> int:
        """The partition's last produced offset: one before the end (the high watermark), -1 when empty."""
        return (await self.offsets())[1]

    async def offsets(self) -> tuple[int, int]:
        """The partition's start offset and last produced offset, from one request."""
        out = await self._call('log_offsets', {}, self.overhead)
        return out['start'], out['end'] - 1

    async def stop(self) -> None:
        """The committer's stop: one last commit of the last consumed offset."""
        if self._committer is not None:
            self._committer.cancel()
        await self._commit()

    async def poll(self) -> list[tuple[int, Any, float]]:
        """One fetch: the records from the current position, or an empty list after the wait."""
        self.stats['fetches'] += 1
        try:
            out = await self._call('log_fetch', {'offset': self.position, 'max_bytes': self.max_bytes,
                                                 'max_wait': self.max_wait}, self.max_wait + self.overhead)
        except OffsetOutOfRange:
            start = (await self._call('log_offsets', {}, self.overhead))['start']
            self.stats['resets'] += 1
            self.stats['skipped'] += max(0, start - self.position)
            self.position = start
            return []
        except (NotLeader, RpcError, RpcTimeout, RpcUnavailable):
            self.stats['errors'] += 1
            await self.rt.sleep(0.25)
            return []
        records = [(rec[0], rec[2], rec[1]) for rec in out['records']]
        if records:
            self.position = records[-1][0] + 1
        now = self.rt.wall()
        for _, _, ts in records:  # against the writer's clock, as Mimir measures it
            self.rt.metric('reader_receive_delay_seconds', now - ts, partition=self.partition)
        return records

    def consumed(self, offset: int) -> None:
        """Mark records up to `offset` consumed; the committer sends it at its next tick."""
        self.to_commit = offset
        self.rt.metric('reader_last_consumed_offset', offset, partition=self.partition)

    async def _commit_loop(self) -> None:
        ticker = Ticker(self.rt, self.commit_interval, self.rt.monotonic() + self.commit_interval)
        while True:
            await ticker.wait()
            await self._commit()

    async def _commit(self) -> None:
        offset = self.to_commit
        if offset < 0 or offset == self.committed:
            return
        if self.pre_commit is not None:
            try:
                await self.pre_commit()
            except (OSError, DiskError):
                pass   # Mimir logs "pre-commit notification failed, continuing with commit"
        try:
            await self._call('log_commit', {'group': self.group, 'offset': offset}, self.overhead)
        except (NotLeader, RpcError, RpcTimeout, RpcUnavailable):
            return
        self.committed = offset
        self.stats['commits'] += 1
        self.rt.metric('reader_last_committed_offset', offset, partition=self.partition)
