"""Cairn v1: the assembly of one configuration file, in either runtime.

The configuration (`v1.json` beside this file) names every node with its role, zone and parameters, and
the workload: tenants, the writers that push them and the readers that query them. `start(rt, name, cfg)`
builds one node's component on a runtime, simulated or real; `deploy_sim` builds them all in a World, and
the supervisor starts one process per node in real mode. Every parameter not given takes its component's
default, which carries its Mimir flag name; an unknown role or parameter is refused.

Shared parameters:
- `cfg`: the version's configuration document, as `load` returns it
- `world`: the simulation World the nodes run in
- `rt`: the node's runtime, simulated or real
- `name`: the node's name, a key of `cfg['nodes']`
"""
from __future__ import annotations

import json
from typing import Any

from ..components.distributor import Distributor
from ..components.ingester import Ingester
from ..components.querier import Querier, Reader
from ..media.bucket import BucketServer
from ..media.kv import ConsensusServer
from ..workload import Tenant, Writer
from . import role_names

CONFIG = __file__[:-len('.py')] + '.json'  # v1.json beside this file
ORDER = ('consensus', 'bucket', 'ingester', 'distributor', 'querier', 'writer', 'reader')


def load(path: str = CONFIG) -> dict:
    """The configuration document at `path`, by default the JSON file beside this module."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def start(rt: Any, name: str, cfg: dict) -> Any:
    """Start node `name` of `cfg` on the runtime `rt` and return its component."""
    node = cfg['nodes'][name]
    role, params = node['role'], dict(node.get('params', {}))
    if role == 'consensus':
        return ConsensusServer(rt, **params)
    if role == 'bucket':
        return BucketServer(rt, **params)
    if role == 'ingester':
        return Ingester(rt, bucket=cfg['bucket'], kv=cfg['kv'], ring_key=cfg['ring_key'], zone=node.get('zone', ''), **params)
    if role == 'distributor':
        return Distributor(rt, kv=cfg['kv'], ring_key=cfg['ring_key'], **params)
    if role == 'querier':
        return Querier(rt, kv=cfg['kv'], bucket=cfg['bucket'], ring_key=cfg['ring_key'], **params)
    if role == 'writer':
        t = cfg['tenants'][node['tenant']]
        return Writer(rt, role_names(cfg, 'distributor'), Tenant(node['tenant'], t['active_series'], t.get('churn_per_h', 0.0)), **params)
    if role == 'reader':
        return Reader(rt, role_names(cfg, 'querier'), node['tenant'], **params)
    raise ValueError('unknown role %r for node %s' % (role, name))


def deploy_sim(world: Any, cfg: dict) -> dict[str, Any]:
    """Every node of the configuration as a host of `world`, infrastructure first, each under the kubelet's
    restart policy (Always): a killed process starts again on its disk, and the returned map follows."""
    return deploy(world, cfg, start, ORDER)


def deploy(world: Any, cfg: dict, starter: Any, order: tuple[str, ...]) -> dict[str, Any]:
    """deploy_sim for any version: its `start` and its role order.

    `starter` is that version's `start`, and `order` lists its roles in the order they start."""
    unknown = sorted(n for n, node in cfg['nodes'].items() if node['role'] not in order)
    if unknown:
        raise ValueError('unknown role %r for node %s' % (cfg['nodes'][unknown[0]]['role'], unknown[0]))
    names = sorted(cfg['nodes'], key=lambda n: (order.index(cfg['nodes'][n]['role']), n))
    nodes: dict[str, Any] = {}
    for n in names:
        async def main(rt: Any, n: str = n) -> None:
            nodes[n] = starter(rt, n, cfg)
        world.restart_policy(n, main)
        nodes[n] = starter(world.node(n, cfg['nodes'][n].get('zone', 'z0')), n, cfg)
    return nodes
