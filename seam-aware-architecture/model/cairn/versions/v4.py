"""Cairn v4: v3 plus Mimir 3.2.7's three block caches and the ruler (spec Section 4, row v4), in simulation.

The configuration (`v4.json` beside this file) is v3's with:
- three memcached clusters, as Mimir's jsonnet deploys them: `chunks-cache1`-`3` (`memcached`: 6 GiB,
  `-I 1m`), `index-cache1`-`3` (`memcached-index-queries`: 1 GiB, `-I 5m`) and `metadata-cache1`-`3`
  (`memcached-metadata`: 512 MiB, `-I 1m`);
- store-gateways using all three; queriers using the metadata cache;
- two rulers with their own rules bucket (`s3-rules`), evaluating internally. Their
  embedded queriers read the store-gateways through the metadata cache, and their rule store caches in
  the metadata cluster too;
- a rules loader, which writes each tenant's rule groups (`rules` in the configuration) straight to the
  rules bucket at start. `mimirtool rules sync` would send them through the ruler's API, which the
  model leaves out; at start nothing is cached yet, so the rulers' first syncs read the same groups.
Every role v3 has is started by v3's `start`.

Shared parameters:
- `cfg`: the version's configuration document, as `load` returns it
- `world`: the simulation World the nodes run in
- `rt`: the node's runtime, simulated or real
- `name`: the node's name, a key of `cfg['nodes']`
"""
from __future__ import annotations

import json
from typing import Any

from ..components.ruler import Ruler, rule_group_key
from ..media.bucket import BucketClient, BucketError
from ..media.cache import CacheServer
from ..media.kv import Backoff
from ..rt.api import RpcError, RpcTimeout, RpcUnavailable
from . import v1, v3

CONFIG = __file__[:-len('.py')] + '.json'  # v4.json beside this file
CACHE_ROLES = ('chunks-cache', 'index-cache', 'metadata-cache')
ORDER = ('consensus', 'bucket', 'results-cache', *CACHE_ROLES, 'rules-loader', 'ingester', 'distributor',
         'compactor', 'store-gateway', 'query-scheduler', 'querier', 'query-frontend', 'ruler', 'writer', 'reader')


def load(path: str = CONFIG) -> dict:
    """The configuration document at `path`, by default the JSON file beside this module."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class RulesLoader:
    """Writes every rule group of the configuration to the rules bucket, retrying each until it is stored."""

    def __init__(self, rt: Any, bucket: str, rules: dict[str, list[dict]]):
        self.rt, self.rules = rt, rules
        self.bucket = BucketClient(rt, bucket, 30.0)
        self.stats = {'written': 0, 'failures': 0}
        rt.spawn(self._run(), 'rules-loader')

    async def _run(self) -> None:
        for tenant in sorted(self.rules):
            for group in self.rules[tenant]:
                backoff = Backoff(self.rt.rng('rules-loader'), 1.0, 30.0)
                key = rule_group_key(tenant, group['namespace'], group['name'])
                while True:
                    try:
                        await self.bucket.put(key, json.dumps(group, sort_keys=True).encode())
                        break
                    except (BucketError, RpcError, RpcTimeout, RpcUnavailable):
                        self.stats['failures'] += 1
                        await self.rt.sleep(backoff.next_delay())
                self.stats['written'] += 1


def start(rt: Any, name: str, cfg: dict) -> Any:
    """Start node `name` of `cfg` on the runtime `rt` and return its component."""
    node = cfg['nodes'][name]
    role, params = node['role'], dict(node.get('params', {}))
    if role in CACHE_ROLES:
        return CacheServer(rt, **params)
    if role == 'rules-loader':
        return RulesLoader(rt, cfg['rules_bucket'], cfg['rules'])
    if role == 'ruler':
        querier = dict(params.pop('querier', {}), ring_key=cfg['ring_key'])
        distributor = dict(params.pop('distributor', {}), ring_key=cfg['ring_key'])
        return Ruler(rt, cfg['kv'], cfg['rules_bucket'], cfg['bucket'], instance_id=name,
                     querier=querier, distributor=distributor, **params)
    return v3.start(rt, name, cfg)


def deploy_sim(world: Any, cfg: dict) -> dict[str, Any]:
    """Every node as a host of `world`, infrastructure first, each under the kubelet's restart policy."""
    return v1.deploy(world, cfg, start, ORDER)
