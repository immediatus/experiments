"""dskit's `multi` KV client: one ring key held in two stores while a deployment moves from one to the other.

Mimir documents the move from Consul to memberlist in steps (its jsonnet's multikv_* settings): start every process
with both stores and Consul primary, mirror writes, switch the primary, stop mirroring, restart on memberlist alone.
The steps between the two restarts are changes of the overrides, so each process takes them when it rereads its file,
and for a while the processes of one ring read and write different stores. Mirroring is what joins the two meanwhile:
- *Reads, watches and check-and-sets use the primary.* A check-and-set reads the primary when it starts and ends there
  even if the primary changes meanwhile. A watch is cancelled by a switch and starts again on the new primary.
- *The mirror write* follows a check-and-set that wrote something, with the value written, before the call returns. It
  has `mirror-timeout` (2 s), and a failure is counted, not raised. Each store takes it its own way (`overwrite`): Consul
  replaces what it held, memberlist merges and turns what is missing into tombstones.
- *Settings.* `multi_kv_config` has `primary` and `mirror_enabled`; an absent one changes nothing, so taking the section
  out of the file leaves a running process as it is, while a process that starts then follows its flags. A store the
  process does not have is ignored (dskit logs it).

The metrics count and time the mirror write as a CAS of its own, as dskit does, without dskit's `role` label.
"""
from __future__ import annotations

from typing import Any, Callable

from cairn.media.kv import CasFailed
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable

MIRROR_TIMEOUT = 2.0  # -<prefix>multi.mirror-timeout


class MultiClient:
    """The KV surface (`get`, `cas`, `watch_key`) over two stores, one of them primary."""

    def __init__(self, rt: Any, stores: dict[str, Any], primary: str, mirror_enabled: bool = False,
                 mirror_timeout: float = MIRROR_TIMEOUT):
        if len(stores) != 2 or primary not in stores:
            raise ValueError('a multi client needs two stores and one of them as primary: %s, primary %s'
                             % (sorted(stores), primary))
        self.rt, self.stores = rt, dict(stores)
        self.primary, self.mirror_enabled, self.mirror_timeout = primary, mirror_enabled, mirror_timeout
        self._watches: list[tuple[str, Any, Any]] = []  # store, task, its done event
        self._export_primary()
        self._export_mirror()

    def apply(self, cfg: dict) -> None:
        """Take the overrides' `multi_kv_config`."""
        mirror, primary = cfg.get('mirror_enabled'), cfg.get('primary')
        if mirror is not None:
            self.mirror_enabled = bool(mirror)
            self._export_mirror()
        if primary in self.stores and primary != self.primary:
            old, self.primary = self.primary, primary
            for store, task, done in list(self._watches):
                if store == old:
                    task.cancel()
                    done.set()  # a task cancelled before its first step runs no cleanup
            self._export_primary()

    async def get(self, key: str) -> Any:
        return await self.stores[self.primary].get(key)

    async def cas(self, key: str, fn: Callable[[Any], Any]) -> None:
        primary, written = self.primary, [None]

        def update(value: Any) -> Any:
            written[0] = fn(value)
            return written[0]
        await self.stores[primary].cas(key, update)
        if written[0] is not None and self.mirror_enabled:
            await self._mirror(primary, key, written[0])

    async def _mirror(self, primary: str, key: str, value: Any) -> None:
        other = next(name for name in self.stores if name != primary)
        self.rt.metric('multikv_mirror_writes_total', 1)
        try:
            await self.stores[other].overwrite(key, value, self.mirror_timeout)
        except (CasFailed, RpcError, RpcTimeout, RpcUnavailable):
            self.rt.metric('multikv_mirror_write_errors_total', 1)

    async def watch_key(self, key: str, fn: Callable[[Any], bool]) -> None:
        """Call `fn` with each new value of the primary until it returns False."""
        while True:
            store, done, ended = self.primary, self.rt.event(), []

            async def run(store: str = store, done: Any = done, ended: list = ended) -> None:
                try:
                    await self.stores[store].watch_key(key, fn)
                    ended.append(None)
                except Exception as e:  # noqa: BLE001 - raised again in the caller's task
                    ended.append(e)
                finally:
                    done.set()
            entry = (store, self.rt.spawn(run(), 'multikv-watch'), done)
            self._watches.append(entry)
            try:
                await done.wait()
            finally:
                entry[1].cancel()
                self._watches.remove(entry)
            if ended:
                if ended[0] is not None:
                    raise ended[0]
                return

    def _export_primary(self) -> None:
        for name in self.stores:
            self.rt.metric('multikv_primary_store', int(name == self.primary), store=name)

    def _export_mirror(self) -> None:
        self.rt.metric('multikv_mirror_enabled', int(self.mirror_enabled))


def multi_kv(stores: dict[str, Any], overrides: Any, primary: str, mirror_enabled: bool = False,
             mirror_timeout: float = MIRROR_TIMEOUT) -> Callable[[Any], MultiClient]:
    """The components' `kv(rt)` parameter: each call makes a client over this process's `stores`, started on `primary`
    with mirroring `mirror_enabled` and `mirror_timeout`, and kept in step with the process's `overrides`."""
    def make(rt: Any) -> MultiClient:
        client = MultiClient(rt, stores, primary, mirror_enabled, mirror_timeout)
        overrides.runtime_config.subscribe(lambda old, new: client.apply(overrides.multi_kv()))
        return client
    return make
