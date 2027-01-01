"""Part 4: who sets the load on a shared queue, the copies one by one, the component as a pool, or the queue's owner.

The medium is the query path's queue: Cairn's query-frontends and query-scheduler as v6 runs them, in front of
a pool of querier workers. The pool stands in for the queriers: a fixed number of workers, each holding one
stream to the scheduler and taking one job at a time, with a service time drawn per job (exponential, mean
`SERVICE`), so that its capacity is known and only the policies in front of it change. What the queriers do
inside a job is Part 2's subject and plays no part here.

Clients send queries as a Poisson stream at a fixed total rate, spread evenly over the k frontend copies, so
only k changes from run to run (ruling M10-e of the M10 design note). Each query covers one hour of one day: one downstream request. The
client gives up after `DEADLINE` seconds, which cancels the request wherever it is.

Policies:
- `copy`: each frontend copy holds Envoy's adaptive concurrency limit alone (share 1);
- `pooled`: each copy holds one k-th of a pooled limit (share k; ruling M10-c);
- `owner`: no client limit; the scheduler caps a tenant's queued and in-flight requests at the pool's workers,
  or at `owner_capacity`;
- `none`: neither, Mimir's default.

    commons_run(policy, k, seed, ...) -> {'offered', 'answered', 'latencies', 'refused', 'blocked', 'gave_up', 'workers'}

Shared parameters:
- `seed`: the seed of the run
"""
from __future__ import annotations

from typing import Any

from cairn.components.frontend import Frontend
from cairn.components.scheduler import Scheduler
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import World
from cairn.series import http_status

EPOCH = 1_700_000_000.0
DAY, HOUR = 86_400_000, 3_600_000
POLICIES = ('none', 'copy', 'pooled', 'owner')
WORKERS = 16        # querier workers in the pool
FLOOR = 3           # Envoy's min_concurrency, each copy's floor
BUFFER = 0.25       # Envoy's minRTT buffer
SERVICE = 0.2       # mean seconds a job holds a worker
LOAD = 1.5          # offered load over the pool's capacity
DEADLINE = 5.0      # seconds a client waits
WARMUP = 120.0      # seconds before measuring
TENANT = 't1'


def _pool(w: World, workers: int, service: float) -> dict:
    rt = w.node('q1')
    w.set_clock('q1', EPOCH, 0.0)
    rng = rt.rng('pool.service')
    busy = {'jobs': 0}

    async def process(caller: str, p: dict) -> dict:
        job = p['job']
        busy['jobs'] += 1
        await rt.sleep(rng.expovariate(1.0 / service))
        out = {'query_id': job['query_id'], 'code': 200, 'result': {'series': []}}
        try:
            await rt.rpc(job['frontend'], 'query_result', out, 5.0)
        except (RpcError, RpcTimeout, RpcUnavailable):
            pass
        return {}
    rt.serve('process', process)

    async def stream(k: int) -> None:
        while True:
            try:
                await rt.rpc('qs1', 'querier_loop', {'querier': 'q1', 'stream': 'q1/%d' % k}, 10 ** 9)
            except (RpcError, RpcTimeout, RpcUnavailable):
                await rt.sleep(0.25)
    for k in range(workers):
        rt.spawn(stream(k), 'pool.stream')
    return busy


def commons_run(policy: str, k: int, seed: int, *, duration: float = 600.0, workers: int = WORKERS,
                service: float = SERVICE, load: float = LOAD, deadline: float = DEADLINE,
                warmup: float = WARMUP, owner_capacity: int | None = None) -> dict:
    """One seeded run of the shared queue under `policy` (POLICIES) with `k` frontend copies: `workers` querier
    workers of mean `service` seconds at offered `load`, clients that give up after `deadline`, measured after
    `warmup` for `duration` seconds; `owner_capacity` replaces the workers as the owner's cap. Returns the counts
    and latencies of the module docstring."""
    if policy not in POLICIES:
        raise ValueError('policy must be one of %r, got %r' % (POLICIES, policy))
    w = World(seed=seed)
    w.net.latency(lambda rng, src, dst: 0.001)
    sched = {'owner_capacity': owner_capacity or workers} if policy == 'owner' else {}
    Scheduler(w.node('qs1'), **sched)
    params: dict[str, Any] = {}
    if policy in ('copy', 'pooled'):
        params = {'adaptive': policy, 'adaptive_share': k}
    frontends = []
    for i in range(k):
        name = 'qf%d' % (i + 1)
        w.set_clock(name, EPOCH, 0.0)
        frontends.append(Frontend(w.node(name), ['qs1'], **params))
    _pool(w, workers, service)
    c = w.node('client')
    w.set_clock('client', EPOCH, 0.0)
    rate = load * workers / service
    arrivals = c.rng('commons.arrivals')
    out: dict = {'offered': 0, 'answered': 0, 'latencies': [], 'refused': 0, 'blocked': 0, 'gave_up': 0,
                 'failed': 0, 'rate': rate}
    day = (int(EPOCH * 1000) // DAY - 1) * DAY

    async def one(target: str) -> None:
        started = c.monotonic()
        measured = started >= warmup
        if measured:
            out['offered'] += 1
        req = {'tenant': TENANT, 'matchers': {}, 'start': day, 'end': day + HOUR - 1}
        try:
            await c.rpc(target, 'query', req, deadline)
            if measured:
                out['answered'] += 1
                out['latencies'].append(c.monotonic() - started)
        except RpcError as e:
            if measured:
                code = http_status(e)
                out['refused' if code == 429 else 'blocked' if code == 503 else 'failed'] += 1
        except (RpcTimeout, RpcUnavailable):
            if measured:
                out['gave_up'] += 1

    async def clients() -> None:
        n = 0
        while c.monotonic() < duration:
            await c.sleep(arrivals.expovariate(rate))
            c.spawn(one(frontends[n % k].rt.name), 'commons.query')
            n += 1
    c.spawn(clients(), 'commons.clients')
    w.run(until=duration + deadline + 1.0)
    out['measured'] = duration - warmup
    out['adaptive_blocked'] = sum(f.stats.get('adaptive_blocked', 0) for f in frontends)  # integer sum
    return out
