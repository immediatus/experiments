"""Cairn v2: v1 plus a compactor and store-gateways (spec Section 4, row v2), in simulation.

The configuration (`v2.json` beside this file) is v1's with one compactor (`compactor1`), three store-gateways
(`sg1`-`sg3`) on their own ring, and queriers that read blocks through the store-gateways and the bucket
index (`store_gateways: true`). Every role v1 has is started by v1's `start`; the store-gateways' ring
lives on the same consensus store as the ingesters', under its own key.

Shared parameters:
- `cfg`: the version's configuration document, as `load` returns it
- `world`: the simulation World the nodes run in
- `rt`: the node's runtime, simulated or real
- `name`: the node's name, a key of `cfg['nodes']`
"""
from __future__ import annotations

import json
from typing import Any

from ..components.compactor import Compactor
from ..components.store_gateway import StoreGateway
from . import v1

CONFIG = __file__[:-len('.py')] + '.json'  # v2.json beside this file
ORDER = ('consensus', 'bucket', 'ingester', 'distributor', 'compactor', 'store-gateway', 'querier', 'writer', 'reader')


def load(path: str = CONFIG) -> dict:
    """The configuration document at `path`, by default the JSON file beside this module."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def start(rt: Any, name: str, cfg: dict) -> Any:
    """Start node `name` of `cfg` on the runtime `rt` and return its component."""
    node = cfg['nodes'][name]
    role, params = node['role'], dict(node.get('params', {}))
    if role == 'compactor':
        return Compactor(rt, bucket=cfg['bucket'], **params)
    if role == 'store-gateway':
        return StoreGateway(rt, cfg['kv'], cfg['bucket'], instance_id=name, **params)
    return v1.start(rt, name, cfg)


def deploy_sim(world: Any, cfg: dict) -> dict[str, Any]:
    """Every node as a host of `world`, infrastructure first, each under the kubelet's restart policy."""
    return v1.deploy(world, cfg, start, ORDER)
