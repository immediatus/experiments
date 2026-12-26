"""The store-gateway: Mimir 3.2.7's pkg/storegateway, with its ring on the consensus store and no
dynamic replication.

**Ring** (`gateway_ring.go`, dskit). It registers JOINING with 512 tokens (keeping its tokens if its entry
survived), heartbeats every 15 s, forgets instances 10 heartbeat timeouts (10 min) silent, and on shutdown
goes LEAVING and unregisters. The ring uses dskit's ignore-unhealthy strategy: a block's owners are the
next RF = 3 distinct instances clockwise from HashBlockID (FNV-1 over the ULID's 16 bytes), unhealthy ones
dropped, an error only when none is left. Operations: BlocksOwnerSync (JOINING, ACTIVE, LEAVING),
BlocksOwnerRead (ACTIVE), BlocksRead (ACTIVE; a JOINING owner extends the set by one).

**Start** (`gateway.go` starting): register, wait until the ring shows this instance JOINING, run the
initial sync, switch to ACTIVE, wait to see it. A failed registration, or a failed initial sync, fails the
process's start: it unregisters and is started again after Kubernetes' crash-loop backoff (10 s doubling
to 5 min).

**Sync** (`running`, `bucket_stores.go`, `bucket.go` syncBlocks, `sharding_strategy.go`,
`metadata_fetcher_filters.go`, `bucket_index_metadata.go`). Every 15 min +-20% (drawn once), and when
the ring's healthy BlocksOwnerSync members change (checked every 5 s +-20%). A sync fails at once if
this instance is not healthy in its own ring. Per tenant it reads the bucket index (missing or corrupted:
no blocks), then keeps a block when
- this instance is among the block's BlocksOwnerSync owners; a block it loaded but no longer owns is
  kept until some ACTIVE owner exists (BlocksOwnerRead); if the ring cannot answer, loaded blocks stay
  and new ones wait;
- its minimum time is before now - 10 h (`-blocks-storage.bucket-store.ignore-blocks-within`);
- it has no deletion mark older than 1 h (`-...ignore-deletion-marks-delay`).
With `overrides`, a tenant's `store_gateway_tenant_shard_size` above 0 limits it to its shuffle shard of the
ring: a gateway outside the shard keeps no store for the tenant, and the owners above are looked up in the shard.
Both are read at each sync, so a new size waits for the next one. Without overrides the size is 0, the whole ring.
New blocks are loaded: the index-header is built on disk from the index's attributes and four ranges of
it, the header, the table of contents, the symbols and the postings offset table (`indexheader`
WriteBinary). Blocks not kept are dropped.

**Series** (`bucket_index_reader.go`, `bucket_chunk_reader.go`, `series_refs.go`, `partitioner.go`). A
request names blocks; the store-gateway reads those it has loaded and that overlap the range, and reports
them as queried. A block's index-header is read into memory on its first query (lazy loading, on by
default) and unloaded after 1 h unused, checked every 6 min. For each block it reads, by range:
- the postings list of every matcher's label pair (all postings with no matcher), and intersects them;
- each selected series entry as `[ref, ref + 17 KiB)`, refetched at its full length if longer;
- each chunk overlapping the range, up to the next chunk's offset (capped at 16,000 bytes per series) or
  16,000 per series for a series' last chunk, refetched if longer.
Ranges of one kind closer than 512 KiB (`-blocks-storage.bucket-store.partitioner-max-gap-bytes`) are
merged into one request, and a block's requests of one kind run concurrently. A block whose objects
are gone from the bucket fails the request.
"""
from __future__ import annotations

import json
import zlib
from typing import Any

from tally import blockfmt
from tally.components.indexcache import IndexCache, block_ttl, matchers_key
from tally.media.bucket import BucketClient, BucketError, NotFound
from tally.media.bucketcache import SUBRANGE_SIZE, CachingBucket, CachingBucketConfig, configure_metadata, is_chunk_file
from tally.media.cache import CacheClient, LRUCache
from tally.media.kv import ConsensusClient
from tally.media.ring import (
    ACTIVE,
    IGNORE_UNHEALTHY,
    JOINING,
    LEAVING,
    EmptyRing,
    Lifecycler,
    Op,
    RingClient,
    TooFewReplicas,
)
from tally.media.sync import Ticker
from tally.rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable
from tally.series import HttpError

BLOCKS_OWNER_SYNC = Op((JOINING, ACTIVE, LEAVING), lambda s: False)
BLOCKS_OWNER_READ = Op((ACTIVE,), lambda s: False)
BLOCKS_READ = Op((ACTIVE,), lambda s: s == JOINING)

DEFAULTS: dict[str, Any] = {
    'sync_interval': 900.0,                  # -blocks-storage.bucket-store.sync-interval
    'ring_check_period': 5.0,                # RingCheckPeriod (not a flag)
    'ignore_deletion_marks_delay': 3600.0,   # -blocks-storage.bucket-store.ignore-deletion-marks-delay
    'ignore_blocks_within': 36000.0,         # -blocks-storage.bucket-store.ignore-blocks-within
    'num_tokens': 512,                       # -store-gateway.sharding-ring.num-tokens
    'replication_factor': 3,                 # -store-gateway.sharding-ring.replication-factor
    'heartbeat_period': 15.0,                # -store-gateway.sharding-ring.heartbeat-period
    'heartbeat_timeout': 60.0,               # -store-gateway.sharding-ring.heartbeat-timeout
    'auto_forget_periods': 10,               # -store-gateway.sharding-ring.auto-forget-unhealthy-periods
    'lazy_loading_idle_timeout': 3600.0,     # -blocks-storage.bucket-store.index-header.lazy-loading-idle-timeout
    'bucket_timeout': 120.0,
    'partitioner_max_gap_bytes': 512 * 1024,  # -blocks-storage.bucket-store.partitioner-max-gap-bytes
    'cpu_per_sample': 1e-7,                  # Estimate: decode and send one sample
    'max_fetched_chunks_per_query': 2_000_000,  # -querier.max-fetched-chunks-per-query, per Series() call
    # v4's caches, each a list of memcached servers or None (off, Mimir's default)
    'index_cache': None,                     # -blocks-storage.bucket-store.index-cache.memcached.addresses
    'metadata_cache': None,                  # -blocks-storage.bucket-store.metadata-cache.memcached.addresses
    'chunks_cache': None,                    # -blocks-storage.bucket-store.chunks-cache.memcached.addresses
    'index_cache_client': {'timeout': 0.75, 'max_item_size': 5 * 1024 * 1024},   # jsonnet
    'chunks_cache_client': {'timeout': 0.75, 'max_item_size': 1024 * 1024},      # jsonnet
    'metadata_cache_client': {'timeout': 0.2, 'max_item_size': 1024 * 1024},     # jsonnet; dskit's timeout
    'chunks_attributes_in_memory_max_items': 50000,  # -...chunks-cache.attributes-in-memory-max-items
    'chunks_attributes_ttl': 168 * 3600.0,   # -blocks-storage.bucket-store.chunks-cache.attributes-ttl
    'chunks_subrange_ttl': 24 * 3600.0,      # -blocks-storage.bucket-store.chunks-cache.subrange-ttl
    'chunks_max_get_range_requests': 3,      # -blocks-storage.bucket-store.chunks-cache.max-get-range-requests
    'series_fetch_preference': 0.75,         # -blocks-storage.bucket-store.series-fetch-preference
}
EST_SERIES_P99 = 512        # tsdb.EstimatedSeriesP99Size
BYTES_PER_POSTING = 4       # tsdb.BytesPerPostingInAPostingList
S3_ATTEMPTS = 10  # minio-go's MaxRetry
CRASH_LOOP_BACKOFF = (10.0, 300.0)
FAILURES = (BucketError, RpcError, RpcTimeout, RpcUnavailable)


class Unhealthy(Exception):
    """errStoreGatewayUnhealthy: this instance is not healthy in its own ring, so it cannot tell what it owns."""


def hash_block_id(uid: str) -> int:
    """HashBlockID: mimirpb's 32-bit FNV-1 (multiply, then xor) over the ULID's 16 bytes."""
    h = 2166136261
    for b in bytes.fromhex(uid):
        h = (h * 16777619) % 2 ** 32 ^ b
    return h


def tenant_ring(ring: RingClient, overrides: Any, tenant: str) -> Any:
    """GetShuffleShardingSubring, shared by the store-gateway and the querier: the tenant's part of the ring."""
    size = 0 if overrides is None else overrides.get(tenant, 'store_gateway_tenant_shard_size')
    return ring.shuffle_shard(tenant, size) if size > 0 else ring.ring


class _Block:
    __slots__ = ('meta', 'table', 'size', 'header', 'used_at', 'expanding')

    def __init__(self, meta: dict, table: dict, size: int):
        self.meta = meta
        self.table = table  # the index-header on disk: label pair -> (offset, length) of its postings
        self.size = size    # bytes of the index-header, held in memory while it is loaded
        self.header = 0.0   # bytes of the index-header in memory; 0 when not loaded
        self.used_at = 0.0
        self.expanding: dict[str, Any] = {}  # expandedPostingsPromises: matchers key -> the lookup in flight


def partition(ranges: list[tuple[int, int]], gap: int) -> list[tuple[int, int, list[int]]]:
    """Mimir's gapBasedPartitioner over ranges sorted by start: (start, end, indices of the ranges)."""
    parts: list[tuple[int, int, list[int]]] = []
    for i, (start, end) in enumerate(ranges):
        if parts and parts[-1][1] + gap >= start:
            s, e, members = parts[-1]
            parts[-1] = (s, max(e, end), members + [i])
        else:
            parts.append((start, end, [i]))
    return parts


class StoreGateway:
    def __init__(self, rt: Any, kv: Any, bucket: str, ring_key: str = 'store-gateway',
                 instance_id: str | None = None, overrides: Any = None, **params: Any):
        unknown = sorted(set(params) - set(DEFAULTS))
        if unknown:
            raise TypeError('unknown store-gateway parameters: %s' % ', '.join(unknown))
        self.rt, self.p, self.overrides = rt, dict(DEFAULTS, **params), overrides
        self.id, self.addr, self.ring_key = instance_id or rt.name, rt.name, ring_key
        self.kv = ConsensusClient(rt, kv) if isinstance(kv, str) else kv(rt)
        self.ring = RingClient(rt, self.kv, ring_key, self.p['heartbeat_timeout'],
                               replication_factor=self.p['replication_factor'], strategy=IGNORE_UNHEALTHY)
        self.bucket = self._caching_bucket(BucketClient(rt, bucket, self.p['bucket_timeout'], attempts=S3_ATTEMPTS))
        self.index_cache = (IndexCache(rt, CacheClient(rt, self.p['index_cache'], **self.p['index_cache_client']))
                            if self.p['index_cache'] else None)
        self.rng = rt.rng('store-gateway')
        self.lifecycler: Lifecycler | None = None
        self.stores: dict[str, dict[str, _Block]] = {}
        self.stats = {'syncs': 0, 'sync_failures': 0, 'loads': 0, 'drops': 0, 'start_failures': 0}
        rt.serve('store_series', self.store_series)
        rt.spawn(self._main(), 'store-gateway')
        rt.spawn(self._unload_idle(), 'store-gateway.idle')

    def _caching_bucket(self, raw: BucketClient) -> Any:
        """`NewStoreCachingBucket`: the metadata configs if the metadata cache is on, and chunks GetRange
        if the chunks cache is on, with the chunks' attributes in the metadata cache (else the chunks
        cache) behind the in-process LRU. With neither, the plain bucket client."""
        p = self.p
        if not p['metadata_cache'] and not p['chunks_cache']:
            return raw
        cfg = CachingBucketConfig()
        metadata = CacheClient(self.rt, p['metadata_cache'], **p['metadata_cache_client']) if p['metadata_cache'] else None
        if metadata is not None:
            configure_metadata(cfg, metadata)
        if p['chunks_cache']:
            chunks = CacheClient(self.rt, p['chunks_cache'], **p['chunks_cache_client'])
            attrs: Any = metadata or chunks
            if p['chunks_attributes_in_memory_max_items'] > 0:
                attrs = LRUCache(self.rt, attrs, p['chunks_attributes_in_memory_max_items'], p['chunks_attributes_ttl'])
            cfg.cache_get_range('chunks', chunks, is_chunk_file, SUBRANGE_SIZE, attrs, p['chunks_attributes_ttl'],
                                p['chunks_subrange_ttl'], p['chunks_max_get_range_requests'])
        return CachingBucket(self.rt, raw, '', cfg)

    def loaded(self, tenant: str) -> list[str]:
        return sorted(self.stores.get(tenant, {}))

    async def stop(self) -> None:
        if self.lifecycler is not None:
            await self.lifecycler.stop()

    # -- lifecycle

    async def _main(self) -> None:
        backoff = CRASH_LOOP_BACKOFF[0]
        while True:
            self.lifecycler = Lifecycler(
                self.rt, self.kv, self.ring_key, self.id, num_tokens=self.p['num_tokens'],
                heartbeat_period=self.p['heartbeat_period'], heartbeat_timeout=self.p['heartbeat_timeout'],
                register_state=JOINING, auto_forget_periods=self.p['auto_forget_periods'])
            await self.lifecycler.registered.wait()
            if self.lifecycler.error is None:
                await self._wait_state(JOINING)
                if await self._sync('initial'):
                    break
                await self.lifecycler.stop()
            self.stats['start_failures'] += 1  # `starting` failed: the container exits and is started again
            await self.rt.sleep(backoff)
            backoff = min(2 * backoff, CRASH_LOOP_BACKOFF[1])
        await self.lifecycler.change_state(ACTIVE)
        await self._wait_state(ACTIVE)
        await self._run()

    async def _wait_state(self, state: str) -> None:
        """ring.WaitInstanceState: poll the ring client, backing off from 100 ms to 1 s."""
        wait = 0.1
        while True:
            inst = self.ring.ring.desc['ingesters'].get(self.id)
            if inst is not None and inst['state'] == state:
                return
            await self.rt.sleep(wait)
            wait = min(2 * wait, 1.0)

    def _jittered(self, d: float) -> float:
        """util.DurationWithJitter(d, 0.2): d + U[-0.2 d, 0.2 d)."""
        return d + (2 * self.rng.random() - 1) * 0.2 * d

    async def _run(self) -> None:
        """`running`: a select over two Go tickers, each holding at most one missed tick."""
        sync_period = self._jittered(self.p['sync_interval'])
        ring_period = self._jittered(self.p['ring_check_period'])
        last = self._healthy_members()
        now = self.rt.monotonic()
        sync_ticker, ring_ticker = Ticker(self.rt, sync_period, now + sync_period), Ticker(self.rt, ring_period, now + ring_period)
        while True:
            if sync_ticker.next <= ring_ticker.next:
                await sync_ticker.wait()
                await self._sync('periodic')
                continue
            await ring_ticker.wait()
            current = self._healthy_members()
            if current != last:
                last = current
                await self._sync('ring-change')

    def _healthy_members(self) -> list:
        """GetAllHealthy(BlocksOwnerSync), compared as HasReplicationSetChanged does: all but the timestamp."""
        ring = self.ring.ring
        out = []
        for name in ring.names():
            inst = ring.instance(name)
            if ring.healthy(inst, BLOCKS_OWNER_SYNC):
                out.append((name, inst['addr'], inst.get('zone', ''), inst['state'], tuple(inst['tokens']),
                            inst.get('registered_timestamp')))
        return out

    # -- sync

    async def _sync(self, reason: str) -> bool:
        self.stats['syncs'] += 1
        self.rt.metric('cortex_storegateway_bucket_sync_total', 1, reason=reason)
        try:
            await self._sync_all()
        except Cancelled:
            raise
        except (Unhealthy, *FAILURES):
            self.stats['sync_failures'] += 1
            return False
        self.rt.metric('cortex_bucket_stores_blocks_last_successful_sync_timestamp_seconds', self.rt.wall())
        return True

    async def _sync_all(self) -> None:
        tenants = [k[:-1] for k in await self.bucket.iter('') if k.endswith('/')]
        if not any(i[1] == self.addr for i in self._healthy_members()):
            raise Unhealthy('store-gateway is not healthy in the ring')
        if self.overrides is not None:  # FilterUsers
            tenants = [t for t in tenants if any(i['addr'] == self.addr for i in self._tenant_ring(t).desc['ingesters'].values())]
        failed: Exception | None = None
        for tenant in tenants:
            try:
                await self._sync_tenant(tenant)
            except Cancelled:
                raise
            except FAILURES as e:
                failed = e
        for tenant in sorted(set(self.stores) - set(tenants)):  # no longer in the bucket, or in this gateway's shards
            for uid in list(self.stores[tenant]):
                self._drop(tenant, uid)
            del self.stores[tenant]
        if failed is not None:
            raise failed

    def _tenant_ring(self, tenant: str) -> Any:
        return tenant_ring(self.ring, self.overrides, tenant)

    async def _sync_tenant(self, tenant: str) -> None:
        idx = await self._read_index(tenant)
        store = self.stores.setdefault(tenant, {})
        metas = {b['block_id']: b for b in idx['blocks']} if idx else {}
        self._filter_owned(tenant, metas, store)
        limit = (self.rt.wall() - self.p['ignore_blocks_within']) * 1000
        if self.p['ignore_blocks_within'] > 0:
            for uid in [u for u, b in metas.items() if b['min_time'] >= limit]:
                del metas[uid]
        for mark in (idx or {}).get('block_deletion_marks', []):
            if mark['block_id'] in metas and self.rt.wall() - mark['deletion_time'] > self.p['ignore_deletion_marks_delay']:
                del metas[mark['block_id']]
        for uid in sorted(metas):
            if uid not in store:
                await self._load(tenant, uid, metas[uid])
        for uid in [u for u in store if u not in metas]:
            self._drop(tenant, uid)
        self.rt.metric('cortex_bucket_store_blocks_loaded', len(store), user=tenant)

    async def _read_index(self, tenant: str) -> dict | None:
        try:
            raw = (await self.bucket.get('%s/bucket-index.json.gz' % tenant))[0]
        except NotFound:
            return None  # the tenant's first blocks are newer than its index
        try:
            return json.loads(zlib.decompress(raw))
        except (zlib.error, ValueError):
            return None  # corrupted: as if there were none; the querier fails the query instead

    def _filter_owned(self, tenant: str, metas: dict[str, dict], store: dict[str, _Block]) -> None:
        """ShuffleShardingStrategy.FilterBlocks: this instance's health in the whole ring, the owners in the tenant's."""
        ring = self._tenant_ring(tenant)
        if not any(i[1] == self.addr for i in self._healthy_members()):
            for uid in [u for u in metas if u not in store]:
                del metas[uid]
            return
        for uid in list(metas):
            key = hash_block_id(uid)
            try:
                owners = ring.get(key, BLOCKS_OWNER_SYNC).instances
            except (TooFewReplicas, EmptyRing):
                if uid not in store:
                    del metas[uid]
                continue
            if any(i['addr'] == self.addr for i in owners):
                continue
            if uid in store:
                try:
                    ring.get(key, BLOCKS_OWNER_READ)
                except (TooFewReplicas, EmptyRing):
                    continue  # no ACTIVE owner can serve it yet: keep it
            del metas[uid]

    async def _load(self, tenant: str, uid: str, entry: dict) -> None:
        self.rt.metric('cortex_bucket_store_block_loads_total', 1)
        key = '%s/%s/index' % (tenant, uid)
        try:
            attrs = await self.bucket.attributes(key)
            if attrs is None:
                raise NotFound(key)
            size = attrs['size']
            if await self.bucket.get_range(key, 0, blockfmt.HEADER_LEN) != blockfmt.HEADER:
                raise ValueError('%s: not an index' % key)
            toc = blockfmt.toc(await self.bucket.get_range(key, size - blockfmt.TOC_LEN, blockfmt.TOC_LEN))
            symbols = await self.bucket.get_range(key, toc['symbols'], toc['series'] - toc['symbols'])
            tail = await self.bucket.get_range(key, toc['postings_table'], size - toc['postings_table'])
            table = blockfmt.postings_table(tail[:-blockfmt.TOC_LEN])
        except Cancelled:
            raise
        except (*FAILURES, ValueError):
            self.rt.metric('cortex_bucket_store_block_load_failures_total', 1)
            return
        self.stores[tenant][uid] = _Block(entry, table, len(symbols) + len(tail))
        self.stats['loads'] += 1

    def _drop(self, tenant: str, uid: str) -> None:
        block = self.stores[tenant].pop(uid)
        if block.header:
            self.rt.release(block.header)
        self.stats['drops'] += 1
        self.rt.metric('cortex_bucket_store_block_drops_total', 1)

    async def _unload_idle(self) -> None:
        """The index-header reader pool: every idle timeout / 10, unload headers unused for the idle timeout."""
        idle = self.p['lazy_loading_idle_timeout']
        if idle <= 0:
            return
        while True:
            await self.rt.sleep(idle / 10)
            cutoff = self.rt.monotonic() - idle
            for tenant in sorted(self.stores):
                for uid in sorted(self.stores[tenant]):
                    block = self.stores[tenant][uid]
                    if block.header and block.used_at < cutoff:
                        self.rt.release(block.header)
                        block.header = 0.0
                        self.rt.metric('cortex_bucket_store_indexheader_lazy_unload_total', 1)

    # -- reads

    async def store_series(self, caller: str, p: dict) -> dict:
        """The Series call: for each requested block of the tenant that overlaps the range, load its index header
        lazily, read the matching series' chunks under the call's chunk limit and merge the samples in range.
        Returns the series, the blocks queried and the chunks read."""
        tenant, matchers, start, end = p['tenant'], p.get('matchers') or {}, p['start'], p['end']
        store = self.stores.get(tenant, {})
        queried, merged = [], {}
        budget = {'chunks': 0}  # the chunks limiter of this Series() call
        for uid in sorted(set(p['blocks'])):
            block = store.get(uid)
            if block is None or not (block.meta['min_time'] <= end and start < block.meta['max_time']):
                continue
            queried.append(uid)
            if not block.header:
                block.header = float(block.size)
                self.rt.retain(block.header)
                self.rt.metric('cortex_bucket_store_indexheader_lazy_load_total', 1)
            block.used_at = self.rt.monotonic()
            read = 0
            for entry, records in await self._block_series(tenant, uid, block, matchers, start, end, budget):
                key = json.dumps(entry['labels'], separators=(',', ':'))
                acc = merged.setdefault(key, [entry['labels'], entry['n'], set()])
                for record in records:
                    read += entry['n'] * len(record['ts'])
                    acc[2].update(t for t in record['ts'] if start <= t <= end)
            await self.rt.compute(self.p['cpu_per_sample'] * read)
        series = [[labels, n, sorted(ts)] for labels, n, ts in (merged[k] for k in sorted(merged)) if ts]
        return {'series': series, 'queried': queried, 'chunks': budget['chunks']}

    async def _block_series(self, tenant: str, uid: str, block: _Block, matchers: dict, start: int,
                            end: int, budget: dict | None = None) -> list[tuple[dict, list[dict]]]:
        """The series a block's postings select, each with its chunk records overlapping [start, end]."""
        refs, pending = await self._expanded_postings(tenant, uid, block, matchers)
        if not refs:
            return []
        entries = [e for e in await self._series(tenant, uid, block, refs)
                   if all(dict(e['labels']).get(k) == v for k, v in pending.items())]
        wanted: list[tuple[int, int, int]] = []  # chunk range and the entry it belongs to
        for e, entry in enumerate(entries):
            for k, (_, mint, maxt) in enumerate(entry['chunks']):
                if mint <= end and maxt >= start:
                    at, length = blockfmt.chunk_range(entry, k)
                    wanted.append((at, at + length, e))
        if budget is not None:  # reserved once the series are known, before any chunk is read
            budget['chunks'] += sum(entries[e]['n'] for _, _, e in wanted)  # integer sum
            limit = self.p['max_fetched_chunks_per_query']
            if limit and budget['chunks'] > limit:
                raise HttpError(422, 'the query exceeded the maximum number of chunks (limit: %d chunks)' % limit)
        wanted.sort()
        chunks = '%s/%s/chunks/000001' % (tenant, uid)
        records = await self._records(chunks, [(s, e) for s, e, _ in wanted], blockfmt.chunk)
        out: list[tuple[dict, list[dict]]] = [(entry, []) for entry in entries]
        for (_, _, e), record in zip(wanted, records):
            out[e][1].append(record)
        return out

    async def _expanded_postings(self, tenant: str, uid: str, block: _Block, matchers: dict) -> tuple[list[int], dict]:
        """`ExpandedPostings`: the refs the matchers select and the matchers left to apply to the series.
        Concurrent identical lookups on a block share one (`expandedPostingsPromises`)."""
        key = matchers_key(matchers)
        task = block.expanding.get(key)
        if task is not None:
            return await task
        task = self.rt.spawn(self._expand(tenant, uid, block, matchers, key), 'expanded-postings')
        block.expanding[key] = task
        try:
            return await task
        finally:
            if block.expanding.get(key) is task:
                del block.expanding[key]

    async def _expand(self, tenant: str, uid: str, block: _Block, matchers: dict, key: str) -> tuple[list[int], dict]:
        if self.index_cache is not None:
            data = await self.index_cache.fetch_expanded_postings(tenant, uid, key)
            if data is not None:
                try:
                    cached = json.loads(data)
                    return cached['refs'], cached['pending']
                except (ValueError, KeyError, TypeError):
                    pass
        groups = [(pair, block.table.get(pair)) for pair in
                  ([tuple(m) for m in sorted(matchers.items())] or [blockfmt.ALL_POSTINGS])]
        if any(span is None for _, span in groups):
            refs, pending = [], {}  # a label pair the index-header lacks selects nothing
        else:
            selected, omitted = self._select(groups)
            lists = await self._postings(tenant, uid, block, selected)
            refs = sorted(set.intersection(*(set(refs) for refs in lists)))
            pending = {name: value for (name, value), _ in omitted}
        if self.index_cache is not None:
            data = json.dumps({'refs': refs, 'pending': pending}, separators=(',', ':'), sort_keys=True).encode()
            self.index_cache.store_expanded_postings(tenant, uid, key, data)
        return refs, pending

    def _select(self, groups: list) -> tuple[list, list]:
        """worstCaseFetchedDataStrategy: take the posting groups, smallest first, while their size (times
        the series-fetch preference) stays under 512 bytes for each series of the smallest; always take
        `__name__`. The rest are applied to the series' labels instead."""
        groups = sorted(groups, key=lambda g: g[1][1])
        intersecting = [length for pair, (_, length) in groups if pair != blockfmt.ALL_POSTINGS]
        smallest = (min(intersecting) - 4) // BYTES_PER_POSTING if intersecting else 0
        if smallest <= 0:
            return groups, []
        bound, size, taken = smallest * EST_SERIES_P99, 0, False
        selected, omitted = groups, []
        for i, (_, (_, length)) in enumerate(groups):
            listed = int(length * self.p['series_fetch_preference'])
            if taken and size + listed > bound:
                selected, omitted = groups[:i], groups[i:]
                break
            size, taken = size + listed, True
        for g in omitted:
            if g[0][0] == '__name__':
                omitted = [o for o in omitted if o is not g]
                selected = selected + [g]
                break
        return selected, omitted

    async def _postings(self, tenant: str, uid: str, block: _Block, groups: list) -> list[list[int]]:
        """Each group's postings list: from the index cache, else read by range and stored for BlockTTL."""
        index = '%s/%s/index' % (tenant, uid)
        cached = await self.index_cache.fetch_postings(tenant, uid, [g[0] for g in groups]) if self.index_cache else {}
        missing = sorted({span for pair, span in groups if pair not in cached})
        read = dict(zip(missing, await self._ranges(index, [(o, o + n) for o, n in missing]))) if missing else {}
        ttl = block_ttl(block.meta['min_time'], block.meta['max_time'])
        out = []
        for pair, span in groups:
            if pair in cached:
                data = cached[pair]
            else:
                data = read[span]
                if self.index_cache is not None:
                    self.index_cache.store_postings(tenant, uid, pair, data, ttl)
            out.append(blockfmt.postings(data))
        return out

    async def _series(self, tenant: str, uid: str, block: _Block, refs: list[int]) -> list[dict]:
        """`preloadSeries`: series entries from the index cache; the rest read as 17 KiB from each ref,
        those cut short refetched at their length, and all stored for BlockTTL."""
        index = '%s/%s/index' % (tenant, uid)
        found, missing = (await self.index_cache.fetch_series_for_refs(tenant, uid, refs) if self.index_cache
                          else ({}, list(refs)))
        found = dict(found)
        short: list[tuple[int, int]] = []
        for ref, data in zip(missing, await self._ranges(index, [(r, r + blockfmt.MAX_SERIES_SIZE) for r in missing])):
            entry, length = blockfmt.series_entry(data)
            if entry is None:
                if not length:
                    raise ValueError('%s: no series at %d' % (index, ref))
                short.append((ref, ref + length))
            else:
                found[ref] = data[:length]
        for (ref, _), data in zip(short, await self._ranges(index, short)):
            found[ref] = data
        if self.index_cache is not None and missing:
            ttl = block_ttl(block.meta['min_time'], block.meta['max_time'])
            for ref in missing:
                self.index_cache.store_series_for_ref(tenant, uid, ref, found[ref], ttl)
        out = []
        for ref in refs:
            entry, _ = blockfmt.series_entry(found[ref])
            if entry is None:
                raise ValueError('%s: truncated series at %d' % (index, ref))
            out.append(entry)
        return out

    async def _ranges(self, key: str, ranges: list[tuple[int, int]]) -> list[bytes]:
        """The bytes of each range (sorted by start), read in merged parts, concurrently."""
        parts = partition(ranges, self.p['partitioner_max_gap_bytes'])
        tasks = [self.rt.spawn(self.bucket.get_range(key, s, e - s), 'get-range') for s, e, _ in parts]
        out: list[bytes] = [b''] * len(ranges)
        failed: BaseException | None = None
        for (s, _, members), task in zip(parts, tasks):
            try:
                data = await task
            except BaseException as e:  # noqa: BLE001 - await every part, then raise the first failure
                failed = failed or e
                continue
            for i in members:
                out[i] = data[ranges[i][0] - s:ranges[i][1] - s]
        if failed is not None:
            raise failed
        return out

    async def _records(self, key: str, ranges: list[tuple[int, int]], parse: Any) -> list[dict]:
        """The record at the start of each range, refetched at its full length when the range cut it short."""
        out = []
        for (start, _), data in zip(ranges, await self._ranges(key, ranges)):
            record, length = parse(data)
            if record is None and length:
                record, _ = parse(await self.bucket.get_range(key, start, length))
            if record is None:
                raise ValueError('%s: no record at %d' % (key, start))
            out.append(record)
        return out
