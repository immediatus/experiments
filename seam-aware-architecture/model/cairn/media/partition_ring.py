"""The partition ring: dskit's partition ring descriptor, its reads and its gossip merge, as Mimir 3.2.7 vendors them.

Ingest storage moves the write path from instances to partitions of a log. The partition ring is the key-value
entry that says which partitions exist, in which state, and which ingesters own each. Read from dskit's
`ring/partition_ring.go`, `partition_ring_model.go`, `spread_minimizing_token_generator.go`, `util.go` and
`shard/shard.go` at the commit Mimir 3.2.7 vendors:

**The entry.** `{'partitions': {id: partition}, 'owners': {owner: owner}}`. A partition has its id, 512 tokens, a
state (PENDING, ACTIVE, INACTIVE; DELETED only as a gossip tombstone) and the whole second its state last changed.
An owner names the partition it owns, its state (active or deleted) and the whole second it was last updated.
Partition ids are string keys, since every value crosses the media as JSON.

**Tokens.** A partition's tokens depend on its id alone: they are fixed when it is created and never merged.
dskit generates them with its spread-minimizing generator for (id, zone 0): partition 0 takes 512 evenly
spaced tokens, and each later partition i takes its 512 one at a time, each out of the largest range of the
partition that owns the most, sized so that partitions 0 to i end with equal shares. Every token is a
multiple of 8, the generator's maximum zone count.

**Lookup.** A key goes to the first token strictly greater than it, wrapping, and walks on to the first token
of an ACTIVE partition.

**Shuffle sharding.** A tenant's shard is drawn by a generator seeded with md5(tenant): each draw lands on a
token and walks clockwise to a partition not yet taken or excluded. PENDING partitions are excluded. An
ACTIVE partition fills a place. With a lookback, a partition whose state changed within it is included and
does not fill a place, so the walk goes on to the one that held the place before; an INACTIVE partition
outside the lookback is excluded. A size of zero or at least the number of partitions takes them all.

**The merge (gossip).** Per partition, the strictly newer state timestamp wins, and at equal timestamps
DELETED wins; tokens are never merged. Per owner, the same with the update timestamp. A merge from a local
CAS marks every partition and owner missing from the new value as deleted, stamped now. Tombstones older than
the limit are dropped, and readers never see them.

Stand-ins: Go's math/rand is splitmix64 seeded from the same md5, as in
the instance ring, so a tenant's shard is a different draw from Mimir's with the same properties. The token
generator is dskit's own algorithm, priority queues and tie order included. The state-change lock
(`StateChangeLocked`) is not modelled.
"""
from __future__ import annotations

import bisect
import functools
import heapq
import math
import re
from typing import Any, Callable

from cairn.media.kv import CasFailed
from cairn.media.ring import SplitMix64, shuffle_shard_seed
from cairn.media.sync import Ticker
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable

PENDING, ACTIVE, INACTIVE, DELETED = 'PENDING', 'ACTIVE', 'INACTIVE', 'DELETED'
OWNER_ACTIVE, OWNER_DELETED = 'OwnerActive', 'OwnerDeleted'
UINT32 = 2 ** 32
TOKENS_PER_PARTITION = 512   # dskit optimalTokensPerInstance
MAX_ZONES = 8                # dskit maxZonesCount
KEY = 'collectors/ingester-partitions'   # Mimir's PartitionRingKey under the memberlist prefix
ALLOWED = {PENDING: (ACTIVE, INACTIVE), ACTIVE: (INACTIVE,), INACTIVE: (ACTIVE,)}   # dskit allowedPartitionStateChanges
CLEAN = {PENDING: 'Pending', ACTIVE: 'Active', INACTIVE: 'Inactive'}   # PartitionState.CleanName
_KV_ERRORS = (CasFailed, RpcError, RpcTimeout, RpcUnavailable)


def _distance(prev: int, token: int) -> int:
    """dskit's tokenDistance: the size of the range (prev, token], a whole circle when they are equal."""
    return token - prev if prev < token else UINT32 - prev + token


def _new_token(prev: int, opt: int) -> int:
    """dskit's calculateNewToken for zone 0: `opt` past `prev`, wrapping below the top multiple of 8."""
    top = UINT32 - MAX_ZONES
    return opt - (top - prev) if top - prev < opt else prev + opt


@functools.lru_cache(maxsize=None)
def _tokens_up_to(last: int) -> tuple[tuple[int, ...], ...]:
    """Tokens of partitions 0..last, each tuple sorted: dskit's generateTokensByInstanceID for zone 0.

    Each queue is a heap on (-ownership, -key), which is dskit's order: the largest ownership first and, at
    equal ownership, the larger key (token or partition id)."""
    step = (UINT32 // TOKENS_PER_PARTITION // MAX_ZONES) * MAX_ZONES
    first = [k * step for k in range(TOKENS_PER_PARTITION)]
    out = [first]
    token_queues = [[[-_distance(first[k - 1], t), -t, t, first[k - 1]] for k, t in enumerate(first)]]
    heapq.heapify(token_queues[0])
    owners = [[-float(sum(-e[0] for e in token_queues[0])), 0]]   # integer sum; [-ownership, -id]
    for i in range(1, last + 1):
        target = UINT32 / (i + 1)
        owned, mine, ignored, queue = 0.0, [], [], []
        while len(mine) < TOKENS_PER_PARTITION:
            opt = int(target - owned) // (TOKENS_PER_PARTITION - len(mine)) // MAX_ZONES * MAX_ZONES
            if not owners or -owners[0][0] <= opt:
                raise ValueError('partition %d: no partition can give a range of %d' % (i, opt))
            top = owners[0]
            tokens = token_queues[-top[1]]
            own, _, token, prev = tokens[0]
            own = -own
            if own <= opt:
                ignored.append(heapq.heappop(owners))
                continue
            new = _new_token(prev, opt)
            mine.append(new)
            heapq.heappush(queue, [-_distance(prev, new), -new, new, prev])
            left = _distance(new, token)
            owned += own - left
            heapq.heapreplace(tokens, [-left, -token, token, new])
            heapq.heapreplace(owners, [top[0] + own - left, top[1]])
        out.append(sorted(mine))
        for entry in ignored:
            heapq.heappush(owners, entry)
        token_queues.append(queue)
        heapq.heappush(owners, [-owned, -i])
    return tuple(tuple(t) for t in out)


def spread_minimizing_tokens(partition: int, zone: int = 0, count: int = TOKENS_PER_PARTITION) -> list[int]:
    """The `count` tokens of `partition` in `zone`, sorted (see the module docstring). Partitions use zone 0."""
    if zone != 0 or count != TOKENS_PER_PARTITION:
        raise ValueError('partitions use zone 0 and 512 tokens')
    return list(_tokens_up_to(partition)[partition])


class PartitionRing:
    """One snapshot of the partition ring, with dskit's PartitionRing read methods."""

    def __init__(self, desc: dict | None):
        desc = desc or {}
        self.desc = {'partitions': {k: dict(v) for k, v in (desc.get('partitions') or {}).items()
                                    if v['state'] != DELETED},
                     'owners': {k: dict(v) for k, v in (desc.get('owners') or {}).items()
                                if v['state'] != OWNER_DELETED}}
        self.parts = {int(k): v for k, v in self.desc['partitions'].items()}
        pairs = sorted((t, p) for p, v in self.parts.items() for t in v['tokens'])
        self.tokens = [t for t, _ in pairs]
        self.token_partition = [p for _, p in pairs]
        self.active = sorted(p for p, v in self.parts.items() if v['state'] == ACTIVE)

    def partition_ids(self) -> list[int]:
        return sorted(self.parts)

    def active_partition_ids(self) -> list[int]:
        return list(self.active)

    def state(self, partition: int) -> str:
        return self.parts[partition]['state']

    def owners(self, partition: int) -> list[str]:
        return sorted(o for o, v in self.desc['owners'].items() if v['partition'] == partition)

    def active_partition_for_key(self, key: int) -> int:
        """The partition of the first ACTIVE token strictly after `key`, wrapping."""
        n = len(self.tokens)
        start = bisect.bisect_right(self.tokens, key) % n if n else 0
        for k in range(n):
            p = self.token_partition[(start + k) % n]
            if self.parts[p]['state'] == ACTIVE:
                return p
        raise LookupError('no active partition found')

    def shuffle_shard_size(self, size: int) -> int:
        """The number of partitions a shard of `size` has: the active ones when size is 0 or too large."""
        return len(self.active) if size <= 0 or size > len(self.active) else size

    def shuffle_shard(self, identifier: str, size: int) -> 'PartitionRing':
        return self._shard(identifier, size, None)

    def shuffle_shard_with_lookback(self, identifier: str, size: int, lookback: float, now: float) -> 'PartitionRing':
        """The shard for reads: as shuffle_shard, plus every partition whose state changed since now - lookback."""
        return self._shard(identifier, size, int(now - lookback) if lookback > 0 else None)

    def _shard(self, identifier: str, size: int, since: int | None) -> 'PartitionRing':
        if size <= 0 or size >= len(self.parts):
            size = len(self.parts)
        rng = SplitMix64(shuffle_shard_seed(identifier, ''))
        n = len(self.tokens)
        result: set[int] = set()
        exclude: set[int] = set()
        while len(result) < size:
            start = bisect.bisect_right(self.tokens, rng.uint32()) % n if n else 0
            found = False
            for k in range(n):
                p = self.token_partition[(start + k) % n]
                if p in result or p in exclude:
                    continue
                part = self.parts[p]
                if part['state'] == PENDING:
                    exclude.add(p)
                    continue
                within = since is not None and part['state_timestamp'] >= since
                include = part['state'] == ACTIVE or within
                (result if include else exclude).add(p)
                if within:
                    size += 1
                if include and not within:
                    found = True
                    break
            if not found:
                break
        keep = {str(p) for p in result}
        return PartitionRing({'partitions': {k: v for k, v in self.desc['partitions'].items() if k in keep},
                              'owners': {o: v for o, v in self.desc['owners'].items() if str(v['partition']) in keep}})


class PartitionCodec:
    """The partition ring descriptor as a gossip value: dskit's PartitionRingDesc Merge, MergeContent and
    RemoveTombstones."""

    def __init__(self, now: Callable[[], float]):
        self.now = now

    def merge(self, local: dict | None, incoming: dict, local_cas: bool = False) -> tuple[dict, dict | None]:
        """Merge an incoming partition ring descriptor into the local one, partition by partition and owner by owner,
        by dskit's rule: a strictly newer timestamp wins and at equal timestamps a deletion wins. A local CAS
        (`local_cas`) also marks deleted what the incoming value lacks. Returns the merged descriptor and the
        changes to gossip, or None when nothing changed."""
        parts = {k: dict(v) for k, v in ((local or {}).get('partitions') or {}).items()}
        owners = {k: dict(v) for k, v in ((local or {}).get('owners') or {}).items()}
        changed_p: list[str] = []
        changed_o: list[str] = []
        for k, other in sorted((incoming.get('partitions') or {}).items()):
            this = parts.get(k)
            if this is None:
                parts[k] = dict(other, tokens=list(other['tokens']))
                changed_p.append(k)
            elif _newer(other['state_timestamp'], this['state_timestamp'], other['state'] == DELETED,
                        this['state'] == DELETED):
                parts[k] = dict(this, state=other['state'], state_timestamp=other['state_timestamp'])
                changed_p.append(k)
        if local_cas:
            for k in sorted(parts):
                if k not in (incoming.get('partitions') or {}) and parts[k]['state'] != DELETED:
                    parts[k] = dict(parts[k], state=DELETED, state_timestamp=int(self.now()))
                    changed_p.append(k)
        for k, other in sorted((incoming.get('owners') or {}).items()):
            this = owners.get(k, {'updated_timestamp': 0, 'state': None})
            if _newer(other['updated_timestamp'], this['updated_timestamp'], other['state'] == OWNER_DELETED,
                      this['state'] == OWNER_DELETED):
                owners[k] = dict(other)
                changed_o.append(k)
        if local_cas:
            for k in sorted(owners):
                if k not in (incoming.get('owners') or {}) and owners[k]['state'] != OWNER_DELETED:
                    owners[k] = dict(owners[k], state=OWNER_DELETED, updated_timestamp=int(self.now()))
                    changed_o.append(k)
        merged = {'partitions': parts, 'owners': owners}
        if not changed_p and not changed_o:
            return merged, None
        return merged, {'partitions': {k: dict(parts[k]) for k in changed_p},
                        'owners': {k: dict(owners[k]) for k in changed_o}}

    @staticmethod
    def content(change: dict) -> set[str]:
        return set(change.get('partitions') or {}) | set(change.get('owners') or {})

    @staticmethod
    def remove_tombstones(value: dict, limit: float | None) -> dict:
        """Drop deleted partitions and owners stamped before `limit` (wall seconds), or all of them when None."""
        def old(ts: int) -> bool:
            return limit is None or ts < limit
        return {'partitions': {k: v for k, v in (value.get('partitions') or {}).items()
                               if not (v['state'] == DELETED and old(v['state_timestamp']))},
                'owners': {k: v for k, v in (value.get('owners') or {}).items()
                           if not (v['state'] == OWNER_DELETED and old(v['updated_timestamp']))}}


def _newer(other_ts: int, this_ts: int, other_deleted: bool, this_deleted: bool) -> bool:
    """dskit's rule: a strictly newer timestamp wins, and at equal timestamps a deletion wins."""
    return other_ts > this_ts or (other_ts == this_ts and other_deleted and not this_deleted)


# --- the lifecycler and the watcher -----------------------------------------------------------

def effective_write_shard_size(read: int, write: int) -> int:
    """Mimir's EffectiveIngestionPartitionsTenantWriteShardSize: the write shard size clamped to the read shard
    size, or the read shard size when the write one is unset (0 means every active partition)."""
    return read if write <= 0 else (read if 0 < read < write else write)


def partition_of(name: str) -> int:
    """Mimir's IngesterPartitionID: the number at the end of the instance name (`-([0-9]+)$`)."""
    m = re.search(r'-([0-9]+)$', name)
    if not m:
        raise ValueError('ingester ID %s does not match regular expression "-([0-9]+)$"' % name)
    return int(m.group(1))


def _desc(value: Any) -> dict:
    value = value or {}
    return {'partitions': dict(value.get('partitions') or {}), 'owners': dict(value.get('owners') or {})}


class PartitionLifecycler:
    """dskit's PartitionInstanceLifecycler with Mimir's ingester settings: one ingester, one partition."""

    def __init__(self, rt: Any, kv: Any, partition: int, owner: str, *,
                 key: str = KEY,
                 create_on_startup: bool = True,
                 remove_owner_on_shutdown: bool = False,
                 min_owners: int = 1,                       # -ingester.partition-ring.min-partition-owners-count
                 min_owners_duration: float = 10.0,         # -ingester.partition-ring.min-partition-owners-duration
                 delete_inactive_after: float = 13 * 3600,  # -ingester.partition-ring.delete-inactive-partition-after
                 poll: float = 5.0):                        # dskit's default PollingInterval
        self.rt, self.kv, self.partition, self.owner, self.key = rt, kv, partition, owner, key
        self.create_on_startup, self.remove_owner_on_shutdown = create_on_startup, remove_owner_on_shutdown
        self.min_owners, self.min_owners_duration = min_owners, min_owners_duration
        self.delete_inactive_after, self.poll = delete_inactive_after, poll
        self.started = rt.event()   # set once starting has finished, failed or not
        self.error: Exception | None = None
        self._task = rt.spawn(self._run(), 'partition-lifecycler')

    def _now(self) -> int:
        return int(self.rt.wall())

    def _before(self, delay: float) -> int:
        """Go's now.Add(-delay).Unix(): whole seconds, rounded down."""
        return math.floor(self.rt.wall() - delay)

    async def _update(self, fn: Callable[[dict], bool]) -> None:
        """dskit's updateRing: one CAS; nothing is written when `fn` changes nothing."""
        def cas(value: Any) -> Any:
            desc = _desc(value)
            return desc if fn(desc) else None
        await self.kv.cas(self.key, cas)

    def _add_or_update_owner(self, desc: dict) -> bool:
        prev = desc['owners'].get(self.owner)
        if prev is not None and prev['state'] == OWNER_ACTIVE and prev['partition'] == self.partition:
            return False
        desc['owners'][self.owner] = {'partition': self.partition, 'state': OWNER_ACTIVE, 'updated_timestamp': self._now()}
        return True

    async def _run(self) -> None:
        try:
            if self.create_on_startup:
                await self._create()
            else:
                await self._wait_and_register()
        except _KV_ERRORS as e:
            self.error = e   # the service fails to start with it
            self.started.set()
            return
        self.started.set()
        ticker = Ticker(self.rt, self.poll, self.rt.monotonic() + self.poll)
        while True:
            await self._reconcile_owned()
            await self._reconcile_others()
            await ticker.wait()

    async def _create(self) -> None:
        def fn(desc: dict) -> bool:
            changed = False
            if str(self.partition) not in desc['partitions']:   # a new partition is always PENDING
                desc['partitions'][str(self.partition)] = {
                    'id': self.partition, 'tokens': spread_minimizing_tokens(self.partition),
                    'state': PENDING, 'state_timestamp': self._now()}
                changed = True
            return self._add_or_update_owner(desc) or changed
        await self._update(fn)

    async def _wait_and_register(self) -> None:
        while str(self.partition) not in _desc(await self.kv.get(self.key))['partitions']:
            await self.rt.sleep(self.poll)
        await self._update(self._add_or_update_owner)

    async def _reconcile(self, kind: str, fn: Callable[[dict], bool]) -> None:
        self.rt.metric('partition_ring_lifecycler_reconciles_total', 1, type=kind)
        try:
            await self._update(fn)
        except (LookupError, *_KV_ERRORS):
            self.rt.metric('partition_ring_lifecycler_reconciles_failed_total', 1, type=kind)

    async def _reconcile_owned(self) -> None:
        def fn(desc: dict) -> bool:
            part = desc['partitions'].get(str(self.partition))
            if part is None:
                raise LookupError('the partition does not exist')
            if part['state'] != PENDING:
                return False
            before = self._before(self.min_owners_duration)
            held = sum(1 for o in desc['owners'].values()
                       if o['partition'] == self.partition and o['updated_timestamp'] < before)
            if held < self.min_owners:
                return False
            desc['partitions'][str(self.partition)] = dict(part, state=ACTIVE, state_timestamp=self._now())
            return True
        await self._reconcile('owned-partition', fn)

    async def _reconcile_others(self) -> None:
        def fn(desc: dict) -> bool:
            if self.delete_inactive_after <= 0:
                return False
            before = self._before(self.delete_inactive_after)
            changed = False
            for k, part in sorted(desc['partitions'].items()):
                if part['id'] == self.partition:   # never the partition this lifecycler owns
                    continue
                if (part['state'] == INACTIVE and part['state_timestamp'] < before
                        and not any(o['partition'] == part['id'] for o in desc['owners'].values())):
                    del desc['partitions'][k]   # the local CAS turns it into a DELETED tombstone
                    changed = True
            return changed
        await self._reconcile('other-partitions', fn)

    async def set_state(self, state: str) -> bool:
        """dskit's ChangePartitionState: whether it changed. ValueError for a missing partition or a change
        dskit does not allow (PENDING can go ACTIVE or INACTIVE, ACTIVE and INACTIVE swap)."""
        refused: list[str] = []

        def fn(desc: dict) -> bool:
            part = desc['partitions'].get(str(self.partition))
            if part is None:
                refused.append('partition %d does not exist' % self.partition)
                return False
            if part['state'] == state:
                return False
            if state not in ALLOWED.get(part['state'], ()):
                refused.append('change partition state from %s to %s' % (part['state'], state))
                return False
            desc['partitions'][str(self.partition)] = dict(part, state=state, state_timestamp=self._now())
            return True
        changed: list[bool] = []

        def record(desc: dict) -> bool:
            out = fn(desc)
            changed.append(out)
            return out
        await self._update(record)
        if refused:
            raise ValueError(refused[-1])
        return bool(changed and changed[-1])

    async def stop(self) -> None:
        """dskit's stopping: the owner is removed only when asked to (Mimir's prepare-shutdown path)."""
        self._task.cancel()
        if not self.remove_owner_on_shutdown:
            return

        def fn(desc: dict) -> bool:
            return desc['owners'].pop(self.owner, None) is not None
        try:
            await self._update(fn)
        except _KV_ERRORS:
            pass


class PartitionRingWatcher:
    """dskit's PartitionRingWatcher: the latest snapshot of the partition ring key, and its metrics."""

    def __init__(self, rt: Any, kv: Any, key: str = KEY):
        self.rt, self.kv, self.key = rt, kv, key
        self._ring = PartitionRing(None)
        self._subscribers: list[Callable[[PartitionRing, PartitionRing], None]] = []
        rt.spawn(self._watch(), 'partition-ring-watch')

    async def _watch(self) -> None:
        def update(value: Any) -> bool:
            if value is not None:
                self._set(value)
            return True
        await self.kv.watch_key(self.key, update)

    def _set(self, value: dict) -> None:
        old, new = self._ring, PartitionRing(value)
        self._ring = new
        for fn in list(self._subscribers):
            fn(old, new)
        counts = dict.fromkeys(CLEAN, 0)
        for part in new.parts.values():
            counts[part['state']] += 1
        for state, n in counts.items():
            self.rt.metric('partition_ring_partitions', n, ring=self.key, state=CLEAN[state])

    def ring(self) -> PartitionRing:
        return self._ring

    def subscribe(self, fn: Callable[[PartitionRing, PartitionRing], None]) -> None:
        """dskit's delegate OnPartitionRingChanged: called with the old and the new snapshot."""
        self._subscribers.append(fn)

