"""The runtime overrides: one document every process of the deployment rereads while it runs.

Two delays separate a change from a process that obeys it, and each process has its own pair:
- ConfigMap: the kubelet projects the document into a pod's volume when it next syncs that pod. A healthy pod is
  synced again after `syncFrequency` (1 m) stretched by a random factor of up to one half (kubelet v1.34,
  pod_workers.go: wait.Jitter(resyncInterval, 0.5)). The kubelet watches ConfigMaps by default, so its copy of
  the document is current at each sync.
- RuntimeConfig: the process rereads the file on a ticker of `-runtime-config.reload-period` (10 s) that starts
  when it does, as dskit's runtimeconfig manager does at Mimir 3.2.7's pin.
Nothing tells the writer of a change who has applied it.

Left out: the extra sync a container's restart or a pod event triggers, the watch's own delay (milliseconds), and
the disk error a projection can meet. The document is JSON here and YAML in Mimir, merged from several files there.

  ConfigMap(world, name, content): .mount(node), .publish(content) -> version, .publish_raw(bytes) -> version
  RuntimeConfig(rt): await .start(), .current(), .subscribe(fn(old, new))
  Overrides(runtime_config, defaults): .get(tenant, name), .multi_kv()
  tenant_classes(scale), assign_class(active_series, classes)
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Callable

from cairn.media.sync import Ticker
from cairn.rt.api import DiskError

PATH = '/etc/mimir/runtime.json'
SYNC_FREQUENCY = 60.0  # kubelet syncFrequency, default 1m
SYNC_JITTER = 0.5      # kubelet workerResyncIntervalJitterFactor
RELOAD_PERIOD = 10.0   # -runtime-config.reload-period


class ConfigMap:
    """One ConfigMap and the kubelets that project it into the pods mounting it."""

    def __init__(self, world: Any, name: str, content: dict, path: str = PATH):
        self.world, self.name, self.path = world, name, path
        self.version, self.data = 1, _encode(content)
        self._mounts: dict[str, int] = {}  # each mounted node and the generation of its sync loop
        self._generation = 0

    def publish(self, content: dict) -> int:
        """Replace the document; returns its new version. No pod sees it before its next sync."""
        return self.publish_raw(_encode(content))

    def publish_raw(self, data: bytes) -> int:
        self.version, self.data = self.version + 1, bytes(data)
        return self.version

    def mount(self, node: str) -> None:
        """Create the volume with the document as it is now, and keep it in step at each sync of the pod.
        Mounting again, as a pod started anew on its host does, refreshes the file and keeps the sync's phase."""
        self._project(node)
        if node not in self._mounts:
            self._generation += 1
            self._mounts[node] = self._generation
            self._arm(node, self._generation, self.world.nodes[node].rng('kubelet.sync'))

    def unmount(self, node: str) -> None:
        """The pod is deleted for good: its volume is no longer kept in step."""
        self._mounts.pop(node, None)

    def _arm(self, node: str, generation: int, draw: Any) -> None:
        """Schedule the next sync of one mount; a sync left from an earlier mount of the same node stops there."""
        def sync() -> None:
            if self._mounts.get(node) != generation:
                return
            self._project(node)
            self._arm(node, generation, draw)
        self.world.after(SYNC_FREQUENCY * (1.0 + SYNC_JITTER * draw.random()), sync)

    def _project(self, node: str) -> None:
        self.world.disks[node].write(self.path, self.data)


class RuntimeConfig:
    """One process's copy of the document, reread on its own ticker."""

    def __init__(self, rt: Any, path: str = PATH, reload_period: float = RELOAD_PERIOD):
        self.rt, self.path, self.reload_period = rt, path, reload_period
        self._config: dict | None = None
        self._hash = ''
        self._loaded: int | None = None
        self._listeners: list[Callable[[dict | None, dict], None]] = []

    def subscribe(self, fn: Callable[[dict | None, dict], None]) -> None:
        """Call fn(old, new) on every applied change, the first load included (old is None there). A subscriber
        that comes after the first load gets the current configuration at once."""
        self._listeners.append(fn)
        if self._config is not None:
            fn(None, self._config)

    def current(self) -> dict:
        if self._config is None:
            raise RuntimeError('%s reads its runtime config before start' % self.rt.name)
        return self._config

    async def start(self) -> None:
        """Load once, then reread on the ticker. A process whose first load fails does not start."""
        error = await self._load()
        if error:
            raise ValueError('failed to load runtime config: ' + error)
        self.rt.spawn(self._loop(), 'runtime-config')

    async def _loop(self) -> None:
        ticker = Ticker(self.rt, self.reload_period, self.rt.monotonic() + self.reload_period)
        while True:
            await ticker.wait()
            await self._load()  # a failure is reported and the last good configuration stays

    async def _load(self) -> str:
        """Read the file and apply it if it changed; returns why it did not load, or ''."""
        self.rt.touch('overrides:' + self.path, 'read')
        try:
            data = await self.rt.disk.read(self.path)
        except DiskError as e:
            return self._report(0, str(e))
        digest = hashlib.sha256(data).hexdigest()
        if digest == self._hash:
            return self._report(1)
        try:
            new = json.loads(data)
        except ValueError as e:
            return self._report(0, str(e))
        if not isinstance(new, dict):
            return self._report(0, 'the document is not a mapping')
        old, self._config, self._hash = self._config, new, digest
        for fn in list(self._listeners):
            fn(old, new)
        self.rt.metric('cortex_runtime_config_hash', 1, sha256=digest)
        return self._report(1)

    def _report(self, loaded: int, error: str = '') -> str:
        if loaded != self._loaded:
            self._loaded = loaded
            self.rt.metric('cortex_runtime_config_last_reload_successful', loaded)
        return error


class Overrides:
    """Per-tenant limits: the tenant's override where the document has one, the flag's default elsewhere. A process
    started without the file (`runtime_config` None) has only its flags."""

    def __init__(self, runtime_config: RuntimeConfig | None, defaults: dict[str, Any]):
        self.runtime_config, self.defaults = runtime_config, dict(defaults)

    def get(self, tenant: str, name: str) -> Any:
        default = self.defaults[name]  # an unknown limit is an error, override or not
        if self.runtime_config is None:
            return default
        return self.runtime_config.current().get('overrides', {}).get(tenant, {}).get(name, default)

    def multi_kv(self) -> dict:
        return self.runtime_config.current().get('multi_kv_config', {})


# Mimir 3.2.7's jsonnet: series, samples/s and burst of each class, and the least store-gateways and rulers a tenant
# of the class is sharded over (extra small has the shuffle-sharding defaults).
_CLASSES = {
    'extra_small': (150_000, 10_000, 200_000, 3, 2),
    'medium_small': (300_000, 30_000, 300_000, 3, 2),
    'small': (1_000_000, 100_000, 1_000_000, 6, 2),
    'medium': (3_000_000, 350_000, 3_500_000, 9, 2),
    'big': (6_000_000, 700_000, 7_000_000, 12, 3),
    'super': (12_000_000, 1_500_000, 15_000_000, 18, 6),
}
SERIES_PER_INGESTER = 100_000  # the jsonnet's target after replication
REPLICATION = 3
UTILIZATION = 0.5              # target_utilization_percentage: a tenant's use of its series limit


def tenant_classes(scale: float = 1e-3) -> dict[str, dict[str, float]]:
    """The classes with their counts scaled. The target of series per ingester scales with them, so no shard
    depends on the scale."""
    out = {}
    for name, (series, rate, burst, store_gateways, rulers) in _CLASSES.items():
        share = series * REPLICATION * UTILIZATION / SERIES_PER_INGESTER
        out[name] = {'series': _count(series * scale), 'rate': _count(rate * scale), 'burst': _count(burst * scale),
                     'ingester_shard': max(3, 3 * math.ceil(share / 3)),
                     'store_gateway_shard': store_gateways, 'ruler_shard': rulers}
    return out


def assign_class(active_series: int, classes: dict[str, dict[str, float]]) -> str:
    """The smallest of `classes` that a tenant's `active_series` fill to at most the jsonnet's utilization."""
    for name, limits in classes.items():
        if active_series <= UTILIZATION * limits['series']:
            return name
    raise ValueError('%d active series fit no class' % active_series)


def _count(x: float) -> float:
    return round(x, 6)  # 150,000 x 1e-3 is 150, not 150.00000000000003


def _encode(content: dict) -> bytes:
    return json.dumps(content, sort_keys=True).encode()
