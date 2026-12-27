"""Cairn's querier in v1, and the Reader that sends it queries.

**Routing** (Mimir 3.2.7 `pkg/querier/querier.go`). A query reaches the ingesters only if it ends after
now - `query-ingesters-within` (13 h), and the bucket only if it starts before now - `query-store-after`
(12 h); the bucket's end is clamped to now - 12 h (`clampMaxTime`). Startup refuses a `query-store-after`
at or above `query-ingesters-within` when both are set (`ValidateLimits`): the gap would return partial
results.

**Ingesters** (`pkg/distributor/query.go`, dskit `GetReplicationSetForOperation` and `DoUntilQuorum`). One
replication set covers the whole ring: every instance ACTIVE or PENDING within the heartbeat timeout
(`readNoExtend`), of which max(total, RF) - RF/2 must answer, or the read fails before it is sent. With
`minimize-ingester-requests` (on, no hedging) that many are asked first, in random order, and one more
for each failure; the read fails once failures exceed the set's allowance, and merges the answers it
holds when it has enough.

**A tenant's shard.** With `overrides`, the replication set is that of the tenant's shuffle shard, its
`ingestion_tenant_shard_size`, widened by every ingester that registered within `ingesters_lookback`, so that the
one whose place it took is asked too. Mimir sets that lookback to the ingesters' local retention
(`modules.go`). Blocks are looked up in the tenant's shard of the store-gateways, as the gateways do.

**Partitions (v6, ingest storage).** With a partition ring, the ingesters are asked one replication set per
partition of the tenant's shard with lookback (`ingestion_partitions_tenant_shard_size`, the lookback capped at
`query-ingesters-within`): the partition's owners that are healthy in the ingester ring (`readNoExtend`). A
partition with none fails the query ("partition N: too many unhealthy instances"), and so does a shard with no
partition. Each set is zone aware and needs every owner of one zone to answer (dskit's zone-aware tracker with
`MaxUnavailableZones` = zones - 1); with request minimization one zone is asked at a time, in the order of
`queryIngesterPartitionsRingZoneSorter` (shuffled, then `prefer-availability-zones` first), and the next zone
only after a failure. Any set failing fails the query. The request carries the query's read consistency and
offsets to the ingesters.

**Bucket.** v1 has no store-gateway: as in Cortex 1.0's blocks storage, the querier keeps its own view
of the bucket, through an S3 client that retries as Mimir's does (minio-go, 10 attempts). It lists every
tenant's blocks at start and every 15 minutes
(`-blocks-storage.bucket-store.sync-interval`), knows a block from its meta.json, and ignores one whose
minimum time is within 10 h of now (`-blocks-storage.bucket-store.ignore-blocks-within`). At query time it
fetches the chunks of each known block that overlaps the range. Queries are refused (503) until the
first listing has finished; a first listing that fails would fail the process's start, so it is tried
again after Kubernetes' crash-loop backoff (10 s, doubling to 5 minutes), standing in for the restart.

**Results.** A query selects series by label equality and returns each series with its sample
timestamps in the range, every source merged and each timestamp kept once, as Mimir deduplicates the
replicas. Its cost is CPU per sample merged, an Estimate; the ingesters charge their own per sample scanned.
PromQL evaluation (`step`, functions) is not modelled: no v1 scenario depends on it.
"""
from __future__ import annotations

import json
import zlib
from typing import Any, Callable

from .. import blockfmt
from ..media.bucket import BucketClient, BucketError, NotFound
from ..media.bucketcache import CachingBucket, CachingBucketConfig, configure_metadata
from ..media.cache import CacheClient
from ..media.kv import Backoff, ConsensusClient
from ..media.ring import IGNORE_UNHEALTHY, READ_NO_EXTEND, EmptyRing, RingClient, TooFewReplicas
from ..media.sync import Ticker
from ..rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable
from ..series import HttpError, http_status
from ..workload import endpoints
from .store_gateway import BLOCKS_READ, hash_block_id, tenant_ring

DEFAULTS = {
    'query_ingesters_within': 13 * 3600.0,   # -querier.query-ingesters-within
    'query_store_after': 12 * 3600.0,        # -querier.query-store-after
    'max_fetched_chunks_per_query': 2_000_000,  # -querier.max-fetched-chunks-per-query; MQE ignores max-samples
    'ignore_blocks_within': 10 * 3600.0,     # -blocks-storage.bucket-store.ignore-blocks-within
    'sync_interval': 900.0,                  # -blocks-storage.bucket-store.sync-interval
    'timeout': 120.0,                        # -querier.timeout
    'minimize_ingester_requests': True,      # -querier.minimize-ingester-requests
    'shuffle_sharding_ingesters_enabled': True,  # -querier.shuffle-sharding-ingesters-enabled
    'ingesters_lookback': 13 * 3600.0,       # -blocks-storage.tsdb.retention-period, through modules.go
    'replication_factor': 3,                 # -ingester.ring.replication-factor
    'heartbeat_timeout': 60.0,               # -ingester.ring.heartbeat-timeout
    'bucket_timeout': 120.0,                 # -blocks-storage.s3.http.response-header-timeout
    'query_cpu_per_sample': 1e-7,            # Estimate: 100 ns per sample merged
    # v2: the store path through store-gateways and the bucket index
    'store_gateways': False,
    'store_gateway_ring_key': 'store-gateway',
    'store_gateway_replication_factor': 3,   # -store-gateway.sharding-ring.replication-factor
    'store_gateway_heartbeat_timeout': 60.0,  # -store-gateway.sharding-ring.heartbeat-timeout
    'ignore_deletion_marks_while_querying_delay': 3000.0,  # -blocks-storage.bucket-store.ignore-deletion-marks-while-querying-delay
    'ignore_deletion_marks_delay': 3600.0,   # -blocks-storage.bucket-store.ignore-deletion-marks-delay (validated against)
    'bucket_index_max_stale_period': 3600.0,  # -blocks-storage.bucket-store.bucket-index.max-stale-period
    'bucket_index_update_on_error_interval': 60.0,  # -blocks-storage.bucket-store.bucket-index.update-on-error-interval
    'bucket_index_idle_timeout': 3600.0,     # -blocks-storage.bucket-store.bucket-index.idle-timeout
    'bucket_index_check_interval': 60.0,     # the querier's bucketindex.LoaderConfig CheckInterval (not a flag)
    # v3: worker mode, pulling from query-schedulers (pkg/querier/worker)
    'schedulers': None,                      # -querier.scheduler-address: a static list for the DNS name it resolves
    'max_concurrent': 8,                     # -querier.max-concurrent
    'scheduler_keepalive_time': 20.0,        # -querier.scheduler-client.keepalive-time
    'scheduler_keepalive_timeout': 10.0,     # -querier.scheduler-client.keepalive-timeout
    # v4: the metadata cache in front of the querier's bucket client (newBlocksStoreQueryableFinder)
    'metadata_cache': None,                  # -blocks-storage.bucket-store.metadata-cache.memcached.addresses
    'metadata_cache_client': {'timeout': 0.2, 'max_item_size': 1024 * 1024},  # jsonnet; dskit's timeout
}
NEW_BLOCK_DISCOVERY_DELAY_MULTIPLIER = 3  # mimir_tsdb.NewBlockDiscoveryDelayMultiplier
INDEX_NOT_FOUND = 'bucket index not found'

S3_ATTEMPTS = 10  # minio-go's MaxRetry: Mimir leaves the S3 client's MaxRetries unset
CRASH_LOOP_BACKOFF = (10.0, 300.0)
MIN_CONCURRENCY_PER_QUEUE = 4  # worker.MinConcurrencyPerQueue
PROCESSOR_BACKOFF = (0.25, 2.0)  # processorBackoffConfig
MAX_NOTIFY_FRONTEND_RETRIES = 5  # maxNotifyFrontendRetries
STREAM_TIMEOUT = 10.0 ** 9  # a stream has no deadline
QUERY_RANGE_ROUTE = 'prometheus_api_v1_query_range'  # the route name of /prometheus/api/v1/query_range  # Kubernetes restarts a failed container after 10 s, doubling to 5 min

BAD_MARK_DELAYS = ('value for -blocks-storage.bucket-store.ignore-deletion-marks-while-querying-delay must be less than '
                   '-blocks-storage.bucket-store.ignore-deletion-marks-delay')
SHORT_MARK_DELAY = ('value for -blocks-storage.bucket-store.ignore-deletion-marks-while-querying-delay must be greater '
                    'than 3x -blocks-storage.bucket-store.sync-interval to ensure that newly compacted blocks are '
                    'queried before old blocks are ignored')
BAD_LOOKBACK = ('the -querier.query-ingesters-within setting must be greater than -querier.query-store-after '
                'otherwise queries might return partial results')


class Querier:
    def __init__(self, rt: Any, kv: Any, bucket: str, ring_key: str = 'collectors/ring', overrides: Any = None, *,
                 partitions: Any = None, prefer_zones: tuple[str, ...] = (), **params: Any):
        unknown = set(params) - set(DEFAULTS)
        if unknown:
            raise TypeError('unknown querier parameters: %s' % sorted(unknown))
        p = dict(DEFAULTS, **params)
        if p['query_ingesters_within'] and p['query_store_after'] and p['query_store_after'] >= p['query_ingesters_within']:
            raise ValueError(BAD_LOOKBACK)
        if p['store_gateways']:  # BucketStoreConfig.Validate
            if p['ignore_deletion_marks_while_querying_delay'] >= p['ignore_deletion_marks_delay']:
                raise ValueError(BAD_MARK_DELAYS)
            if p['ignore_deletion_marks_while_querying_delay'] <= NEW_BLOCK_DISCOVERY_DELAY_MULTIPLIER * p['sync_interval']:
                raise ValueError(SHORT_MARK_DELAY)
        self.rt, self.p, self.overrides = rt, p, overrides
        self.partitions, self.prefer_zones = partitions, tuple(prefer_zones)
        client = ConsensusClient(rt, kv) if isinstance(kv, str) else kv(rt)
        self.ring = RingClient(rt, client, ring_key, p['heartbeat_timeout'], replication_factor=p['replication_factor'])
        self.bucket: Any = BucketClient(rt, bucket, p['bucket_timeout'], attempts=S3_ATTEMPTS)
        if p['metadata_cache']:  # NewMetadataCachingBucket: metadata configs only, the store-gateways' empty ID
            cache = CacheClient(rt, p['metadata_cache'], **p['metadata_cache_client'])
            self.bucket = CachingBucket(rt, self.bucket, '', configure_metadata(CachingBucketConfig(), cache))
        self.blocks: dict[str, dict[str, dict]] = {}  # tenant -> ulid -> meta
        self.synced = False
        self.inflight = 0
        self.rng = rt.rng('querier')
        self.stats = {'ingester_queries': 0, 'ingester_requests': 0, 'store_queries': 0, 'syncs': 0, 'sync_failures': 0,
                      'index_reads': 0, 'store_gateway_requests': 0}
        rt.serve('query', self._query)
        if p['schedulers']:
            self._start_workers()
        if p['store_gateways']:
            self.sg_ring = RingClient(rt, client, p['store_gateway_ring_key'], p['store_gateway_heartbeat_timeout'],
                                      replication_factor=p['store_gateway_replication_factor'], strategy=IGNORE_UNHEALTHY)
            self.indexes: dict[str, dict] = {}  # tenant -> {'index', 'err', 'updated', 'requested'}
            self.synced = True  # the bucket index is read on first use: nothing to wait for
            rt.spawn(self._index_loop(), 'querier.bucket-index')
        else:
            rt.spawn(self._sync_loop(), 'querier.sync')

    # -- the bucket view

    async def _sync_loop(self) -> None:
        backoff = CRASH_LOOP_BACKOFF[0]
        while not self.synced:  # a failed first sync fails the process's start; it is restarted after a backoff
            await self._sync()
            if not self.synced:
                await self.rt.sleep(backoff)
                backoff = min(backoff * 2, CRASH_LOOP_BACKOFF[1])
        while True:
            await self.rt.sleep(self.p['sync_interval'])
            await self._sync()

    async def _sync(self) -> None:
        self.rt.metric('cortex_querier_bucket_store_blocks_meta_syncs_total', 1)  # Cortex 1.0 counts attempts
        try:
            keys = await self.bucket.list_all('')
            limit = self.rt.wall() * 1000 - self.p['ignore_blocks_within'] * 1000
            seen: dict[str, dict[str, dict]] = {}
            for key in sorted(k for k in keys if k.endswith('/meta.json') and k.count('/') == 2):
                tenant, ulid, _ = key.split('/')
                known = self.blocks.get(tenant, {}).get(ulid)
                meta = known if known is not None else json.loads((await self.bucket.get(key))[0])
                if self.p['ignore_blocks_within'] > 0 and meta['min_t'] >= limit:
                    continue  # minTimeMetaFilter
                seen.setdefault(tenant, {})[ulid] = meta
        except Cancelled:
            raise
        except (BucketError, RpcTimeout, RpcUnavailable, RpcError):
            self.stats['sync_failures'] += 1
            self.rt.metric('cortex_querier_bucket_store_blocks_meta_sync_failures_total', 1)
            return
        self.blocks = seen
        self.synced = True
        self.stats['syncs'] += 1

    # -- worker mode (v3)

    def _start_workers(self) -> None:
        """getDesiredConcurrency: max-concurrent over the schedulers, at least 4 each; a remainder goes to
        the first schedulers in Go's map order, a seeded shuffle here."""
        schedulers = list(self.p['schedulers'])
        total = max(self.p['max_concurrent'], MIN_CONCURRENCY_PER_QUEUE * len(schedulers))
        order = sorted(schedulers)
        self.rt.rng('querier.worker').shuffle(order)
        self.streams: dict[str, Any] = {}  # stream token -> the running request's task
        self.worker_tasks: dict[str, list] = {}
        self.stopping = False
        self.stats.update({'scheduler_reconnects': 0, 'requests_processed': 0})
        self.rt.serve('process', self._process)
        for i, s in enumerate(order):
            n = total // len(order) + (1 if i < total % len(order) else 0)
            self.worker_tasks[s] = [self.rt.spawn(self._stream_loop(s, k), 'querier.worker') for k in range(n)]
            self.rt.spawn(self._keepalive(s), 'querier.scheduler-keepalive')

    async def _stream_loop(self, scheduler: str, k: int) -> None:
        """processQueriesOnSingleStream: hold one stream, reconnect with backoff (250 ms to 2 s)."""
        backoff = Backoff(self.rt.rng('querier.worker-backoff'), PROCESSOR_BACKOFF[0], PROCESSOR_BACKOFF[1])
        attempt = 0
        while not self.stopping:
            attempt += 1
            token = '%s/%s/%d/%d' % (self.rt.name, scheduler, k, attempt)
            try:
                await self.rt.rpc(scheduler, 'querier_loop', {'querier': self.rt.name, 'stream': token}, STREAM_TIMEOUT)
                cancelled = False
            except RpcError as e:
                cancelled = 'Canceled' in str(e)
                err: Exception | None = e
            except (RpcTimeout, RpcUnavailable) as e:
                cancelled, err = False, e
            else:
                err = None
            running = self.streams.get(token)
            if running is not None and not running.done():
                if cancelled:
                    running.cancel()  # the stream's Canceled status cancels the query
                else:
                    await running  # any other end: the query finishes first (waitForQuery)
            self.streams.pop(token, None)
            if err is None or cancelled:
                backoff.reset()
                continue
            self.stats['scheduler_reconnects'] += 1
            await self.rt.sleep(backoff.next_delay())

    async def _keepalive(self, scheduler: str) -> None:
        """The gRPC client's keepalive: a ping after 20 s, the connection closed if no answer in 10 s; every
        stream on it ends and reconnects."""
        while not self.stopping:
            await self.rt.sleep(self.p['scheduler_keepalive_time'])
            try:
                await self.rt.rpc(scheduler, 'ping', {}, self.p['scheduler_keepalive_timeout'])
            except (RpcError, RpcTimeout, RpcUnavailable):
                tasks = self.worker_tasks.get(scheduler, [])
                for t in tasks:
                    t.cancel()
                self.worker_tasks[scheduler] = [self.rt.spawn(self._reconnect(scheduler, k), 'querier.worker')
                                                for k in range(len(tasks))]

    async def _reconnect(self, scheduler: str, k: int) -> None:
        self.stats['scheduler_reconnects'] += 1
        await self.rt.sleep(Backoff(self.rt.rng('querier.worker-backoff'), *PROCESSOR_BACKOFF).next_delay())
        await self._stream_loop(scheduler, k)

    async def _process(self, caller: str, p: dict) -> dict:
        """A request on a stream: run it, send the result to its frontend, then acknowledge."""
        job = p['job']
        # only the stream's Canceled status cancels it (_stream_loop); a scheduler that crashes does not
        task = self.rt.spawn(self._query(job['frontend'], job['request']), 'querier.request')
        if p.get('stream') is not None:
            self.streams[p['stream']] = task
        try:
            result = await task
            out = {'query_id': job['query_id'], 'code': 200, 'result': result}
        except Cancelled:
            out = {'query_id': job['query_id'], 'code': 499, 'error': 'query cancelled'}
        except HttpError as e:
            out = {'query_id': job['query_id'], 'code': e.status, 'error': str(e)}
        except Exception as e:  # noqa: BLE001 - becomes an HTTP 500 to the frontend
            out = {'query_id': job['query_id'], 'code': 500, 'error': '%s: %s' % (type(e).__name__, e)}
        self.stats['requests_processed'] += 1
        await self._send_result(job['frontend'], out)  # even a cancelled query is reported
        return {}

    async def _send_result(self, frontend: str, out: dict) -> None:
        """QueryResult to the frontend: up to 5 retries, 5 to 100 ms apart."""
        backoff = Backoff(self.rt.rng('querier.frontend-backoff'), 0.005, 0.1)
        for attempt in range(1 + MAX_NOTIFY_FRONTEND_RETRIES):
            try:
                await self.rt.rpc(frontend, 'query_result', out, self.p['timeout'])
                return
            except (RpcError, RpcTimeout, RpcUnavailable):
                if attempt < MAX_NOTIFY_FRONTEND_RETRIES:
                    await self.rt.sleep(backoff.next_delay())

    async def stop(self) -> None:
        """Stopping: tell every scheduler, then end the streams; running requests finish."""
        if not self.p['schedulers']:
            return
        self.stopping = True
        for s in sorted(self.worker_tasks):
            try:
                await self.rt.rpc(s, 'querier_shutdown', {'querier': self.rt.name}, 5.0)
            except (RpcError, RpcTimeout, RpcUnavailable):
                pass
        for s in sorted(self.worker_tasks):
            for t in self.worker_tasks[s]:
                t.cancel()

    # -- queries

    async def _query(self, caller: str, req: dict) -> dict:
        """The query API behind the instrumentation middleware: cortex_querier_inflight_requests."""
        self.inflight += 1
        self.rt.metric('cortex_querier_inflight_requests', self.inflight, method='POST', route=QUERY_RANGE_ROUTE)
        try:
            return await self.query(caller, req)
        finally:
            self.inflight -= 1
            self.rt.metric('cortex_querier_inflight_requests', self.inflight, method='POST', route=QUERY_RANGE_ROUTE)

    async def query(self, caller: str, req: dict) -> dict:
        """Answer a query: 503 until the bucket has been synced once. The ingesters (or partitions) are asked when the
        range ends within query_ingesters_within of now, the store (gateways or bucket) for the part older than
        query_store_after, each always when its setting is zero; their series are merged, CPU charged per merged
        sample, and 503 returned if the query ran past its timeout."""
        if not self.synced:
            raise HttpError(503, 'querier not ready: the bucket has not been synced yet')
        deadline = self.rt.monotonic() + self.p['timeout']
        tenant, matchers = req['tenant'], req['matchers']
        start, end = req['start'], req['end']
        now_ms = self.rt.wall() * 1000
        found: dict[str, list] = {}
        limiter = ChunkLimiter(self.p['max_fetched_chunks_per_query'])
        if not self.p['query_ingesters_within'] or now_ms - self.p['query_ingesters_within'] * 1000 < end:
            self.stats['ingester_queries'] += 1
            extra = {k: req[k] for k in ('consistency', 'offsets') if k in req}
            ask = self._query_partitions if self.partitions is not None else self._query_ingesters
            for answer in await ask(tenant, matchers, start, end, deadline, limiter, extra):
                self._merge(found, answer['series'])
        store_max = now_ms - self.p['query_store_after'] * 1000
        if not self.p['query_store_after'] or start < store_max:
            self.stats['store_queries'] += 1
            clamped = min(end, store_max) if self.p['query_store_after'] else end
            store = self._query_store_gateways if self.p['store_gateways'] else self._query_store
            self._merge(found, await store(tenant, matchers, start, clamped, deadline, limiter))
        series = [[labels, n, sorted(ts)] for labels, n, ts in (found[k] for k in sorted(found))]
        merged = sum(n * len(ts) for _, n, ts in series)  # integer sum
        await self.rt.compute(self.p['query_cpu_per_sample'] * merged)
        if self.rt.monotonic() > deadline:
            raise HttpError(503, 'query timed out')
        return {'series': series}

    @staticmethod
    def _merge(found: dict, series: list) -> None:
        for labels, n, ts in series:
            key = json.dumps(labels, separators=(',', ':'))
            entry = found.setdefault(key, [labels, n, set()])
            entry[2].update(ts)

    def _ingester_ring(self, tenant: str) -> Any:
        """getIngesterReplicationSetsForQuery: the tenant's ingesters, now or within the lookback."""
        lookback = self.p['ingesters_lookback']
        if self.overrides is None or not self.p['shuffle_sharding_ingesters_enabled'] or lookback <= 0:
            return self.ring.ring
        return self.ring.shuffle_shard_with_lookback(
            tenant, self.overrides.get(tenant, 'ingestion_tenant_shard_size'), lookback)

    def _partition_sets(self, tenant: str) -> list[dict[str, list[dict]]]:
        """getIngesterReplicationSetsForQuery with ingest storage: per partition of the tenant's shard with
        lookback, its healthy owners by zone."""
        size = 0
        if self.overrides is not None and self.p['shuffle_sharding_ingesters_enabled']:
            size = self.overrides.get(tenant, 'ingestion_partitions_tenant_shard_size')
        lookback = self.p['ingesters_lookback']
        if 0 < self.p['query_ingesters_within'] < lookback:
            lookback = self.p['query_ingesters_within']
        shard = self.partitions.ring().shuffle_shard_with_lookback(tenant, size, lookback, self.rt.wall())
        if not shard.partition_ids():
            raise HttpError(500, 'empty ring')
        instances = self.ring.ring
        sets = []
        for partition in shard.partition_ids():
            zones: dict[str, list[dict]] = {}
            for owner in shard.owners(partition):
                inst = instances.desc['ingesters'].get(owner)
                if inst is not None and instances.healthy(inst, READ_NO_EXTEND):
                    zones.setdefault(inst.get('zone', ''), []).append(inst)
            if not zones:
                raise HttpError(500, 'partition %d: too many unhealthy instances in the ring' % partition)
            sets.append(zones)
        return sets

    def _sort_zones(self, zones: list[str]) -> list[str]:
        """queryIngesterPartitionsRingZoneSorter: shuffled, then the preferred zones moved to the front."""
        zones = sorted(zones)
        if len(zones) > 2 or (not self.prefer_zones and len(zones) > 1):
            self.rng.shuffle(zones)
        preferred = [z for z in zones if z in self.prefer_zones]
        return preferred + [z for z in zones if z not in self.prefer_zones]

    async def _query_partitions(self, tenant: str, matchers: dict, start: int, end: int, deadline: float,
                                limiter: 'ChunkLimiter | None' = None, extra: dict | None = None) -> list:
        sets = self._partition_sets(tenant)
        payload = dict({'tenant': tenant, 'matchers': matchers, 'start': start, 'end': end}, **(extra or {}))
        results: list = []
        state: dict = {'err': None, 'left': len(sets)}
        done = self.rt.event()

        async def one_set(zones: dict[str, list[dict]]) -> None:
            try:
                results.extend(await self._ask_zones(zones, payload, deadline, limiter))
            except HttpError as e:
                state['err'] = state['err'] or e
                done.set()
                return
            state['left'] -= 1
            if state['left'] == 0:
                done.set()
        tasks = [self.rt.spawn(one_set(z), 'querier.partition') for z in sets]
        try:
            await done.wait()
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()
        if state['err'] is not None:
            raise state['err']
        return results

    async def _ask_zones(self, zones: dict[str, list[dict]], payload: dict, deadline: float,
                         limiter: 'ChunkLimiter | None') -> list:
        """DoUntilQuorum on one zone-aware set: done when every instance of one zone answered, failed when every
        zone has a failure. With minimization the zones are asked one at a time, the next after a failure."""
        order = self._sort_zones(list(zones))
        first = 1 if self.p['minimize_ingester_requests'] else len(order)
        state: dict = {'ok': {z: [] for z in order}, 'failed': set(), 'err': None, 'next': first, 'winner': None}
        done = self.rt.event()

        def start_zone(zone: str) -> None:
            for inst in zones[zone]:
                self.rt.spawn(ask(zone, inst), 'querier.ingester')

        async def ask(zone: str, inst: dict) -> None:
            self.stats['ingester_requests'] += 1
            err: Exception | None = None
            try:
                answer = await self.rt.rpc(inst['addr'], 'ingester_query', payload,
                                           timeout=max(0.001, deadline - self.rt.monotonic()))
            except Cancelled:
                raise
            except RpcError as e:
                err = HttpError(http_status(e) or 500, str(e))
            except (RpcTimeout, RpcUnavailable) as e:
                err = HttpError(500, '%s: %s' % (type(e).__name__, e))
            if done.is_set() or zone in state['failed']:
                return
            if err is None and limiter is not None:
                try:
                    limiter.add(answer.get('chunks', 0))
                except HttpError as e:
                    state['err'] = e
                    done.set()
                    return
            if err is None:
                state['ok'][zone].append(answer)
                if len(state['ok'][zone]) == len(zones[zone]):
                    state['winner'] = zone
                    done.set()
                return
            state['failed'].add(zone)
            state['err'] = err
            if len(state['failed']) == len(order):
                done.set()
            elif state['next'] < len(order):
                state['next'] += 1
                start_zone(order[state['next'] - 1])

        for zone in order[:first]:
            start_zone(zone)
        await done.wait()
        if state['winner'] is None:
            raise state['err']
        return state['ok'][state['winner']]

    async def _query_ingesters(self, tenant: str, matchers: dict, start: int, end: int, deadline: float,
                               limiter: 'ChunkLimiter | None' = None, extra: dict | None = None) -> list:
        try:
            rs = self._ingester_ring(tenant).replication_set_for_operation(READ_NO_EXTEND)
        except (EmptyRing, TooFewReplicas) as err:
            raise HttpError(500, str(err)) from None
        instances = list(rs.instances)
        self.rng.shuffle(instances)  # dskit releases requests in rand.Perm order
        need = len(instances) - rs.max_errors
        first = need if self.p['minimize_ingester_requests'] else len(instances)
        pending = instances[first:]
        state = {'ok': [], 'errors': 0, 'err': None}
        done = self.rt.event()
        payload = dict({'tenant': tenant, 'matchers': matchers, 'start': start, 'end': end}, **(extra or {}))

        async def ask(inst: dict) -> None:
            self.stats['ingester_requests'] += 1
            err: Exception | None = None
            try:
                answer = await self.rt.rpc(inst['addr'], 'ingester_query', payload,
                                           timeout=max(0.001, deadline - self.rt.monotonic()))
            except Cancelled:
                raise
            except RpcError as e:
                err = HttpError(http_status(e) or 500, str(e))
            except (RpcTimeout, RpcUnavailable) as e:
                err = HttpError(500, '%s: %s' % (type(e).__name__, e))
            if done.is_set():
                return  # quorum or failure already decided; this answer is not used
            if err is None and limiter is not None:
                try:
                    limiter.add(answer.get('chunks', 0))
                except HttpError as e:  # receiveResponse fails the whole query
                    state['limit'] = e
                    done.set()
                    return
            if err is None:
                state['ok'].append(answer)
                if len(state['ok']) >= need:
                    done.set()
                return
            state['errors'] += 1
            state['err'] = err
            if state['errors'] > rs.max_errors:
                done.set()
                return
            if pending:
                self.rt.spawn(ask(pending.pop(0)), 'querier.ingester')

        for inst in instances[:first]:
            self.rt.spawn(ask(inst), 'querier.ingester')
        await done.wait()
        if state.get('limit') is not None:
            raise state['limit']
        if len(state['ok']) < need:
            raise state['err']
        return state['ok']

    async def _query_store(self, tenant: str, matchers: dict, start: int, end: int, deadline: float,
                           limiter: 'ChunkLimiter | None' = None) -> list:
        out = []
        blocks = self.blocks.get(tenant, {})
        for ulid in sorted(blocks, key=lambda u: (blocks[u]['min_t'], u)):
            m = blocks[ulid]
            if m['max_t'] <= start or m['min_t'] > end:
                continue
            try:
                data, _ = await self.bucket.get('%s/%s/chunks/000001' % (tenant, ulid))
            except Cancelled:
                raise
            except (BucketError, RpcTimeout, RpcUnavailable, RpcError) as e:
                raise HttpError(500, 'fetching block %s: %s' % (ulid, e)) from None
            for labels, n, ts in blockfmt.read_chunks(data):
                have = dict(labels)
                if all(have.get(k) == v for k, v in matchers.items()):
                    if limiter is not None:
                        limiter.add(n * blockfmt.chunks_in_range(ts, start, end))
                    out.append([labels, n, [t for t in ts if start <= t <= end]])
        return out


    # -- v2: the bucket index (bucketindex.Loader) and the store-gateways (blocksStoreQuerier)

    async def _read_index(self, tenant: str) -> tuple[dict | None, str | None]:
        """ReadIndex: (index, None), or (None, INDEX_NOT_FOUND), or (None, the error)."""
        self.stats['index_reads'] += 1
        self.rt.metric('cortex_bucket_index_loads_total', 1)
        try:
            raw = (await self.bucket.get('%s/bucket-index.json.gz' % tenant))[0]
        except Cancelled:
            raise
        except NotFound:
            return None, INDEX_NOT_FOUND
        except (BucketError, RpcTimeout, RpcUnavailable, RpcError) as e:
            self.rt.metric('cortex_bucket_index_load_failures_total', 1)
            return None, 'read bucket index: %s' % e
        try:
            return json.loads(zlib.decompress(raw)), None
        except (zlib.error, ValueError):
            self.rt.metric('cortex_bucket_index_load_failures_total', 1)
            return None, 'bucket index corrupted'

    async def _get_index(self, tenant: str) -> tuple[dict | None, str | None]:
        """Loader.GetIndex: the cached entry, or a read whose result (error included) is cached."""
        entry = self.indexes.get(tenant)
        if entry is not None:
            entry['requested'] = self.rt.monotonic()
            return entry['index'], entry['err']
        started = self.rt.monotonic()
        idx, err = await self._read_index(tenant)
        self.indexes[tenant] = {'index': idx, 'err': err, 'updated': started, 'requested': self.rt.monotonic()}
        return idx, err

    async def _index_loop(self) -> None:
        """Loader's timer: every check interval (+-20%, drawn once) drop indexes idle for the idle timeout,
        and re-read those older than the sync interval (or the error interval, after a failed read). A
        failed re-read keeps the entry as it was."""
        d = self.p['bucket_index_check_interval']
        period = d + (2 * self.rng.random() - 1) * 0.2 * d
        ticker = Ticker(self.rt, period, self.rt.monotonic() + period)  # dskit's TimerService: a Go ticker
        while True:
            await ticker.wait()
            now = self.rt.monotonic()
            for tenant in sorted(self.indexes):
                entry = self.indexes[tenant]
                error = entry['err'] is not None and entry['err'] != INDEX_NOT_FOUND
                if now - entry['requested'] >= self.p['bucket_index_idle_timeout']:
                    del self.indexes[tenant]
                elif now - entry['updated'] >= (self.p['bucket_index_update_on_error_interval'] if error
                                                else self.p['sync_interval']):
                    started = self.rt.monotonic()
                    idx, err = await self._read_index(tenant)
                    if err is not None and err != INDEX_NOT_FOUND:
                        continue
                    if tenant in self.indexes:
                        self.indexes[tenant].update(index=idx, err=err, updated=started)

    async def _query_store_gateways(self, tenant: str, matchers: dict, start: int, end: int, deadline: float,
                                    limiter: 'ChunkLimiter | None' = None) -> list:
        """queryWithConsistencyCheck over BucketIndexBlocksFinder and blocksStoreReplicationSet."""
        idx, err = await self._get_index(tenant)
        if err == INDEX_NOT_FOUND:
            return []
        if err is not None:
            raise HttpError(500, err)
        wall = self.rt.wall()
        if wall - idx['updated_at'] > self.p['bucket_index_max_stale_period']:
            raise HttpError(500, 'the bucket index is too old. It was last updated at %d, which exceeds the maximum '
                                 'allowed staleness period of %ds (err-mimir-bucket-index-too-old)'
                            % (idx['updated_at'], self.p['bucket_index_max_stale_period']))
        known = {b['block_id']: b for b in idx['blocks'] if b['min_time'] <= end and start < b['max_time']}
        for mark in idx.get('block_deletion_marks', []):
            if wall - mark['deletion_time'] > self.p['ignore_deletion_marks_while_querying_delay']:
                known.pop(mark['block_id'], None)
        if not known:
            return []
        grace = NEW_BLOCK_DISCOVERY_DELAY_MULTIPLIER * self.p['sync_interval']
        tracked = {u for u, b in known.items() if not (grace > 0 and wall - b['uploaded_at'] < grace)}
        remaining = sorted(known)
        attempted: dict[str, list[str]] = {}
        queried: set[str] = set()
        found: dict[str, list] = {}
        for attempt in range(1, self.p['store_gateway_replication_factor'] + 1):
            try:
                clients = self._clients_for(tenant, remaining, attempted)
            except (EmptyRing, TooFewReplicas, LookupError) as e:
                if attempt > 1:
                    break
                raise HttpError(500, str(e)) from None
            for addr, blocks in sorted(clients.items()):
                for uid in blocks:
                    attempted.setdefault(uid, []).append(addr)
            for answer in await self._ask_store_gateways(clients, tenant, matchers, start, end, deadline):
                if limiter is not None:
                    limiter.add(answer.get('chunks', 0))
                queried.update(answer['queried'])
                self._merge(found, answer['series'])
            remaining = sorted(u for u in tracked if u not in queried)
            if not remaining:
                break
        self.rt.metric('cortex_querier_blocks_consistency_checks_total', 1)
        if remaining:
            self.rt.metric('cortex_querier_blocks_consistency_checks_failed_total', 1)
            raise HttpError(500, 'failed to fetch some blocks (err-mimir-store-consistency-check-failed). The failed '
                                 'blocks are: %s; consistency check failed because some blocks were not queried'
                            % ' '.join(remaining))
        return [[labels, n, sorted(ts)] for labels, n, ts in found.values()]

    def _clients_for(self, tenant: str, blocks: list[str], exclude: dict[str, list[str]]) -> dict[str, list[str]]:
        """GetClientsFor: per block, a random ACTIVE owner (BlocksRead) not asked for it before."""
        ring = tenant_ring(self.sg_ring, self.overrides, tenant)
        out: dict[str, list[str]] = {}
        for uid in blocks:
            instances = list(ring.get(hash_block_id(uid), BLOCKS_READ).instances)
            self.rng.shuffle(instances)
            pick = next((i for i in instances if i['addr'] not in exclude.get(uid, [])), None)
            if pick is None:
                raise LookupError('no store-gateway instance left after checking exclude for block %s' % uid)
            out.setdefault(pick['addr'], []).append(uid)
        return out

    async def _ask_store_gateways(self, clients: dict[str, list[str]], tenant: str, matchers: dict,
                                  start: int, end: int, deadline: float) -> list[dict]:
        """fetchSeriesFromStores: one request per store-gateway, concurrently. A failed one is logged and
        its blocks left unqueried (shouldRetry), so the next attempt asks another owner."""
        answers: list[dict] = []
        state: dict[str, Any] = {'pending': len(clients), 'fatal': None}
        done = self.rt.event()

        async def ask(addr: str, blocks: list[str]) -> None:
            self.stats['store_gateway_requests'] += 1
            try:
                timeout = deadline - self.rt.monotonic()
                if timeout > 0:
                    answers.append(await self.rt.rpc(addr, 'store_series', {
                        'tenant': tenant, 'matchers': matchers, 'start': start, 'end': end, 'blocks': blocks},
                        timeout=timeout))
            except Cancelled:
                raise
            except RpcError as e:
                if http_status(e) == 422:  # shouldRetry: a limit error fails the query
                    state['fatal'] = HttpError(422, str(e))
            except (RpcTimeout, RpcUnavailable):
                pass
            finally:
                state['pending'] -= 1
                if not state['pending']:
                    done.set()
        for addr, blocks in sorted(clients.items()):
            self.rt.spawn(ask(addr, blocks), 'querier.store-gateway')
        if clients:
            await done.wait()
        if state['fatal'] is not None:
            raise state['fatal']
        return answers


class ChunkLimiter:
    """One query's limiter.QueryLimiter for chunks: every source's chunks are added as they arrive, and
    the query fails with 422 once the total passes the limit (0 disables it)."""

    def __init__(self, limit: int):
        self.limit, self.chunks = limit, 0

    def add(self, count: int) -> None:
        self.chunks += count
        if self.limit and self.chunks > self.limit:
            raise HttpError(422, 'the query exceeded the maximum number of chunks (limit: %d chunks)' % self.limit)


class Reader:
    """A dashboard's or a rule's reads: every `interval` seconds a range query over the last `range_s`
    seconds, to a querier picked at random (a load balancer), at a fixed offset drawn once. `end_offset_s`
    shifts the window into the past, as a dashboard panel's time shift does: the query ends `end_offset_s`
    seconds before now (0, the default, ends it now)."""

    def __init__(self, rt: Any, queriers: list[str] | Callable[[], list[str]], tenant: str, interval: float = 60.0, range_s: float = 3600.0,
                 matchers: dict | None = None, timeout: float = 300.0, end_offset_s: float = 0.0):
        self.rt, self.queriers, self.tenant = rt, queriers, tenant
        self.interval, self.range_s, self.matchers, self.timeout = interval, range_s, matchers or {}, timeout
        self.end_offset_s = end_offset_s
        self.rng = rt.rng('reader.lb')
        self.offset = rt.rng('reader.offset').random() * interval
        self.stats: dict[str, Any] = {'ok': 0, 'failed': {}, 'samples': [], 'latency': []}
        rt.spawn(self._loop(), 'reader')

    async def _loop(self) -> None:
        await self.rt.sleep(self.offset)
        tick = self.rt.monotonic()
        while True:
            self.rt.spawn(self._one(), 'reader.query')
            tick += self.interval
            await self.rt.sleep(tick - self.rt.monotonic())

    async def _one(self) -> None:
        end = int(self.rt.wall() * 1000) - int(self.end_offset_s * 1000)
        req = {'tenant': self.tenant, 'matchers': self.matchers, 'start': end - int(self.range_s * 1000), 'end': end}
        t0 = self.rt.monotonic()
        try:
            answer = await self.rt.rpc(self.rng.choice(endpoints(self.queriers)), 'query', req, timeout=self.timeout)
        except Cancelled:
            raise
        except RpcError as e:
            self._fail(str(http_status(e) or 'error'))
            return
        except (RpcTimeout, RpcUnavailable):
            self._fail('down')
            return
        self.stats['ok'] += 1
        self.stats['latency'].append(self.rt.monotonic() - t0)
        self.stats['samples'].append(sum(n * len(ts) for _, n, ts in answer['series']))  # integer sum

    def _fail(self, status: str) -> None:
        self.stats['failed'][status] = self.stats['failed'].get(status, 0) + 1
