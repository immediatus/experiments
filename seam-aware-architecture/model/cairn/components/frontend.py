"""The query-frontend, as Mimir 3.2.7 builds it (`pkg/frontend/querymiddleware`, `pkg/frontend/v2`).

A query goes through three middlewares, then out to the query-schedulers:

* split-and-cache: the query is cut at UTC day boundaries (`splitQueryByInterval`; a Cairn query has
  raw samples and no step, so the step is the 1 ms resolution of a timestamp). Each split whose start is
  older than `max-cache-freshness` is looked up in the results cache by tenant, selector and day; its
  cached extents answer what they cover (`partitionCacheExtents`, extents under 5 minutes are ignored
  for longer splits) and only the gaps are fetched. New extents are merged with the cached ones, cut
  at now minus `max-cache-freshness` (`filterRecentCacheExtents`) and written back with a 7-day TTL;
* retry: a downstream answer with a 5xx is tried again, up to 5 attempts; a 4xx is returned as is;
* the parallelism limiter: at most `max-query-parallelism` (14) downstream requests of one query hold
  a slot, waiting in arrival order.

A downstream request is annotated with the query component its range needs and handed to whichever
scheduler worker is idle: 5 per scheduler, each holding one frontend loop, waiting in arrival order on
one channel. An enqueue that fails is tried on another worker, up to 6 times; TOO_MANY_REQUESTS_PER_TENANT
is HTTP 429. The answer comes back from the querier as `query_result`. A frontend never fails a request
because its scheduler went away: it waits until its caller gives up.

**Strong reads (v6, ingest storage).** With an offsets reader, the read-consistency middleware wraps the
others (`roundtrip.go`: "Enforce read consistency after caching"): a query whose `consistency` is strong waits,
once and before it is split, for the result of the reader's next poll, and every downstream request carries the
level and those offsets (Mimir's `X-Read-Consistency-Offsets` header); a failed poll fails the query (500). The
reader (`SingleClusterTopicOffsetsReader` over dskit's timer service) fetches the last produced offset of every
partition in its partition ring, whatever the state, at start and on every tick of its poll interval; a poll that
starts hands its result to everyone who began waiting before it. An empty ring yields no offsets. Not modelled:
the tenant's default read consistency (the level comes from the request only).
"""
from __future__ import annotations

import collections
import json
from typing import Any

from ..media.adaptive import Gradient
from ..media.cache import CacheClient
from ..media.kv import Backoff
from ..media.sync import Gate, Ticker
from ..rt.api import Cancelled, CloseConnection, RpcError, RpcTimeout, RpcUnavailable
from ..series import HttpError

DEFAULTS = {
    'split_queries_by_interval': 86400.0,    # -query-frontend.split-queries-by-interval
    'max_query_parallelism': 14,             # -querier.max-query-parallelism
    'max_retries': 5,                        # -query-frontend.max-retries-per-request
    'max_cache_freshness': 600.0,            # -query-frontend.max-cache-freshness
    'results_cache_ttl': 7 * 86400.0,        # -query-frontend.results-cache-ttl
    'results_cache_timeout': 0.2,            # -query-frontend.results-cache.memcached.timeout
    'results_cache_max_item_size': 1024 * 1024,  # -query-frontend.results-cache.memcached.max-item-size
    'query_ingesters_within': 13 * 3600.0,   # -querier.query-ingesters-within
    'query_store_after': 12 * 3600.0,        # -querier.query-store-after
    'scheduler_worker_concurrency': 5,       # -query-frontend.scheduler-worker-concurrency
    'grpc_client_keepalive_time': 20.0,      # -query-frontend.grpc-client-config.keepalive-time (dskit default)
    'grpc_client_keepalive_timeout': 10.0,   # -query-frontend.grpc-client-config.keepalive-timeout
    'http_write_timeout': 120.0,             # -server.http-write-timeout, raised to 2m by Mimir
    # M10 (not Mimir): an adaptive concurrency limit on downstream requests, as an Envoy sidecar would hold it
    'adaptive': None,                        # None, 'copy' (each copy alone) or 'pooled' (one m-th of a pool)
    'adaptive_share': 1,                     # copies in the pool (the configured replicas)
    'adaptive_min_rtt_requests': 50,         # Envoy's min_rtt_calc_params.request_count
}
ADAPTIVE = (None, 'copy', 'pooled')
STEP = 1  # ms: a raw-sample query's resolution
MIN_CACHE_EXTENT = 5 * 60 * 1000  # DefaultMinCacheExtent
WORKER_BACKOFF = (0.25, 2.0)  # frontendSchedulerWorker.runOne
LOOP_TIMEOUT = 10.0 ** 9  # a stream has no deadline
CANCEL_CHAN_CAPACITY = 1000  # schedulerWorkerCancelChanCapacity

INGESTER, STORE_GATEWAY, BOTH = 'ingester', 'store-gateway', 'ingester-and-store-gateway'


def fnv64a(text: str) -> str:
    """hashCacheKey: FNV-1a 64-bit of `text`, in hex."""
    h = 0xcbf29ce484222325
    for b in text.encode():
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return '%016x' % h


def split_by_interval(start: int, end: int, interval_ms: int, step: int = STEP) -> list[tuple[int, int]]:
    """splitQueryByInterval with nextIntervalBoundary, for non-negative times: [`start`, `end`] cut at multiples of
    `interval_ms`, each piece ending on its last `step` before the cut."""
    out = []
    while start <= end:
        nxt = (start // interval_ms + 1) * interval_ms
        target = nxt - ((nxt - start) % step)
        if target == nxt:
            target -= step
        stop = min(target, end)
        if stop + step == end and step <= 5 * 60 * 1000:
            stop = end
        out.append((start, stop))
        start = stop + step
    return out


def extract(start: int, end: int, series: list) -> list:
    """The samples of `series` inside [start, end]; series left empty are dropped."""
    out = []
    for labels, n, ts in series:
        kept = [t for t in ts if start <= t <= end]
        if kept:
            out.append([labels, n, kept])
    return out


def merge(responses: list[list]) -> list:
    """The answers of the split queries in `responses` merged: one entry per label set, its timestamps joined, sorted by
    label set."""
    found: dict[str, list] = {}
    for series in responses:
        for labels, n, ts in series:
            key = json.dumps(labels, sort_keys=True, separators=(',', ':'))
            found.setdefault(key, [labels, n, set()])[2].update(ts)
    return [[labels, n, sorted(ts)] for labels, n, ts in (found[k] for k in sorted(found))]


def partition(start: int, end: int, extents: list[dict]) -> tuple[list[tuple[int, int]], list[list]]:
    """partitionCacheExtents: the ranges to fetch and the cached answers, for a split [`start`, `end`] and the cached
    `extents`."""
    requests, cached = [], []
    at = start
    for ext in extents:
        if ext['end'] < at or ext['start'] > end:
            continue
        if start != end and end - start > MIN_CACHE_EXTENT and ext['end'] - ext['start'] < MIN_CACHE_EXTENT:
            continue
        if at < ext['start']:
            requests.append((at, ext['start']))
        cached.append(extract(at, end, ext['series']))
        at = ext['end']  # plus (start - end) mod step, which is 0 at a 1 ms step
    if at < end:
        requests.append((at, end))
    if start == end and not cached:
        requests.append((start, end))
    return requests, cached


def merge_extents(extents: list[dict]) -> list[dict]:
    """mergeCacheExtentsForRequest: the cached `extents` with those that overlap or lie within one step of each other
    joined."""
    if len(extents) <= 1:
        return extents
    extents = sorted(extents, key=lambda e: (e['start'], -e['end']))
    out = []
    acc = dict(extents[0])
    for ext in extents[1:]:
        if acc['end'] + STEP < ext['start']:
            out.append(acc)
            acc = dict(ext)
            continue
        if acc['end'] >= ext['end']:
            continue
        acc['end'] = ext['end']
        acc['series'] = merge([acc['series'], ext['series']])
        if acc['qts'] > 0 and ext['qts'] > 0:
            acc['qts'] = min(acc['qts'], ext['qts'])
        else:
            acc['qts'] = max(acc['qts'], ext['qts'])
    out.append(acc)
    return out


class _Worker:
    def __init__(self, scheduler: str, k: int):
        self.scheduler, self.k = scheduler, k
        self.ev: Any = None
        self.item: Any = None
        self.cancels: collections.deque = collections.deque()
        self.loop: Any = None
        self.loop_done = True
        self.loop_error = False
        self.task: Any = None


class _Request:
    def __init__(self, rt: Any, query_id: int, tenant: str, component: str, request: dict):
        self.query_id, self.tenant, self.component, self.request = query_id, tenant, component, request
        self.matched = rt.event()
        self.enqueued = rt.event()
        self.answered = rt.event()
        self.status = ''
        self.worker: _Worker | None = None
        self.result: dict | None = None


class OffsetsReader:
    """The query-frontend's topic offsets reader: the last produced offset of every partition in its ring."""

    def __init__(self, rt: Any, leaders: dict[int, str], partitions: Any, poll: float = 0.5,
                 request_timeout: float = 2.0):
        self.rt, self.leaders, self.partitions, self.poll = rt, leaders, partitions, poll
        self.request_timeout = request_timeout
        self._next = rt.event()
        rt.spawn(self._loop(), 'frontend.offsets')

    async def _fetch(self) -> dict[int, int]:
        ids = self.partitions.ring().partition_ids()
        out: dict[int, int] = {}
        errors: list[Exception] = []

        async def one(p: int) -> None:
            try:
                got = await self.rt.rpc(self.leaders[p], 'log_offsets', {'partition': p}, self.request_timeout)
                out[p] = got['end'] - 1
            except (RpcError, RpcTimeout, RpcUnavailable) as e:
                errors.append(e)
        tasks = [self.rt.spawn(one(p), 'frontend.offsets.partition') for p in ids]
        for task in tasks:
            await task
        if errors:  # the offset client fails the whole fetch on any partition's error
            raise errors[0]
        return out

    async def _loop(self) -> None:
        ticker = Ticker(self.rt, self.poll, self.rt.monotonic() + self.poll)
        while True:
            ev, self._next = self._next, self.rt.event()
            try:
                ev.value = await self._fetch()
                self.rt.metric('cortex_ingest_storage_reader_last_produced_offset_requests_total', 1)
            except (RpcError, RpcTimeout, RpcUnavailable) as e:
                ev.value = e
                self.rt.metric('cortex_ingest_storage_reader_last_produced_offset_failures_total', 1)
            ev.set()
            await ticker.wait()

    async def next_offsets(self) -> dict[int, int]:
        """WaitNextFetchLastProducedOffset: the result of the next poll to start."""
        ev = self._next
        await ev.wait()
        if isinstance(ev.value, Exception):
            raise ev.value
        return dict(ev.value)


class Frontend:
    def __init__(self, rt: Any, schedulers: list[str], results_cache: list[str] | None = None, *,
                 offsets: OffsetsReader | None = None, **params: Any):
        unknown = set(params) - set(DEFAULTS)
        if unknown:
            raise TypeError('unknown query-frontend parameters: %s' % sorted(unknown))
        self.rt, self.p = rt, dict(DEFAULTS, **params)
        if self.p['adaptive'] not in ADAPTIVE:
            raise ValueError('adaptive must be one of %r, got %r' % (ADAPTIVE, self.p['adaptive']))
        self.offsets = offsets
        self.cache = (CacheClient(rt, results_cache, timeout=self.p['results_cache_timeout'],
                                  max_item_size=self.p['results_cache_max_item_size']) if results_cache else None)
        self.stats = {'late_writes': 0, 'queries': 0, 'splits': 0, 'cache_hits': 0, 'cache_misses': 0, 'retries': 0, 'rejected': 0,
                      'enqueue_failures': 0, 'cancels_dropped': 0, 'downstream': 0}
        self.limiter: Gradient | None = None
        if self.p['adaptive'] is not None:
            share = self.p['adaptive_share'] if self.p['adaptive'] == 'pooled' else 1
            self.limiter = Gradient(rt, share=share, min_rtt_requests=self.p['adaptive_min_rtt_requests'])
            self.stats['adaptive_blocked'] = 0
        self.requests: dict[int, _Request] = {}
        self.next_id = 0
        self.idle: collections.deque = collections.deque()      # workers waiting for a request
        self.senders: collections.deque = collections.deque()   # requests waiting for a worker
        self.workers: dict[str, list[_Worker]] = {}
        self.select_rng = rt.rng('frontend.select')
        rt.serve('query', self._query)
        rt.serve('query_result', self._query_result)
        order = [_Worker(s, k) for s in schedulers for k in range(self.p['scheduler_worker_concurrency'])]
        rt.rng('frontend.workers').shuffle(order)  # goroutines start in no fixed order
        for w in order:
            self.workers.setdefault(w.scheduler, []).append(w)
            w.task = rt.spawn(self._worker(w), 'frontend.scheduler-worker')
        for s in schedulers:
            rt.spawn(self._keepalive(s), 'frontend.scheduler-keepalive')

    # -- scheduler workers ------------------------------------------------------------------------

    async def _hold(self, w: _Worker) -> None:
        try:
            await self.rt.rpc(w.scheduler, 'frontend_loop', {'frontend': self.rt.name}, LOOP_TIMEOUT)
            w.loop_error = False
        except (RpcError, RpcTimeout, RpcUnavailable):
            w.loop_error = True
        except Cancelled:
            w.loop_error = True
            raise
        finally:
            w.loop_done = True
            self._wake(w)

    def _wake(self, w: _Worker) -> None:
        if w in self.idle:
            self.idle.remove(w)
        if w.ev is not None:
            w.ev.set()

    async def _worker(self, w: _Worker) -> None:
        backoff = Backoff(self.rt.rng('frontend.worker-backoff'), *WORKER_BACKOFF)
        while True:
            w.loop_done, w.loop_error = False, False
            w.loop = self.rt.spawn(self._hold(w), 'frontend.scheduler-loop')
            try:  # INIT, and its OK: the worker takes requests only after the scheduler answers
                await self.rt.rpc(w.scheduler, 'ping', {}, self._stream_timeout())
                ok = await self._serve(w)
            except (RpcError, RpcTimeout, RpcUnavailable):
                ok = False
            if w.loop is not None and not w.loop.done():
                w.loop.cancel()
            if ok and not w.loop_error:
                backoff.reset()
            else:
                await self.rt.sleep(backoff.next_delay())

    async def _serve(self, w: _Worker) -> bool:
        """schedulerLoop: enqueue requests and send cancels, one at a time, while the loop stands."""
        while not w.loop_done:
            if self.senders and w.cancels and self.select_rng.random() < 0.5:
                pass  # Go's select picks a ready case uniformly: here the request
            elif w.cancels:
                query_id = w.cancels.popleft()
                try:
                    await self.rt.rpc(w.scheduler, 'cancel', {'frontend': self.rt.name, 'query_id': query_id},
                                      self._stream_timeout())
                except (RpcError, RpcTimeout, RpcUnavailable):
                    return False
                continue
            w.ev = self.rt.event()
            self.idle.append(w)
            self._match()
            if w.item is None and w.cancels:  # a cancel was queued while the worker was busy
                self.idle.remove(w)
                continue
            await w.ev.wait()
            w.ev = None
            if w in self.idle:
                self.idle.remove(w)
            req, w.item = w.item, None
            if req is not None and not await self._enqueue_on(w, req):
                return False
        return True

    def _stream_timeout(self) -> float:
        """A send or receive on a stream whose host is gone fails when the keepalive closes it."""
        return self.p['grpc_client_keepalive_time'] + self.p['grpc_client_keepalive_timeout']

    async def _enqueue_on(self, w: _Worker, req: _Request) -> bool:
        """enqueueRequest: the stream survives OK, ERROR and TOO_MANY; SHUTTING_DOWN and errors end it."""
        try:
            out = await self.rt.rpc(w.scheduler, 'enqueue', {
                'frontend': self.rt.name, 'query_id': req.query_id, 'tenant': req.tenant,
                'component': req.component, 'request': req.request}, self._stream_timeout())
            status = out['status']
        except (RpcError, RpcTimeout, RpcUnavailable):
            status = 'FAILED'
        req.status = status
        req.worker = w
        req.enqueued.set()
        return status in ('OK', 'TOO_MANY_REQUESTS_PER_TENANT', 'ERROR')

    def _match(self) -> None:
        while self.idle and self.senders:
            w, req = self.idle.popleft(), self.senders.popleft()
            w.item = req
            req.matched.set()
            w.ev.set()

    async def _keepalive(self, scheduler: str) -> None:
        """The gRPC client's keepalive: a dead connection ends every loop on it."""
        while True:
            await self.rt.sleep(self.p['grpc_client_keepalive_time'])
            try:
                await self.rt.rpc(scheduler, 'ping', {}, self.p['grpc_client_keepalive_timeout'])
            except (RpcError, RpcTimeout, RpcUnavailable):
                for w in self.workers.get(scheduler, []):
                    if w.loop is not None and not w.loop.done():
                        w.loop.cancel()

    # -- one downstream request -------------------------------------------------------------------

    def _component(self, start: int, end: int) -> str:
        """queryComponentQueueDimensionFromTimeParams."""
        now = int(self.rt.wall() * 1000)
        within, after = self.p['query_ingesters_within'], self.p['query_store_after']
        ingesters = not within or now - int(within * 1000) < end
        store = not after or now - int(after * 1000) > start
        if ingesters and not store:
            return INGESTER
        if store and not ingesters:
            return STORE_GATEWAY
        return BOTH

    async def _limited(self, tenant: str, request: dict) -> dict:
        """The round trip through the adaptive limit, when there is one: a blocked request is Envoy's local 503,
        a completed one is a sample, a cancelled one is released without."""
        if self.limiter is None:
            return await self._round_trip(tenant, request)
        if not self.limiter.try_acquire():
            self.stats['adaptive_blocked'] += 1
            return {'code': 503, 'error': 'reached concurrency limit'}
        started, sent = self.rt.monotonic(), None
        try:
            out = await self._round_trip(tenant, request)
            sent = started
            return out
        finally:
            self.limiter.release(sent)

    async def _round_trip(self, tenant: str, request: dict) -> dict:
        """RoundTripGRPC: enqueue with retries over workers, then wait for the querier's answer."""
        self.next_id += 1
        req = _Request(self.rt, self.next_id, tenant, self._component(request['start'], request['end']), request)
        self.requests[req.query_id] = req
        try:
            for _ in range(self.p['scheduler_worker_concurrency'] + 1):  # to reach at least two schedulers
                req.matched.clear()
                req.enqueued.clear()
                self.senders.append(req)
                self._match()
                await req.matched.wait()
                await req.enqueued.wait()
                if req.status == 'OK':
                    break
                if req.status == 'TOO_MANY_REQUESTS_PER_TENANT':
                    self.stats['rejected'] += 1
                    return {'code': 429, 'error': 'too many outstanding requests'}
                self.stats['enqueue_failures'] += 1
            else:
                return {'code': 500, 'error': 'failed to enqueue request'}
            await req.answered.wait()
            return req.result
        except Cancelled:
            if req in self.senders:
                self.senders.remove(req)
            if req.status == 'OK' and not req.answered.is_set():
                self._send_cancel(req)
            raise
        finally:
            self.requests.pop(req.query_id, None)

    def _send_cancel(self, req: _Request) -> None:
        """The cancel goes to the worker that enqueued the request, through a channel of 1000; it is
        lost only if that channel is full."""
        w = req.worker
        if w is None or len(w.cancels) >= CANCEL_CHAN_CAPACITY:
            self.stats['cancels_dropped'] += 1
            return
        w.cancels.append(req.query_id)
        if w in self.idle:
            self.idle.remove(w)
            w.ev.set()

    async def _query_result(self, caller: str, p: dict) -> dict:
        req = self.requests.get(p['query_id'])
        if req is not None and not req.answered.is_set():
            req.result = p
            req.answered.set()
        return {}

    async def _retrying(self, gate: Gate, tenant: str, request: dict) -> list:
        """The retry middleware over the parallelism limiter. `cortex_query_frontend_retries` observes the
        attempt that ended it, counted from 0, or the attempt limit when they ran out."""
        self.stats['downstream'] += 1
        last: dict = {}
        tries = 0
        try:
            for tries in range(self.p['max_retries']):
                if tries:
                    self.stats['retries'] += 1
                await gate.acquire()
                try:
                    out = await self._limited(tenant, request)
                finally:
                    gate.release()
                code = out['code']
                if code == 200:
                    return out['result']['series']
                if code // 100 != 5:
                    raise HttpError(code, out.get('error', ''))
                last = out
            tries = self.p['max_retries']
            raise HttpError(last['code'], last.get('error', ''))
        finally:
            self.rt.metric('cortex_query_frontend_retries', tries)

    # -- one query ---------------------------------------------------------------------------------

    async def _query(self, caller: str, req: dict) -> dict:
        """The HTTP handler. The write deadline is set when the request has been read; under HTTP/1.1 it
        fails the late write and cancels nothing, so the work runs to its end and the caller then sees the
        connection close (Go's net/http conn.readRequest; no h2c in dskit's server)."""
        write_deadline = self.rt.monotonic() + self.p['http_write_timeout']
        gone = self.rt.caller_gone()
        task = self.rt.spawn(self._do(req), 'frontend.query')

        async def watch() -> None:
            await gone.wait()
            task.cancel()
        watcher = self.rt.spawn(watch(), 'frontend.query-cancel')
        try:
            out = await task
        except Cancelled:
            raise
        except Exception:
            self._check_write_deadline(write_deadline)  # an error response is a write too
            raise
        finally:
            watcher.cancel()
        self._check_write_deadline(write_deadline)
        return out

    def _check_write_deadline(self, deadline: float) -> None:
        if self.p['http_write_timeout'] and self.rt.monotonic() > deadline:
            self.stats['late_writes'] += 1
            raise CloseConnection()

    def _key(self, tenant: str, matchers: dict, start: int) -> str:
        """DefaultCacheKeyGenerator.QueryRequest: tenant, query, step and the split's interval number."""
        selector = json.dumps(matchers, sort_keys=True, separators=(',', ':'))
        return '%s:%s:%d:%d' % (tenant, selector, STEP, start // int(self.p['split_queries_by_interval'] * 1000))

    async def _do(self, req: dict) -> dict:
        self.stats['queries'] += 1
        tenant, matchers = req['tenant'], req['matchers']
        self.rt.metric('cortex_query_frontend_queries_total', 1, op='query_range', user=tenant)
        consistency = await self._read_consistency(req)
        now = int(self.rt.wall() * 1000)
        freshness = int(self.p['max_cache_freshness'] * 1000)
        max_cache_time = now - freshness
        splits = split_by_interval(req['start'], req['end'], int(self.p['split_queries_by_interval'] * 1000))
        self.stats['splits'] += len(splits)
        self.rt.metric('cortex_frontend_split_queries_total', len(splits))
        if self.cache is not None:
            self.rt.metric('cortex_frontend_query_result_cache_attempted_total', len(splits))
        plans = []  # per split: [start, end, key or None, downstream ranges, cached answers, cached extents]
        lookups = []
        for start, end in splits:
            plan = {'start': start, 'end': end, 'key': None, 'down': [(start, end)], 'cached': [], 'extents': []}
            if self.cache is not None and start <= max_cache_time:
                plan['key'] = self._key(tenant, matchers, start)
                lookups.append(plan)
            elif self.cache is not None:
                self.rt.metric('cortex_frontend_query_result_cache_skipped_total', 1, reason='too-new')
            plans.append(plan)
        if lookups:
            hashed = [fnv64a(p['key']) for p in lookups]
            found = await self.cache.get_multi(hashed)
            self.stats['cache_hits'] += len(found)
            self.stats['cache_misses'] += len(hashed) - len(found)
            self.rt.metric('cortex_frontend_query_result_cache_requests_total', len(hashed), request_type='query_range')
            self.rt.metric('cortex_frontend_query_result_cache_hits_total', len(found), request_type='query_range')
            ttl = int(self.p['results_cache_ttl'] * 1000)
            for plan, h in zip(lookups, hashed, strict=True):
                if h not in found:
                    continue
                entry = json.loads(found[h])
                if entry['key'] != plan['key']:
                    continue
                extents = [x for x in entry['extents'] if not (0 < x['qts'] < now - ttl)]
                if not extents:
                    continue
                down, cached = partition(plan['start'], plan['end'], extents)
                if not down:
                    plan['down'], plan['cached'] = [], [merge(cached)]
                    continue
                plan['down'], plan['cached'], plan['extents'] = down, cached, extents
        query_time = int(self.rt.wall() * 1000)
        answers = await self._do_requests(tenant, matchers, [r for p in plans for r in p['down']], consistency)
        if self.cache is not None:
            self._store(plans, answers, query_time)
        return {'series': merge([s for p in plans for s in p['cached']] +
                                [answers[r] for p in plans for r in p['down']])}

    async def _read_consistency(self, req: dict) -> dict:
        """readConsistencyRoundTripper: what every downstream request of this query carries."""
        level = req.get('consistency')
        if level is None:
            return {}
        if level != 'strong' or self.offsets is None:
            return {'consistency': level}
        start = self.rt.monotonic()
        self.rt.metric('cortex_ingest_storage_strong_consistency_requests_total', 1, component='query-frontend')
        try:
            offsets = await self.offsets.next_offsets()
        except (RpcError, RpcTimeout, RpcUnavailable) as e:
            self.rt.metric('cortex_ingest_storage_strong_consistency_failures_total', 1, component='query-frontend')
            raise HttpError(500, 'wait for last produced offsets: %s' % e) from None
        finally:
            self.rt.metric('cortex_ingest_storage_strong_consistency_wait_duration_seconds',
                           self.rt.monotonic() - start, component='query-frontend')
        return {'consistency': level, 'offsets': offsets}

    async def _do_requests(self, tenant: str, matchers: dict, ranges: list[tuple[int, int]],
                           consistency: dict | None = None) -> dict:
        """doRequests: every downstream request at once under one limiter; the first error cancels the rest."""
        if not ranges:
            return {}
        gate = Gate(self.rt, self.p['max_query_parallelism'])
        answers: dict = {}
        failed: list = []
        done = self.rt.event()

        async def one(r: tuple[int, int]) -> None:
            try:
                answers[r] = await self._retrying(gate, tenant, dict({'tenant': tenant, 'matchers': matchers,
                                                                      'start': r[0], 'end': r[1]}, **(consistency or {})))
            except HttpError as e:
                failed.append(e)
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001 - a malformed answer: an internal error, as Mimir's codec returns
                failed.append(HttpError(500, '%s: %s' % (type(e).__name__, e)))
            if failed or len(answers) == len(ranges):
                done.set()
        tasks = [self.rt.spawn(one(r), 'frontend.split') for r in ranges]
        try:
            await done.wait()
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()
        if failed:
            raise failed[0]
        return answers

    def _store(self, plans: list[dict], answers: dict, query_time: int) -> None:
        for plan in plans:
            if plan['key'] is None or not plan['down']:
                continue
            extents = list(plan['extents']) + [{'start': s, 'end': e, 'qts': query_time, 'series': answers[(s, e)]}
                                               for s, e in plan['down']]
            extents = merge_extents(extents)
            now = int(self.rt.wall() * 1000)
            max_cache_time = (now - int(self.p['max_cache_freshness'] * 1000)) // STEP * STEP
            for x in extents:
                if x['end'] > max_cache_time:
                    x['end'] = max_cache_time
                    x['series'] = extract(x['start'], max_cache_time, x['series'])
            value = json.dumps({'key': plan['key'], 'extents': extents}, separators=(',', ':')).encode()
            self.cache.set_async(fnv64a(plan['key']), value, self.p['results_cache_ttl'])
