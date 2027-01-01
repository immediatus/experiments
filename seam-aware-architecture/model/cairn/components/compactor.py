"""The compactor: Mimir 3.2.7's multitenant compactor with merge-only jobs (-compactor.split-and-merge-shards 0)
and one instance, so it owns every tenant (Cortex 1.x without -compactor.sharding-enabled).

**Runs.** A run starts at once, then after interval - U[0, interval) (DurationWithNegativeJitter 100%),
then every interval +-5% (DurationWithJitter, drawn once; a Go ticker drops the ticks a slow run missed).
It lists the tenants (one LIST with delimiter), shuffles them, and compacts each in turn. Listing and each
tenant are tried 3 times (-compactor.compaction-retries) with dskit backoff from 10 s to 1 min.

**A tenant.** Repeatedly, until no job ran or -compactor.max-compaction-time (1 h) has passed:
1. list the block directories and read each new meta.json (a meta is immutable, so it is read once);
   a directory without meta.json is a partial block and is not a block;
2. deduplicate (ShardAwareDeduplicateFilter): a block whose sources are all among another block's
   sources (more of them, or as many and a greater ULID) is dropped, and marked for deletion (GarbageCollect);
3. plan (planCompaction): for each range of -compactor.block-ranges (2 h, 12 h, 24 h) in turn, every
   aligned range holding two or more blocks that lie wholly inside it is a job, unless it overlaps a job
   already planned; a job whose range ends after the newest block and less than one range ago is dropped
   unless all its blocks are level 1 or they fill the range;
4. a job of level-1 blocks waits until every source's Last-Modified is 25 minutes old
   (-compactor.first-level-compaction-wait-period);
5. run the jobs, smallest span first, then oldest: download the sources, merge their series (replicas
   deduplicated), upload chunks, index and meta.json last, then mark each source for deletion: its own
   deletion-mark.json, then the tenant's markers/<ulid>-deletion-mark.json (BucketWithGlobalMarkers).

**The ring** (`compactor_ring.go`, `compactor.go` starting; from v5, with `kv`). The compactor registers ACTIVE
with 512 tokens under `compactor`, waits to see itself there and then works; on shutdown it goes LEAVING and
unregisters. Mimir divides tenants and jobs over this ring. Cairn runs one replica, which owns everything, so
the division is not modelled: do not start two.
"""
from __future__ import annotations

import json
import zlib
from typing import Any

from cairn import blockfmt
from cairn.components import CRASH_LOOP_BACKOFF
from cairn.media.bucket import BucketClient, BucketError, NotFound
from cairn.media.kv import ConsensusClient
from cairn.media.ring import ACTIVE, Lifecycler, RingClient, wait_instance_state
from cairn.rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable

H = 3600 * 1000
FAILURES = (BucketError, RpcError, RpcTimeout, RpcUnavailable)

DEFAULTS: dict[str, Any] = {
    'block_ranges': [2 * H, 12 * H, 24 * H],  # -compactor.block-ranges
    'compaction_interval': 3600.0,            # -compactor.compaction-interval
    'compaction_retries': 3,                  # -compactor.compaction-retries
    'retry_min_backoff': 10.0,                # compactor retryMinBackoff (not a flag)
    'retry_max_backoff': 60.0,                # compactor retryMaxBackoff (not a flag)
    'max_compaction_time': 3600.0,            # -compactor.max-compaction-time
    'first_level_wait': 1500.0,               # -compactor.first-level-compaction-wait-period
    'deletion_delay': 43200.0,                # -compactor.deletion-delay
    'cleanup_interval': 900.0,                # -compactor.cleanup-interval
    'partial_block_deletion_delay': 86400.0,  # -compactor.partial-block-deletion-delay
    'bucket_timeout': 120.0,
    'num_tokens': 512,                        # ringNumTokens (not a flag)
    'heartbeat_period': 15.0,                 # -compactor.ring.heartbeat-period
    'heartbeat_timeout': 60.0,                # -compactor.ring.heartbeat-timeout
    'auto_forget_periods': 10,                # -compactor.ring.auto-forget-unhealthy-periods
    'cpu_per_sample': 1e-6,                   # Estimate: read, merge and write one sample
    'block_bytes_per_sample': 1.5,            # Estimate, as the ingester's
}

MARK = 'deletion-mark.json'
INDEX = 'bucket-index.json.gz'
HEX = frozenset('0123456789ABCDEF')


def is_block_dir(name: str) -> bool:
    """block.IsBlockDir: the directory's name parses as a ULID (Cairn writes a ULID's 128 bits as 32 hex
    digits, which sort as Crockford's 26 characters do)."""
    return len(name) == 32 and set(name) <= HEX


class Compactor:
    def __init__(self, rt: Any, bucket: str, kv: Any = None, ring_key: str = 'compactor', **params: Any):
        unknown = sorted(set(params) - set(DEFAULTS))
        if unknown:
            raise TypeError('unknown compactor parameters: %s' % ', '.join(unknown))
        self.rt = rt
        self.p = dict(DEFAULTS, **params)
        self.bucket = BucketClient(rt, bucket, self.p['bucket_timeout'], attempts=10)  # minio-go MaxRetry
        self.rng = rt.rng('compactor')
        self.metas: dict[str, dict[str, dict]] = {}  # tenant -> ulid -> meta (the meta-sync cache)
        self.last_ulid = (0, 0)
        self.stats = {'runs': 0, 'jobs': 0, 'marked': 0, 'start_failures': 0}
        self.cleaning: set[str] = set()  # tenants with a cleanup in flight (singleflight)
        self.lifecycler: Lifecycler | None = None
        self.ring: RingClient | None = None
        if kv is None:
            self._work()
            return
        self.kv, self.ring_key = ConsensusClient(rt, kv) if isinstance(kv, str) else kv(rt), ring_key
        self.ring = RingClient(rt, self.kv, ring_key, self.p['heartbeat_timeout'], replication_factor=1)
        rt.spawn(self._main(), 'compactor')

    def _work(self) -> None:
        self.rt.spawn(self._loop(), 'compactor.loop')
        self.rt.spawn(self._cleaner(), 'compactor.cleaner')

    # -- the ring

    def running(self) -> bool:
        """It sees itself ACTIVE in the compactors' ring, or it has none."""
        if self.ring is None:
            return True
        me = self.ring.ring.desc['ingesters'].get(self.rt.name)
        return me is not None and me['state'] == ACTIVE

    async def _main(self) -> None:
        """`starting`: register, then wait to see itself ACTIVE. A failure ends the process, and Kubernetes starts it
        again after its crash-loop backoff."""
        backoff = CRASH_LOOP_BACKOFF[0]
        while True:
            self.lifecycler = Lifecycler(self.rt, self.kv, self.ring_key, self.rt.name, num_tokens=self.p['num_tokens'],
                                         heartbeat_period=self.p['heartbeat_period'],
                                         heartbeat_timeout=self.p['heartbeat_timeout'],
                                         auto_forget_periods=self.p['auto_forget_periods'])
            await self.lifecycler.registered.wait()
            if self.lifecycler.error is None:
                break
            self.stats['start_failures'] += 1
            await self.rt.sleep(backoff)
            backoff = min(2 * backoff, CRASH_LOOP_BACKOFF[1])
        if self.ring is not None:
            await wait_instance_state(self.rt, self.ring, self.rt.name, ACTIVE)
        self._work()

    async def stop(self) -> None:
        if self.lifecycler is not None:
            await self.lifecycler.stop()

    # -- the schedule

    async def _loop(self) -> None:
        interval = self.p['compaction_interval']
        await self._run()
        first = interval - self.rng.random() * interval + 1e-9
        period = interval + (2 * self.rng.random() - 1) * 0.05 * interval
        tick = self.rt.monotonic() + first
        while True:
            await self.rt.sleep(tick - self.rt.monotonic())
            await self._run()
            tick += period
            while tick <= self.rt.monotonic():
                tick += period  # a Go ticker drops the ticks a slow run missed

    async def _retrying(self, fn: Any) -> Any:
        """dskit backoff: up to compaction_retries attempts, waiting U[lo, hi) after each failure, from
        [min, 2 min) doubling to max."""
        lo, top = self.p['retry_min_backoff'], self.p['retry_max_backoff']
        hi = min(2 * lo, top)
        last: Exception | None = None
        for _ in range(self.p['compaction_retries']):
            try:
                return await fn()
            except Cancelled:
                raise
            except FAILURES as e:
                last = e
            delay = lo if lo >= hi else lo + self.rng.random() * (hi - lo)
            if hi < top:
                lo, hi = min(2 * lo, top), min(2 * hi, top)
            await self.rt.sleep(delay)
        assert last is not None
        raise last

    async def _run(self) -> None:
        self.stats['runs'] += 1
        self.rt.metric('cortex_compactor_runs_started_total', 1)
        try:
            tenants = await self._retrying(self._tenants)
        except FAILURES:
            self.rt.metric('cortex_compactor_runs_failed_total', 1, reason='error')
            return
        self.rng.shuffle(tenants)
        errors = 0
        for tenant in tenants:
            try:
                await self._retrying(lambda tenant=tenant: self._compact_tenant(tenant))
            except FAILURES:
                errors += 1
        if errors:
            self.rt.metric('cortex_compactor_runs_failed_total', 1, reason='error')
        else:
            self.rt.metric('cortex_compactor_runs_completed_total', 1)
            self.rt.metric('cortex_compactor_last_successful_run_timestamp_seconds', self.rt.wall())

    async def _tenants(self) -> list[str]:
        return [k[:-1] for k in await self.bucket.iter('') if k.endswith('/')]

    # -- one tenant

    async def _compact_tenant(self, tenant: str) -> None:
        deadline = self.rt.monotonic() + self.p['max_compaction_time']
        while True:
            metas = await self._sync(tenant)
            live, duplicates = dedupe(metas)
            for uid in duplicates:
                await self._mark(tenant, uid)
            jobs = plan(list(live.values()), self.p['block_ranges'], self.rt.wall() * 1000)
            jobs = [j for j in jobs if await self._waited(tenant, j)]
            jobs.sort(key=lambda j: (max(m['max_t'] for m in j) - min(m['min_t'] for m in j),
                                     min(m['min_t'] for m in j)))
            ran = False
            for job in jobs:
                if self.rt.monotonic() >= deadline:
                    return
                await self._merge(tenant, job)
                ran = True
            if not ran:
                return

    async def _sync(self, tenant: str) -> dict[str, dict]:
        cache = self.metas.setdefault(tenant, {})
        seen: dict[str, dict] = {}
        marked = await self._marked(tenant)  # listed before the blocks (FetchWithoutMarkedForDeletion)
        for d in await self.bucket.iter(tenant + '/'):
            if not d.endswith('/') or d.count('/') != 2:
                continue
            uid = d.split('/')[1]
            if not is_block_dir(uid) or uid in marked:
                continue
            meta = cache.get(uid)
            if meta is None:
                try:
                    meta = json.loads((await self.bucket.get(d + 'meta.json'))[0])
                except NotFound:
                    continue  # a partial block, or one deleted since the listing
                cache[uid] = meta
            seen[uid] = meta
        self.metas[tenant] = seen
        return seen

    async def _marked(self, tenant: str) -> set[str]:
        """ListBlockDeletionMarks: the ULIDs with a global deletion marker."""
        suffix = '-' + MARK
        prefix = tenant + '/markers/'
        return {k[len(prefix):-len(suffix)] for k in await self.bucket.iter(prefix) if k.endswith(suffix)}

    async def _waited(self, tenant: str, job: list[dict]) -> bool:
        """jobWaitPeriodElapsed: a level-1 job waits until each source's meta.json is old enough."""
        if min(m['level'] for m in job) > 1:
            return True
        threshold = self.rt.wall() - self.p['first_level_wait']
        for m in job:
            attrs = await self.bucket.attributes('%s/%s/meta.json' % (tenant, m['ulid']))
            if attrs is None or attrs['last_modified'] > threshold:
                return False
        return True

    async def _merge(self, tenant: str, job: list[dict]) -> None:
        merged: dict[str, list] = {}
        read = 0
        for m in sorted(job, key=lambda m: m['ulid']):
            raw = (await self.bucket.get('%s/%s/chunks/000001' % (tenant, m['ulid'])))[0]
            read += len(raw)
            for labels, n, ts in blockfmt.read_chunks(raw):
                key = json.dumps(labels, separators=(',', ':'))
                entry = merged.setdefault(key, [labels, n, set()])
                entry[2].update(ts)
        self.rt.retain(read)
        try:
            series = [[labels, n, sorted(ts)] for labels, n, ts in (merged[k] for k in sorted(merged))]
            samples = sum(n * len(ts) for _, n, ts in series)  # integer sum
            processed = sum(m['samples'] for m in job)  # integer sum
            await self.rt.compute(self.p['cpu_per_sample'] * processed)
            uid = self._ulid()
            meta = {'ulid': uid, 'tenant': tenant, 'min_t': min(m['min_t'] for m in job),
                    'max_t': max(m['max_t'] for m in job), 'level': max(m['level'] for m in job) + 1,
                    'sources': sorted({s for m in job for s in m['sources']}), 'series': len(series),
                    'samples': samples, 'bytes': int(samples * self.p['block_bytes_per_sample']),
                    'created': int(self.rt.wall() * 1000)}
            d = '%s/%s/' % (tenant, uid)
            index, chunks = blockfmt.write(series)
            await self.bucket.put(d + 'chunks/000001', chunks)
            await self.bucket.put(d + 'index', index)
            await self.bucket.put(d + 'meta.json', json.dumps(meta, sort_keys=True).encode())
        finally:
            self.rt.release(read)
        self.metas[tenant][uid] = meta
        self.stats['jobs'] += 1
        for m in job:
            await self._mark(tenant, m['ulid'])

    async def _mark(self, tenant: str, uid: str, reason: str = 'compaction') -> None:
        """block.MarkForDeletion through BucketWithGlobalMarkers: nothing if the block is already marked."""
        own = '%s/%s/%s' % (tenant, uid, MARK)
        if await self.bucket.head(own) is not None:
            return
        body = json.dumps({'id': uid, 'deletion_time': int(self.rt.wall()), 'version': 1}, sort_keys=True).encode()
        await self.bucket.put(own, body)
        await self.bucket.put('%s/markers/%s-%s' % (tenant, uid, MARK), body)
        self.stats['marked'] += 1
        self.rt.metric('cortex_compactor_blocks_marked_for_deletion_total', 1, reason=reason)

    # -- the blocks cleaner (BlocksCleaner: a timer service in the compactor process)

    async def _cleaner(self) -> None:
        """A cleanup at start, awaited; then one every cleanup_interval, each in its own task, a tenant
        skipped while its previous cleanup is still running."""
        await self._cleanup()
        tick = self.rt.monotonic()
        while True:
            tick += self.p['cleanup_interval']
            await self.rt.sleep(tick - self.rt.monotonic())
            self.rt.spawn(self._cleanup(), 'compactor.cleanup')

    async def _cleanup(self) -> None:
        self.rt.metric('cortex_compactor_block_cleanup_started_total', 1)
        try:
            tenants = await self._tenants()
        except FAILURES:
            self.rt.metric('cortex_compactor_block_cleanup_failed_total', 1)
            return
        failed = False
        for tenant in tenants:
            if tenant in self.cleaning:
                continue
            self.cleaning.add(tenant)
            try:
                await self._clean_tenant(tenant)
            except FAILURES:
                failed = True
            finally:
                self.cleaning.discard(tenant)
        if failed:
            self.rt.metric('cortex_compactor_block_cleanup_failed_total', 1)
        else:
            self.rt.metric('cortex_compactor_block_cleanup_completed_total', 1)
            self.rt.metric('cortex_compactor_block_cleanup_last_successful_run_timestamp_seconds', self.rt.wall())

    async def _clean_tenant(self, tenant: str) -> None:
        """cleanUser: read the index, update it, delete what is due, then write it (or, empty, remove it)."""
        old = await self._read_index(tenant)
        marks, partials = await self._index_marks(tenant, old)  # marks before blocks (updater.go)
        blocks, block_partials = await self._index_blocks(tenant, old)
        for uid, err in partials.items():
            block_partials.setdefault(uid, err)
        partials = block_partials
        idx = {'version': 2, 'blocks': blocks, 'block_deletion_marks': marks, 'updated_at': int(self.rt.wall())}
        now = self.rt.wall()
        for mark in list(idx['block_deletion_marks']):
            if now - mark['deletion_time'] <= self.p['deletion_delay']:
                continue
            if await self._delete_block(tenant, mark['block_id']):
                remove(idx, mark['block_id'])
        await self._clean_partials(tenant, partials, idx)
        if not idx['blocks']:
            await self.bucket.delete('%s/%s' % (tenant, INDEX))
            for key in await self.bucket.list_all(tenant + '/markers/'):
                await self.bucket.delete(key)
            return
        body = zlib.compress(json.dumps(idx, separators=(',', ':')).encode())
        await self.bucket.put('%s/%s' % (tenant, INDEX), body)
        self.rt.metric('cortex_bucket_blocks_count', len(idx['blocks']), user=tenant)
        self.rt.metric('cortex_bucket_blocks_marked_for_deletion_count', len(idx['block_deletion_marks']), user=tenant)
        self.rt.metric('cortex_bucket_blocks_partials_count', len(partials), user=tenant)
        self.rt.metric('cortex_bucket_index_last_successful_update_timestamp_seconds', idx['updated_at'], user=tenant)

    async def _read_index(self, tenant: str) -> dict | None:
        """ReadIndex: a missing or corrupted index means starting from nothing."""
        try:
            raw = (await self.bucket.get('%s/%s' % (tenant, INDEX)))[0]
        except NotFound:
            return None
        try:
            idx = json.loads(zlib.decompress(raw))
        except (zlib.error, ValueError):
            return None
        return idx if idx.get('version') == 2 else None

    async def _index_marks(self, tenant: str, old: dict | None) -> tuple[list[dict], dict[str, str]]:
        """updateBlockDeletionMarks: known marks are copied, new ones read from the block's own mark."""
        discovered = await self._marked(tenant)
        out = [m for m in (old or {}).get('block_deletion_marks', []) if m['block_id'] in discovered]
        partials: dict[str, str] = {}
        for uid in sorted(discovered - {m['block_id'] for m in out}):
            try:
                mark = json.loads((await self.bucket.get('%s/%s/%s' % (tenant, uid, MARK)))[0])
            except NotFound:
                if not await self.bucket.iter('%s/%s/' % (tenant, uid)):
                    await self._delete_mark(tenant, uid)  # the block is gone: drop its stray global marker
                else:
                    partials[uid] = 'deletion-mark-not-found'
                continue
            except ValueError:
                continue  # corrupted: skipped
            out.append({'block_id': uid, 'deletion_time': int(mark['deletion_time'])})
        return out, partials

    async def _index_blocks(self, tenant: str, old: dict | None) -> tuple[list[dict], dict[str, str]]:
        """updateBlocks: blocks are immutable, so known ones are copied; a new one is read from its meta.json,
        and its uploaded_at is meta.json's Last-Modified; without meta.json it is a partial block."""
        discovered = {d.split('/')[1] for d in await self.bucket.iter(tenant + '/')
                      if d.endswith('/') and is_block_dir(d.split('/')[1])}
        out = [b for b in (old or {}).get('blocks', []) if b['block_id'] in discovered]
        partials: dict[str, str] = {}
        for uid in sorted(discovered - {b['block_id'] for b in out}):
            key = '%s/%s/meta.json' % (tenant, uid)
            try:
                meta = json.loads((await self.bucket.get(key))[0])
            except NotFound:
                partials[uid] = 'meta-not-found'
                continue
            except ValueError:
                partials[uid] = 'meta-corrupted'
                continue
            attrs = await self.bucket.attributes(key)
            if attrs is None:
                partials[uid] = 'meta-not-found'  # deleted between the read and the attributes call
                continue
            out.append({'block_id': uid, 'min_time': meta['min_t'], 'max_time': meta['max_t'],
                        'uploaded_at': int(attrs['last_modified']), 'compaction_level': meta['level']})
        return out, partials

    async def _clean_partials(self, tenant: str, partials: dict[str, str], idx: dict) -> None:
        """cleanUserPartialBlocks: a partial block with a mark is deleted now; one without is marked once
        every object in it is older than partial_block_deletion_delay."""
        unmarked = []
        for uid in sorted(u for u, err in partials.items() if err in ('meta-not-found', 'deletion-mark-not-found')):
            if await self.bucket.head('%s/%s/%s' % (tenant, uid, MARK)) is None:
                unmarked.append(uid)
            elif await self._delete_block(tenant, uid):
                remove(idx, uid)
        delay = self.p['partial_block_deletion_delay']
        if delay <= 0:
            return
        cutoff = self.rt.wall() - delay
        for uid in unmarked:
            newest = None
            for key in await self.bucket.list_all('%s/%s/' % (tenant, uid)):
                attrs = await self.bucket.attributes(key)
                if attrs is None:
                    continue
                if attrs['last_modified'] > cutoff:
                    newest = None
                    break
                newest = max(newest or 0.0, attrs['last_modified'])
            if newest is not None:
                await self._mark(tenant, uid, reason='partial')

    async def _delete_block(self, tenant: str, uid: str) -> bool:
        """block.Delete: meta.json first, then the rest of the block, its deletion mark last (and with it,
        through BucketWithGlobalMarkers, the global marker)."""
        d = '%s/%s/' % (tenant, uid)
        try:
            if await self.bucket.head(d + 'meta.json') is not None:
                await self.bucket.delete(d + 'meta.json')
            await self._delete_dir(d, keep=(d + 'meta.json', d + MARK))
            if await self.bucket.head(d + MARK) is not None:
                await self._delete_mark(tenant, uid)
        except FAILURES:
            self.rt.metric('cortex_compactor_block_cleanup_failures_total', 1)
            return False
        self.rt.metric('cortex_compactor_blocks_cleaned_total', 1)
        return True

    async def _delete_dir(self, d: str, keep: tuple[str, ...]) -> None:
        """deleteDirRec: one level at a time, in listing order."""
        for name in await self.bucket.iter(d):
            if name.endswith('/'):
                await self._delete_dir(name, keep)
            elif name not in keep:
                await self.bucket.delete(name)

    async def _delete_mark(self, tenant: str, uid: str) -> None:
        await self.bucket.delete('%s/%s/%s' % (tenant, uid, MARK))
        await self.bucket.delete('%s/markers/%s-%s' % (tenant, uid, MARK))

    def _ulid(self) -> str:
        ms, rand = int(self.rt.wall() * 1000), self.rng.getrandbits(80)
        if ms <= self.last_ulid[0]:
            ms, rand = self.last_ulid[0], self.last_ulid[1] + 1  # monotonic within a millisecond
        self.last_ulid = (ms, rand)
        return '%012X%020X' % (ms, rand)


def remove(idx: dict, uid: str) -> None:
    """Index.RemoveBlock: block `uid` and its mark leave the bucket index `idx`."""
    idx['blocks'] = [b for b in idx['blocks'] if b['block_id'] != uid]
    idx['block_deletion_marks'] = [m for m in idx['block_deletion_marks'] if m['block_id'] != uid]


def dedupe(metas: dict[str, dict]) -> tuple[dict[str, dict], list[str]]:
    """ShardAwareDeduplicateFilter without shards, over `metas` (block id -> meta): a block is a duplicate when another
    block's sources include all of its own and that block has more sources, or as many and a greater ULID. Returns the
    kept metas and the duplicate ids."""
    order = sorted(metas.values(), key=lambda m: (len(set(m['sources'])), m['ulid']))
    sources = {m['ulid']: set(m['sources']) for m in order}
    duplicates = []
    for i, m in enumerate(order):
        if any(sources[m['ulid']] <= sources[o['ulid']] for o in order[i + 1:]):
            duplicates.append(m['ulid'])
    return {u: metas[u] for u in metas if u not in duplicates}, sorted(duplicates)


def range_start(min_t: int, tr: int) -> int:
    """The start of the time range of length `tr` that holds `min_t`, both in milliseconds."""
    return tr * (min_t // tr)  # floor division: TSDB's alignment for negative times too


def plan(metas: list[dict], ranges: list[int], now_ms: float) -> list[list[dict]]:
    """planCompaction for one group (merge stage only), over its `metas` and the block `ranges` in milliseconds, at
    `now_ms`: the jobs, each a list of metas."""
    blocks = sorted(metas, key=lambda m: (m['min_t'], m['ulid']))
    jobs: list[tuple[int, int, list[dict]]] = []
    for tr in ranges:
        for start, end, group in _by_range(blocks, tr):
            if len(group) < 2:
                continue
            if any(start < e and s < end for s, e, _ in jobs):
                continue  # conflicts with a job planned for a smaller range
            jobs.append((start, end, group))
    newest = max((m['max_t'] for m in blocks), default=0)
    kept = []
    for start, end, group in jobs:
        level1 = max(m['level'] for m in group) == 1
        full = max(m['max_t'] for m in group) - min(m['min_t'] for m in group) == end - start
        if end <= newest or end + (end - start) <= now_ms or level1 or full:
            kept.append(group)
    return kept


def _by_range(blocks: list[dict], tr: int) -> list[tuple[int, int, list[dict]]]:
    """groupBlocksByRange: blocks sorted by min time; a block spanning beyond its aligned range is skipped."""
    out = []
    i = 0
    while i < len(blocks):
        start = range_start(blocks[i]['min_t'], tr)
        end = start + tr
        if blocks[i]['max_t'] > end:
            i += 1
            continue
        group = []
        while i < len(blocks) and blocks[i]['min_t'] < end:
            if blocks[i]['max_t'] <= end:
                group.append(blocks[i])
            i += 1
        if group:
            out.append((start, end, group))
    return out
