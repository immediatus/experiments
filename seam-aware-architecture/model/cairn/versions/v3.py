"""Cairn v3: v2 plus a query-frontend, a query-scheduler and a results cache (spec Section 4, row v3), in
simulation.

The configuration (`v3.json` beside this file) is v2's with two query-frontends (`qf1`, `qf2`), two
query-schedulers (`qs1`, `qs2`) and three results-cache memcacheds (`results-cache1`-`3`, Mimir jsonnet's
`memcached-frontend`: 3 replicas, `-m 1024 -I 25m`). Queriers pull work from both schedulers
(`schedulers`), and readers query the frontends, which reach the schedulers by a static list.
Every role v2 has is started by v2's `start`.

Shared parameters:
- `cfg`: the version's configuration document, as `load` returns it
- `world`: the simulation World the nodes run in
- `rt`: the node's runtime, simulated or real
- `name`: the node's name, a key of `cfg['nodes']`
"""
from __future__ import annotations

import json
from typing import Any

from ..components.frontend import Frontend
from ..components.querier import Reader
from ..components.scheduler import Scheduler
from ..media.cache import CacheServer
from . import role_names, v1, v2

CONFIG = __file__[:-len('.py')] + '.json'  # v3.json beside this file
ORDER = ('consensus', 'bucket', 'results-cache', 'ingester', 'distributor', 'compactor', 'store-gateway',
         'query-scheduler', 'querier', 'query-frontend', 'writer', 'reader')


def load(path: str = CONFIG) -> dict:
    """The configuration document at `path`, by default the JSON file beside this module."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def start(rt: Any, name: str, cfg: dict) -> Any:
    """Start node `name` of `cfg` on the runtime `rt` and return its component."""
    node = cfg['nodes'][name]
    role, params = node['role'], dict(node.get('params', {}))
    if role == 'results-cache':
        return CacheServer(rt, **params)
    if role == 'query-scheduler':
        return Scheduler(rt, **params)
    if role == 'query-frontend':
        return Frontend(rt, role_names(cfg, 'query-scheduler'), results_cache=role_names(cfg, 'results-cache'), **params)
    if role == 'reader':
        return Reader(rt, role_names(cfg, 'query-frontend'), node['tenant'], **params)
    return v2.start(rt, name, cfg)


def deploy_sim(world: Any, cfg: dict) -> dict[str, Any]:
    """Every node as a host of `world`, infrastructure first, each under the kubelet's restart policy."""
    return v1.deploy(world, cfg, start, ORDER)
