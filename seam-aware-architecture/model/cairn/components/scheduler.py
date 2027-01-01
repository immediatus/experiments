"""The query-scheduler: one in-memory queue that query-frontends write and querier workers pull from.

Semantics and defaults are Mimir 3.2.7's (`pkg/scheduler`, `pkg/queue`, `pkg/queue/tree`):

**The queue** is a tree. Below the root sits one node per query component the frontend annotated
(ingester, store-gateway, ingester-and-store-gateway, unknown), below each one queue per tenant. A
dequeue picks the component `order[worker_id % len(order)]`, where `order` lists the non-empty components
as they first appeared, then the next tenant after the worker's last one in the tenant order shared by
all components. A tenant's or a component's queue that empties leaves the tree; a tenant's slot in the
order is left empty for the next new tenant. A tenant may have at most
`-query-scheduler.max-outstanding-requests-per-tenant` (100) requests queued; requests already handed to
a querier do not count.

**Frontends** hold a loop open per connection; when a frontend's last loop ends, every request it enqueued
is cancelled. A cancelled request stays queued; the worker that dequeues it drops it and takes the next
request of the same tenant.

**Querier workers** each hold `querier_loop` open, which stands for the gRPC stream. The scheduler gives
the worker an id (the lowest free slot of its querier), waits for a request, and forwards it with
`process` on the querier, then waits for the reply (the querier's acknowledgement on the stream). A
`process` that is reset, or that hears nothing for the server keepalive (`-server.grpc.keepalive.time` 2 h
plus `-server.grpc.keepalive.timeout` 20 s), sends HTTP 500 to the frontend and ends the stream. A request
the frontend cancels while it is processed ends the stream with Canceled. A worker whose caller is gone
(its process died, `rt.caller_gone`) is unregistered.

**A tenant's queriers** (`tenant_consumer_shards.go`, `consumer_connections.go`), with `overrides`. A tenant
whose `max_queriers_per_tenant` is above 0 and below the number of known queriers is served by that many,
drawn from the sorted querier names by a generator seeded with the tenant's name, so every scheduler that
knows the same queriers draws the same ones. The limit is read when one of the tenant's requests is
enqueued. The draw is made again when the limit read differs from the last one, and for every tenant with
requests queued when a querier appears or is forgotten. A querier whose last worker leaves is forgotten at
once if it announced its shutdown or `-query-scheduler.querier-forget-delay` is 0; otherwise it keeps its place
until a check, every 5 s, finds it gone for longer than the delay. A worker takes the next tenant of its
component that its querier may serve; if there is none, it waits, whatever other components hold.

The tenant's limit is dropped with its last queued request and its drawn queriers are not, and a tenant met
again starts from limit 0. So a limit set back to 0 while the tenant has nothing queued looks unchanged, and
the old draw stays in force until a querier comes or goes while the tenant has requests queued.

The generator is SplitMix64 with `uint32 mod n`, standing in for Go's math/rand: which queriers are drawn
differs from Mimir's, how many and when does not.
"""
from __future__ import annotations

import collections
from typing import Any

from cairn.media.ring import SplitMix64, shuffle_shard_seed
from cairn.media.sync import Ticker
from cairn.rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable

DEFAULTS = {
    'max_outstanding_requests_per_tenant': 100,  # -query-scheduler.max-outstanding-requests-per-tenant
    'querier_forget_delay': 0.0,                 # -query-scheduler.querier-forget-delay (0: forget at once)
    'grpc_server_keepalive_time': 7200.0,        # -server.grpc.keepalive.time
    'grpc_server_keepalive_timeout': 20.0,       # -server.grpc.keepalive.timeout
    'owner_capacity': None,  # M10 (not Mimir): the owner's cap on a tenant's queued and in-flight requests
}
UNKNOWN = 'unknown'
FORGET_CHECK_PERIOD = 5.0  # forgetCheckPeriod (not a flag)
FIRST_TENANT = -1  # queue.FirstTenant(): a new worker starts the rotation at the beginning


class Request:
    def __init__(self, frontend: str, query_id: str, tenant: str, component: str, request: Any, at: float):
        self.frontend, self.query_id, self.tenant = frontend, query_id, tenant
        self.component, self.request, self.enqueued_at = component, request, at
        self.cancelled = False
        self.cancel_event: Any = None  # set while the request is being forwarded


class _Waiter:
    def __init__(self, querier: str, worker: int, last: int, ev: Any):
        self.querier, self.worker, self.last, self.ev = querier, worker, last, ev
        self.out: tuple | None = None  # (request, tenant index) or ('error', message)


class Scheduler:
    def __init__(self, rt: Any, overrides: Any = None, **params: Any):
        unknown = sorted(set(params) - set(DEFAULTS))
        if unknown:
            raise TypeError('unknown parameter %s' % unknown[0])
        self.rt, self.p, self.overrides = rt, dict(DEFAULTS, **params), overrides
        # the tree: components in first-seen order, then a queue per tenant
        self.order: list[str] = []
        self.order_index = 0  # ConsumerWorkerQueuePriorityAlgo.currentNodeOrderIndex, kept between calls
        self.queues: dict[str, dict[str, collections.deque]] = {}
        self.tenants: list[str] = []  # the shared tenant order, '' for a free slot
        self.tenant_components: dict[str, set[str]] = {}
        self.pending: dict[tuple[str, str], Request] = {}
        self.inflight_last = 0
        self.waiting: list[_Waiter] = []
        self.consumers: dict[str, dict] = {}  # querier -> {'slots': [bool], 'shutting_down': bool, 'gone_at': float}
        self.max_queriers: dict[str, int] = {}  # tenantsByID: tenants with requests queued -> the limit last read
        self.drawn: dict[str, frozenset | None] = {}  # tenantConsumerIDs: None is every querier; never removed
        self.frontends: collections.Counter = collections.Counter()
        self.stats = {'enqueued': 0, 'rejected': 0, 'dequeued': 0, 'cancelled': 0, 'forward_errors': 0}
        for method in ('frontend_loop', 'enqueue', 'cancel', 'querier_loop', 'querier_shutdown', 'ping'):
            rt.serve(method, getattr(self, '_' + method))
        if self.p['querier_forget_delay'] > 0:
            rt.spawn(self._forget_loop(), 'scheduler.forget')

    # -- the tree -----------------------------------------------------------------------------

    def queued(self, tenant: str | None = None) -> int:
        return sum(len(q) for comp in self.queues.values() for t, q in comp.items() if tenant in (None, t))  # integer sum

    def _enqueue_back(self, req: Request) -> None:
        comp = req.component or UNKNOWN
        if comp not in self.queues:
            self.queues[comp] = {}
            if self.order_index == 0:
                self.order.append(comp)
            else:  # inserted where the last dequeue looked, and the index moves past it
                self.order.insert(self.order_index, comp)
                self.order_index = (self.order_index + 1) % len(self.order)
        if req.tenant not in self.queues[comp]:
            self.queues[comp][req.tenant] = collections.deque()
            known = self.tenant_components.setdefault(req.tenant, set())
            if not known and req.tenant not in self.tenants:
                if '' in self.tenants:
                    self.tenants[self.tenants.index('')] = req.tenant
                else:
                    self.tenants.append(req.tenant)
            known.add(comp)
        self.queues[comp][req.tenant].append(req)

    def _dequeue(self, worker: int, last: int, querier: str = '') -> tuple[Request, int] | None:
        if not self.order:
            return None
        self.order_index = worker % len(self.order)
        comp = self.order[self.order_index]
        node = self.queues[comp]
        index = last + 1
        if index >= len(self.tenants):
            index = 0
        for _ in range(len(self.tenants)):
            if index >= len(self.tenants):
                index = 0
            tenant = self.tenants[index]
            if tenant in node and (self.drawn.get(tenant) is None or querier in self.drawn[tenant]):
                break
            index += 1
        else:
            return None  # none of this component's tenants may use this querier
        req = node[tenant].popleft()
        if not node[tenant]:
            del node[tenant]
            self.tenant_components[tenant].discard(comp)
            if not self.tenant_components[tenant]:
                del self.tenant_components[tenant]
                self.tenants[self.tenants.index(tenant)] = ''
                while self.tenants and self.tenants[-1] == '':
                    self.tenants.pop()
                self.max_queriers.pop(tenant, None)  # removeTenant: the limit goes, the drawn queriers stay
        if not node:
            del self.queues[comp]
            self.order.remove(comp)
            if self.order_index >= len(self.order):
                self.order_index = 0
        self._queue_gauge(req.tenant)
        return req, index

    def _queue_gauge(self, tenant: str) -> None:
        """cortex_query_scheduler_queue_length{user}: a gauge, recorded with its value when it changes."""
        self.rt.metric('cortex_query_scheduler_queue_length', self.queued(tenant), user=tenant)

    def _inflight_gauge(self) -> None:
        """cortex_query_scheduler_inflight_requests: queued or processing (schedulerInflightRequests). Mimir
        samples it every 250 ms into a summary; the model records each change, which those samples read."""
        n = len(self.pending)
        if n != self.inflight_last:
            self.inflight_last = n
            self.rt.metric('cortex_query_scheduler_inflight_requests', n)

    def _available(self, querier: str) -> bool:
        c = self.consumers.get(querier)
        return c is not None and not c['shutting_down']

    def _dispatch(self) -> None:
        """Offer queued requests to waiting workers, oldest waiter first (dispatcherLoop)."""
        for waiter in list(self.waiting):
            if not self.queued() and self._available(waiter.querier):
                break
            if not self._available(waiter.querier):
                waiter.out = ('error', 'querier has informed the scheduler it is shutting down')
            else:
                got = self._dequeue(waiter.worker, waiter.last, waiter.querier)
                if got is None:
                    continue
                waiter.out = got
            self.waiting.remove(waiter)
            waiter.ev.set()

    # -- the tenants' queriers ----------------------------------------------------------------

    def queriers(self, tenant: str) -> list[str] | None:
        """The queriers the tenant was last given; None is all of them."""
        drawn = self.drawn.get(tenant)
        return None if drawn is None else sorted(drawn)

    def _set_max_queriers(self, tenant: str) -> None:
        """createOrUpdateTenant, at every enqueue."""
        limit = 0 if self.overrides is None else max(0, self.overrides.get(tenant, 'max_queriers_per_tenant'))
        if self.max_queriers.setdefault(tenant, 0) != limit:
            self.max_queriers[tenant] = limit
            self._draw(tenant)

    def _draw(self, tenant: str) -> None:
        """shuffleTenantConsumers: draw without replacement from the sorted names."""
        limit, names = self.max_queriers[tenant], sorted(self.consumers)
        if limit == 0 or len(names) <= limit:
            self.drawn[tenant] = None
            return
        rng = SplitMix64(shuffle_shard_seed(tenant, ''))
        picked = []
        for last in range(len(names) - 1, len(names) - 1 - limit, -1):
            r = rng.uint32() % (last + 1)
            picked.append(names[r])
            names[r], names[last] = names[last], names[r]
        self.drawn[tenant] = frozenset(picked)

    def _redraw(self) -> None:
        """recomputeTenantConsumers, when a querier appears or is forgotten; requests waiting for one of the new
        queriers are handed out."""
        for tenant in self.max_queriers:
            self._draw(tenant)
        self._dispatch()

    async def _forget_loop(self) -> None:
        ticker = Ticker(self.rt, FORGET_CHECK_PERIOD, self.rt.monotonic() + FORGET_CHECK_PERIOD)
        while True:
            await ticker.wait()
            before = self.rt.monotonic() - self.p['querier_forget_delay']
            gone = [q for q, c in self.consumers.items() if not c['slots'] and c['gone_at'] < before]
            for querier in gone:
                del self.consumers[querier]
            if gone:
                self._redraw()

    # -- frontends ----------------------------------------------------------------------------

    async def _frontend_loop(self, caller: str, p: dict) -> dict:
        frontend = p['frontend']
        self.frontends[frontend] += 1
        self.rt.metric('cortex_query_scheduler_connected_frontend_clients', sum(self.frontends.values()))  # integer sum
        try:
            await self.rt.caller_gone().wait()
        finally:
            self.frontends[frontend] -= 1
            if self.frontends[frontend] == 0:
                del self.frontends[frontend]
                for key in sorted(k for k in self.pending if k[0] == frontend):
                    self._cancel_sync(key)
            self.rt.metric('cortex_query_scheduler_connected_frontend_clients', sum(self.frontends.values()))  # integer sum
        return {}

    def _over_capacity(self, tenant: str) -> bool:
        cap = self.p['owner_capacity']
        return cap is not None and sum(1 for r in self.pending.values() if r.tenant == tenant) >= cap

    async def _enqueue(self, caller: str, p: dict) -> dict:
        tenant = p['tenant']
        self._set_max_queriers(tenant)
        if self.queued(tenant) + 1 > self.p['max_outstanding_requests_per_tenant'] or self._over_capacity(tenant):
            self.stats['rejected'] += 1
            self.rt.metric('cortex_query_scheduler_discarded_requests_total', 1, user=tenant)
            return {'status': 'TOO_MANY_REQUESTS_PER_TENANT'}
        req = Request(p['frontend'], p['query_id'], tenant, p.get('component', ''), p['request'], self.rt.monotonic())
        self._enqueue_back(req)
        self.pending[(req.frontend, req.query_id)] = req
        self.stats['enqueued'] += 1
        self._queue_gauge(tenant)
        self._inflight_gauge()
        self._dispatch()
        return {'status': 'OK'}

    async def _cancel(self, caller: str, p: dict) -> dict:
        self._cancel_sync((p['frontend'], p['query_id']))
        return {}

    def _cancel_sync(self, key: tuple) -> None:
        req = self.pending.pop(key, None)
        if req is not None:
            self._inflight_gauge()
            req.cancelled = True
            if req.cancel_event is not None:
                req.cancel_event.set()

    # -- queriers ------------------------------------------------------------------------------

    def _register(self, querier: str) -> int:
        c = self.consumers.get(querier)
        new = c is None
        if c is None:
            c = self.consumers[querier] = {'slots': [], 'shutting_down': False, 'gone_at': 0.0}
        c['shutting_down'] = False
        slots = c['slots']
        worker = slots.index(False) if False in slots else len(slots)
        if worker == len(slots):
            slots.append(True)
        else:
            slots[worker] = True
        self._connected_metric()
        if new:
            self._redraw()
        return worker

    def _unregister(self, querier: str, worker: int) -> None:
        c = self.consumers.get(querier)
        if c is None:
            return
        slots = c['slots']
        if worker == len(slots) - 1:
            slots.pop()
            while slots and not slots[-1]:
                slots.pop()
        else:
            slots[worker] = False
        self._connected_metric()
        if slots:
            return
        if c['shutting_down'] or self.p['querier_forget_delay'] == 0:
            del self.consumers[querier]
            self._redraw()
        else:
            c['gone_at'] = self.rt.monotonic()

    def _connected_metric(self) -> None:
        n = sum(sum(c['slots']) for c in self.consumers.values())  # integer sum
        self.rt.metric('cortex_query_scheduler_connected_querier_clients', n)

    async def _querier_shutdown(self, caller: str, p: dict) -> dict:
        c = self.consumers.get(p['querier'])
        if c is not None and not c['slots']:  # it had left without saying so and was kept for the forget delay
            del self.consumers[p['querier']]
            self._redraw()
        elif c is not None:
            c['shutting_down'] = True
        return {}

    async def _ping(self, caller: str, p: dict) -> dict:
        return {}

    async def _querier_loop(self, caller: str, p: dict) -> dict:
        querier, stream = p['querier'], p.get('stream')
        gone = self.rt.caller_gone()
        worker = self._register(querier)
        last = FIRST_TENANT
        try:
            while True:
                ev = self.rt.event()
                waiter = _Waiter(querier, worker, last, ev)
                self.waiting.append(waiter)
                self._dispatch()

                async def watch_gone(ev: Any = ev) -> None:
                    await gone.wait()
                    ev.set()
                watcher = self.rt.spawn(watch_gone(), 'scheduler.worker-gone')
                try:
                    await ev.wait()
                finally:
                    watcher.cancel()
                if waiter.out is None:  # the worker's stream went away while it waited
                    if waiter in self.waiting:
                        self.waiting.remove(waiter)
                    return {}
                if waiter.out[0] == 'error':
                    raise RuntimeError(waiter.out[1])
                req, last = waiter.out
                self.stats['dequeued'] += 1
                if req.cancelled:  # the frontend gave up while it was queued: same tenant again
                    last -= 1
                    continue
                await self._forward(querier, worker, stream, req)
        finally:
            self._unregister(querier, worker)

    async def _forward(self, querier: str, worker: int, stream: Any, req: Request) -> None:
        now = self.rt.monotonic()
        self.rt.metric('cortex_query_scheduler_queue_duration_seconds', now - req.enqueued_at, user=req.tenant)
        req.cancel_event = self.rt.event()
        outcome: dict = {}
        done = self.rt.event()
        timeout = self.p['grpc_server_keepalive_time'] + self.p['grpc_server_keepalive_timeout']

        async def send() -> None:
            try:
                await self.rt.rpc(querier, 'process', {'worker': worker, 'stream': stream, 'job': {
                    'frontend': req.frontend, 'query_id': req.query_id, 'tenant': req.tenant,
                    'request': req.request, 'queue_time': now - req.enqueued_at}}, timeout)
            except (RpcError, RpcTimeout, RpcUnavailable) as e:
                outcome['error'] = e
            done.set()

        async def watch_cancel() -> None:
            await req.cancel_event.wait()
            done.set()
        sender = self.rt.spawn(send(), 'scheduler.forward')
        canceller = self.rt.spawn(watch_cancel(), 'scheduler.forward-cancel')
        try:
            await done.wait()
        finally:
            canceller.cancel()
        self.pending.pop((req.frontend, req.query_id), None)
        self._inflight_gauge()
        if req.cancelled and not sender.done():
            sender.cancel()  # the stream ends: the querier sees the reset and abandons the query
            self.stats['cancelled'] += 1
            self.rt.metric('cortex_query_scheduler_cancelled_requests_total', 1, user=req.tenant)
            raise RuntimeError('Canceled: frontend cancelled query')
        if 'error' in outcome:
            self.stats['forward_errors'] += 1
            message = "failed to receive response from querier '%s': querier disconnected ungracefully" % querier
            self.rt.spawn(self._forward_error(req, message), 'scheduler.forward-error')
            raise RuntimeError(message)

    async def _forward_error(self, req: Request, message: str) -> None:
        try:
            await self.rt.rpc(req.frontend, 'query_result',
                              {'query_id': req.query_id, 'code': 500, 'error': message}, 10.0)
        except (RpcError, RpcTimeout, RpcUnavailable, Cancelled):
            pass  # logged and dropped, as Mimir does
