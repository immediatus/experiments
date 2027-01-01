"""Drivers and conditions of the shared media (modes design, Section 2).

The components never see a driver level: this module turns levels into the parameters and neighbouring
load a medium would meet in production, and into the margins the condition monitors sample.

Blocks bucket:
- `bucket.latency` (state): the store's service time per request, first-byte latency plus size over
  per-connection throughput. First-byte latency is lognormal around a median, multiplied by `factor`
  during degraded spells (Poisson starts at `degraded_rate`, exponential durations of mean
  `degraded_mean`), so slow requests come together, as an object store's slow periods do (audit E2).
  Drawn from the driver's own streams per bucket node.
- `bucket.load` (state): the other systems that share the bucket's prefixes, writing at a share of the
  prefix write limit as a Poisson stream from a 'neighbours' node. This is pooling, spec Section 4.1.
- condition: every prefix keeps at least one request of capacity (`bucket_capacity_margin`).

Every level is an Estimate until tied to evidence.
"""
from __future__ import annotations

import math
from typing import Any

from cairn.media.bucket import BucketClient, BucketError
from cairn.rt.api import RpcError, RpcTimeout
from cairn.rt.drivers import Driver

MEDIA_DRIVERS = (
    Driver('bucket.latency', ('state',), 'bucket', 'driver/bucket.latency',
           {0: None,
            1: {'median': 0.010, 'sigma': 0.3, 'throughput': 100e6,
                'degraded_rate': 1 / 3600, 'degraded_mean': 30.0, 'factor': 5.0},
            2: {'median': 0.020, 'sigma': 0.8, 'throughput': 80e6,
                'degraded_rate': 1 / 900, 'degraded_mean': 60.0, 'factor': 10.0},
            3: {'median': 0.050, 'sigma': 1.0, 'throughput': 50e6,
                'degraded_rate': 1 / 1800, 'degraded_mean': 120.0, 'factor': 10.0}},
           'estimate',
           "The object store's service time per request: a lognormal first-byte latency (median in seconds, "
           'log-standard-deviation), multiplied by `factor` in degraded spells, plus the size over '
           '`throughput` bytes per second.'),
    Driver('bucket.load', ('state',), 'bucket', 'driver/bucket.load',
           {0: None, 1: {'share': 0.10}, 2: {'share': 0.50}, 3: {'share': 0.95}},
           'estimate',
           "Neighbours on the bucket's prefixes, writing at `share` of the per-prefix write limit."),
)


def register_media_drivers(world: Any) -> None:
    """Register the media's exogenous drivers (MEDIA_DRIVERS) with `world`."""
    for driver in MEDIA_DRIVERS:
        world.drivers.register(driver)


def bucket_host(world: Any, name: str = 's3', zone: str = 'z0') -> Any:
    """A host named `name` in `zone` of `world` for a BucketServer. The bucket's service time (bucket.latency, and the
    server's own service-time model) already stands for the store's internal storage, so its host's disk device costs
    nothing; a second charge would count the store's latency twice."""
    world.disk_profile(None, host=name)
    return world.node(name, zone)


def bucket_options(world: Any, node: str) -> dict:
    """Keyword arguments for a BucketServer on `node`, at `world`'s current driver levels."""
    params = world.drivers.params('bucket.latency')
    if params is None:
        return {}
    rng = world.drivers.rng('bucket.latency', node)
    spells_rng = world.drivers.rng('bucket.latency', node, 'degraded')
    mu, sigma = math.log(params['median']), params['sigma']
    first = spells_rng.expovariate(params['degraded_rate'])
    spells = [(first, first + spells_rng.expovariate(1 / params['degraded_mean']))]

    def degraded(t: float) -> bool:
        while spells[-1][1] <= t:
            start = spells[-1][1] + spells_rng.expovariate(params['degraded_rate'])
            spells.append((start, start + spells_rng.expovariate(1 / params['degraded_mean'])))
        while len(spells) > 1 and spells[0][1] <= t:
            spells.pop(0)  # time only moves forward
        return spells[0][0] <= t < spells[0][1]

    def service_time(_rng: Any, op: str, size: int) -> float:
        first_byte = rng.lognormvariate(mu, sigma) * (params['factor'] if degraded(world.now()) else 1.0)
        return first_byte + size / params['throughput']
    return {'service_time': service_time}


def start_bucket_load(world: Any, server: Any, prefixes: list[str]) -> None:
    """Start the neighbours' writes on `prefixes` of `server`, if `world`'s load driver is on."""
    params = world.drivers.params('bucket.load')
    if params is None:
        return
    rate = params['share'] * server.rate_limits['write']
    rng = world.drivers.rng('bucket.load', server.rt.name)
    rt = world.node('neighbours')
    client = BucketClient(rt, server.rt.name, timeout=10.0)

    async def one(key: str) -> None:
        try:
            await client.put(key, b'')
        except (BucketError, RpcError, RpcTimeout):
            pass  # a neighbour's failures are its own; only the load it puts on the medium matters here

    async def load() -> None:
        i = 0
        while True:
            await rt.sleep(rng.expovariate(rate))
            i += 1
            rt.spawn(one('%s/neighbour-%d' % (prefixes[i % len(prefixes)], i)), 'put')
    rt.spawn(load(), 'load')


def bucket_capacity_margin(server: Any) -> float:
    """Requests of capacity left on the tightest prefix and class of `server`, minus the one the next request needs."""
    tokens = server.tokens()
    return min(tokens.values()) - 1.0 if tokens else 1.0
