"""The hash ring: dskit's ring descriptor, basic lifecycler and ring client, as Mimir 3.2.7 vendors them.

A ring is one key-value entry, `{'ingesters': {id: instance}}`, that every member writes its own part of
and every client reads whole. It lives on either key-value backend: the consensus store (one key,
check-and-set) or gossip (a CRDT merged per instance). The ring code is the same on both, as in dskit;
only the medium differs. Read from dskit's `ring/model.go`, `ring.go`, `replication_strategy.go`,
`basic_lifecycler.go`, `basic_lifecycler_delegates.go`, `token_generator.go`, `util.go`,
`shard/shard.go`, its `kv/memberlist` client, and Mimir's `pkg/distributor/instance_count.go`:

**The entry.** An instance has an address, a zone, a state (ACTIVE, LEAVING, PENDING, JOINING, LEFT),
sorted tokens, a registration time and a heartbeat timestamp, all times in whole seconds of the writer's
own clock.

**The merge (gossip only).** Per instance, the strictly newer timestamp wins; at equal timestamps a LEFT
tombstone wins over anything else. A merge from a local CAS also turns every instance missing from the
new value into a LEFT tombstone stamped now, which is how removing an instance is gossiped. Tombstones
are dropped once older than `-memberlist.left-ingesters-timeout` (5 min), and readers never see them.
When merging brings two instances the same token, the one not LEAVING keeps it, else the lower name.
Because timestamps are whole seconds, a change in the same second as the last write is invisible to
the merge; the gossip CAS then sleeps a second and runs the update again.

**Health.** An instance is healthy for an operation when its state suits the operation and the
*reader's* clock is at most the heartbeat timeout (1 min) past its timestamp. Writes use ACTIVE
instances only; reads use ACTIVE, PENDING and LEAVING.

**Replicas.** A key's replicas are the owners of the next tokens clockwise from it, distinct instances,
and with zone awareness one per zone. An instance in a state the operation does not use is kept in the
set and extends it by one. Unhealthy instances are then filtered out, and the set fails unless a quorum
of it, `max(len(set), replication_factor) // 2 + 1`, is left.

**Shuffle sharding.** A tenant's shard is drawn by a generator seeded with md5(tenant), with the zone
mixed in when zone-aware: each draw lands on a token and walks clockwise to the first instance not yet
taken. With zone awareness the size is rounded up to a multiple of the zone count and each zone is drawn
separately. The draws ignore health.

**The lifecycler (dskit's BasicLifecycler with Mimir's distributor delegates).** On start it registers
by CAS, keeping its tokens if its entry exists and drawing the rest at random, avoiding taken tokens.
It heartbeats every period (15 s), on a ticker: each heartbeat is a CAS that first forgets instances
whose heartbeat is older than `auto_forget_periods` timeouts, then counts the ACTIVE healthy instances
(the count Mimir divides global limits by), then stamps its own entry. On stop it goes LEAVING, then
removes its entry.

Stand-ins, each a ruling in the plan: Go's math/rand seeded from md5 is replaced by splitmix64 seeded
from the same md5; token draws use the process's seeded generator instead of the wall clock.
"""
from __future__ import annotations

import bisect
import hashlib
import math
from typing import Any, Callable

from cairn.media.kv import CasFailed
from cairn.media.sync import Ticker
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable

ACTIVE, LEAVING, PENDING, JOINING, LEFT = 'ACTIVE', 'LEAVING', 'PENDING', 'JOINING', 'LEFT'
STATES = (ACTIVE, LEAVING, PENDING, JOINING, LEFT)
UINT32 = 2 ** 32


class Op:
    """A ring operation: the states it can use, and the states that extend the replica set."""

    def __init__(self, healthy: tuple[str, ...], extend: Callable[[str], bool]):
        self.healthy, self.extend = frozenset(healthy), extend


WRITE = Op((ACTIVE,), lambda s: s != ACTIVE)
READ = Op((ACTIVE, PENDING, LEAVING), lambda s: s not in (ACTIVE, LEAVING))
REPORTING = Op(STATES, lambda s: False)
READ_NO_EXTEND = Op((ACTIVE, PENDING), lambda s: False)  # Mimir pkg/distributor/query.go readNoExtend

DEFAULT = 'default'                    # dskit's defaultReplicationStrategy: a quorum of the set
IGNORE_UNHEALTHY = 'ignore-unhealthy'  # ignoreUnhealthyInstancesReplicationStrategy: one healthy replica


class EmptyRing(Exception):
    """The ring has no tokens."""


class TooFewReplicas(Exception):
    """Fewer healthy replicas than a quorum of the replica set."""


class ReplicationSet:
    def __init__(self, instances: list[dict], max_errors: int):
        self.instances, self.max_errors = instances, max_errors


# --- the descriptor and its merge ---------------------------------------------------------------

def _normalize(instance: dict) -> dict:
    out = dict(instance)
    out['tokens'] = [] if out['state'] == LEFT else sorted(set(out.get('tokens', [])))
    return out


def _resolve_conflicts(ingesters: dict[str, dict]) -> None:
    """dskit's resolveConflicts: a token claimed twice goes to the one not LEAVING, else the lower name."""
    owner: dict[int, str] = {}
    for name in sorted(ingesters):
        ing = ingesters[name]
        if ing['state'] == LEFT:
            continue
        for token in ing['tokens']:
            prev = owner.get(token)
            if prev is None:
                owner[token] = name
                continue
            prev_state = ingesters[prev]['state']
            if ing['state'] == LEAVING and prev_state != LEAVING:
                winner = prev
            elif prev_state == LEAVING and ing['state'] != LEAVING:
                winner = name
            else:
                winner = min(name, prev)
            owner[token] = winner
    lists: dict[str, list[int]] = {name: [] for name in ingesters}
    for token in sorted(owner):
        lists[owner[token]].append(token)
    for name, tokens in lists.items():
        ingesters[name] = dict(ingesters[name], tokens=tokens)


class RingCodec:
    """The ring descriptor as a gossip value: dskit's Desc.Merge, MergeContent and RemoveTombstones."""

    def __init__(self, now: Callable[[], float]):
        self.now = now

    def merge(self, local: dict | None, incoming: dict, local_cas: bool = False) -> tuple[dict, dict | None]:
        """Merge an incoming ring descriptor into the local one, instance by instance: a newer heartbeat timestamp
        wins, and at equal timestamps LEFT wins. A local CAS (`local_cas`) also marks LEFT every instance the
        incoming value lacks, which only a local update may do since it breaks commutativity. Token conflicts are
        resolved when tokens changed. Returns the merged descriptor and the changes to gossip, or None when nothing
        changed."""
        this = {n: dict(i) for n, i in ((local or {}).get('ingesters') or {}).items()}
        other = {n: _normalize(i) for n, i in (incoming.get('ingesters') or {}).items()}
        updated: list[str] = []
        tokens_changed = False
        for name in sorted(other):
            oing, ting = other[name], this.get(name)
            t_ts = ting['timestamp'] if ting is not None else 0
            if oing['timestamp'] > t_ts:
                if ting is None or ting['tokens'] != oing['tokens']:
                    tokens_changed = True
                this[name] = dict(oing, tokens=list(oing['tokens']))
                updated.append(name)
            elif ting is not None and oing['timestamp'] == t_ts and ting['state'] != LEFT and oing['state'] == LEFT:
                this[name] = dict(oing)
                updated.append(name)
        if local_cas:
            # breaks commutativity, so only a local CAS does it: missing means removed
            for name in sorted(this):
                if name not in other and this[name]['state'] != LEFT:
                    this[name] = dict(this[name], state=LEFT, tokens=[], timestamp=int(self.now()))
                    updated.append(name)
        if not updated:
            return {'ingesters': this}, None
        if tokens_changed and self._conflicts(this):
            _resolve_conflicts(this)
        return {'ingesters': this}, {'ingesters': {n: dict(this[n]) for n in updated}}

    @staticmethod
    def _conflicts(ingesters: dict[str, dict]) -> bool:
        seen: set[int] = set()
        for ing in ingesters.values():
            for token in ing['tokens']:
                if token in seen:
                    return True
                seen.add(token)
        return False

    @staticmethod
    def content(change: dict) -> set[str]:
        return set(change.get('ingesters') or {})

    @staticmethod
    def remove_tombstones(value: dict, limit: float | None) -> dict:
        """Drop LEFT entries older than `limit` (wall seconds), or all of them when limit is None."""
        keep = {n: i for n, i in (value.get('ingesters') or {}).items()
                if not (i['state'] == LEFT and (limit is None or i['timestamp'] < limit))}
        return {'ingesters': keep}


# --- the ring as a reader sees it ---------------------------------------------------------------

class SplitMix64:
    """Stands in for Go's math/rand seeded with the same 64-bit seed (see the module docstring)."""

    def __init__(self, seed: int):
        self.state = seed % 2 ** 64

    def uint32(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) % 2 ** 64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) % 2 ** 64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) % 2 ** 64
        return (z ^ (z >> 31)) >> 32


async def wait_instance_state(rt: Any, client: Any, instance: str, state: str) -> None:
    """dskit's ring.WaitInstanceState: poll the view of the ring client `client` on `rt` until `instance` is in
    `state`, backing off from 100 ms to 1 s."""
    wait = 0.1
    while True:
        inst = client.ring.desc['ingesters'].get(instance)
        if inst is not None and inst['state'] == state:
            return
        await rt.sleep(wait)
        wait = min(2 * wait, 1.0)


def shuffle_shard_seed(identifier: str, zone: str) -> int:
    """dskit's ShuffleShardSeed: the first 8 bytes of md5(identifier [+ NUL + zone]), as an int64."""
    h = hashlib.md5(identifier.encode())
    if zone:
        h.update(b'\x00' + zone.encode())
    return int.from_bytes(h.digest()[:8], 'big', signed=True)


class Ring:
    """One snapshot of the ring, with dskit's Ring read methods. Health is judged by `now()`, the reader's
    wall clock, against each instance's heartbeat."""

    def __init__(self, desc: dict | None, replication_factor: int = 3, heartbeat_timeout: float = 60.0,
                 zone_awareness: bool = False, now: Callable[[], float] = lambda: 0.0, strategy: str = DEFAULT):
        if strategy not in (DEFAULT, IGNORE_UNHEALTHY):
            raise ValueError('unknown replication strategy: %s' % strategy)
        self.strategy = strategy
        self.desc = {'ingesters': {n: dict(i, id=n) for n, i in ((desc or {}).get('ingesters') or {}).items()}}
        self.rf, self.timeout, self.zone_aware, self.now = replication_factor, heartbeat_timeout, zone_awareness, now
        ingesters = self.desc['ingesters']
        self.owner = {t: n for n, i in ingesters.items() for t in i['tokens']}
        self.tokens = sorted(self.owner)
        self.tokens_by_zone: dict[str, list[int]] = {}
        self.count_per_zone: dict[str, int] = {}
        for name in sorted(ingesters):
            zone = ingesters[name].get('zone', '')
            self.tokens_by_zone.setdefault(zone, []).extend(ingesters[name]['tokens'])
            self.count_per_zone[zone] = self.count_per_zone.get(zone, 0) + 1
        for zone in self.tokens_by_zone:
            self.tokens_by_zone[zone].sort()
        self.zones = sorted(self.tokens_by_zone)

    # views

    def names(self) -> list[str]:
        return sorted(self.desc['ingesters'])

    def instance(self, name: str) -> dict:
        return self.desc['ingesters'][name]

    @staticmethod
    def name_of(instance: dict) -> str:
        return instance['id']

    def healthy(self, instance: dict, op: Op) -> bool:
        return instance['state'] in op.healthy and self.now() - instance['timestamp'] <= self.timeout

    def healthy_count(self, op: Op = WRITE) -> int:
        return sum(self.healthy(i, op) for i in self.desc['ingesters'].values())  # integer sum

    def writable_instances_with_tokens_count(self) -> int:
        """Members with tokens, whatever their state and heartbeat: what a limit shared by the ring is divided by, so a
        member silent for minutes still holds its share until it is forgotten. (Read-only members are not modelled.)"""
        return sum(bool(i['tokens']) for i in self.desc['ingesters'].values())  # integer sum

    # replicas

    def get(self, key: int, op: Op = WRITE) -> ReplicationSet:
        if not self.tokens:
            raise EmptyRing('empty ring')
        return self._filter(self._find(key % UINT32, op), op)

    def _find(self, key: int, op: Op) -> list[dict]:
        ingesters = self.desc['ingesters']
        size, max_instances = self.rf, len(ingesters)
        max_zones = self.rf  # the configured replication factor is the expected number of zones
        target_per_zone = max(1, self.rf // max_zones) if self.zone_aware else 0
        found_zone: dict[str, int] = {}
        examined_zone: dict[str, int] = {}
        hosts: list[str] = []
        out: list[dict] = []
        i = bisect.bisect_right(self.tokens, key) % len(self.tokens)
        iterations = 0
        while len(hosts) < min(max_instances, size) and iterations < len(self.tokens):
            if self.zone_aware and all(found_zone.get(z, 0) >= target_per_zone
                                       or examined_zone.get(z, 0) >= self.count_per_zone[z] for z in self.zones):
                break
            iterations += 1
            i %= len(self.tokens)
            name = self.owner[self.tokens[i]]
            i += 1
            if name in hosts:
                continue
            zone = ingesters[name].get('zone', '')
            if self.zone_aware and zone:
                if found_zone.get(zone, 0) >= target_per_zone:
                    continue
                examined_zone[zone] = examined_zone.get(zone, 0) + 1
            hosts.append(name)
            if op.extend(ingesters[name]['state']):
                size += 1
            elif self.zone_aware and zone:
                found_zone[zone] = found_zone.get(zone, 0) + 1
            out.append(ingesters[name])
        return out

    def _filter(self, instances: list[dict], op: Op) -> ReplicationSet:
        """dskit's defaultReplicationStrategy.Filter, or ignoreUnhealthyInstancesReplicationStrategy.Filter."""
        if self.strategy == IGNORE_UNHEALTHY:
            healthy = [i for i in instances if self.healthy(i, op)]
            if not healthy:
                raise TooFewReplicas('at least 1 healthy replica required, could only find 0')
            return ReplicationSet(healthy, len(healthy) - 1)
        rf = max(self.rf, len(instances))
        min_success = rf // 2 + 1
        healthy = [i for i in instances if self.healthy(i, op)]
        if len(healthy) < min_success:
            raise TooFewReplicas('at least %d live replicas required%s, could only find %d' % (
                min_success, ' across different availability zones' if self.zone_aware else '', len(healthy)))
        return ReplicationSet(healthy, len(healthy) - min_success)

    def replication_set_for_operation(self, op: Op) -> ReplicationSet:
        """dskit's GetReplicationSetForOperation without zone awareness: every healthy instance, of which
        max(total, RF) - RF/2 must succeed."""
        if not self.tokens:
            raise EmptyRing('empty ring')
        ingesters = self.desc['ingesters']
        healthy = [ingesters[n] for n in sorted(ingesters) if self.healthy(ingesters[n], op)]
        required = max(len(ingesters), self.rf) - self.rf // 2
        if len(healthy) < required:
            raise TooFewReplicas('too many unhealthy instances in the ring')
        return ReplicationSet(healthy, len(healthy) - required)

    # shuffle sharding

    def shuffle_shard(self, identifier: str, size: int) -> 'Ring':
        """The tenant's instances: `size` of them, rounded up to the same number per zone."""
        return self._shard(identifier, size, math.inf)

    def shuffle_shard_with_lookback(self, identifier: str, size: int, lookback: float, now: float) -> 'Ring':
        """The shard for reads: every instance that has been in the tenant's shard since `now - lookback`. An instance
        registered within the lookback is taken as an extra, and the walk goes on to the one that held its place
        before it came. An instance that left the ring is not found this way. For reads only: zones can be uneven."""
        return self._shard(identifier, size, math.floor(now - lookback) if lookback > 0 else math.inf)

    def _shard(self, identifier: str, size: int, extra_from: float) -> 'Ring':
        """dskit's shuffleShard; an instance registered at `extra_from` or later does not fill a place."""
        if size <= 0:
            return self
        ingesters = self.desc['ingesters']
        if self.zone_aware:
            per_zone, zones = math.ceil(size / len(self.zones)), self.zones
        else:
            per_zone, zones = size, ['']
        shard: dict[str, dict] = {}
        for zone in zones:
            if self.zone_aware:
                if per_zone >= self.count_per_zone[zone]:
                    for name in sorted(ingesters):
                        if ingesters[name].get('zone', '') == zone:
                            shard[name] = ingesters[name]
                    continue
                tokens = self.tokens_by_zone[zone]
            else:
                tokens = self.tokens
            rng = SplitMix64(shuffle_shard_seed(identifier, zone))
            for _ in range(per_zone):
                start = bisect.bisect_right(tokens, rng.uint32())
                found = False
                for k in range(len(tokens)):
                    name = self.owner[tokens[(start + k) % len(tokens)]]
                    if name in shard:
                        continue
                    shard[name] = ingesters[name]
                    if ingesters[name].get('registered_timestamp', 0) >= extra_from:
                        continue
                    found = True
                    break
                if not found:
                    break
        return Ring({'ingesters': shard}, self.rf, self.timeout, self.zone_aware, self.now, self.strategy)


class RingClient:
    """dskit's Ring service: watches the ring key and keeps the latest snapshot."""

    def __init__(self, rt: Any, kv: Any, key: str, heartbeat_timeout: float = 60.0,  # -*.ring.heartbeat-timeout
                 replication_factor: int = 3, zone_awareness: bool = False, strategy: str = DEFAULT):
        self.rt, self.kv, self.key = rt, kv, key
        self.cfg = (replication_factor, heartbeat_timeout, zone_awareness)
        self.strategy = strategy
        self.ring = Ring(None, *self.cfg, now=rt.wall, strategy=strategy)
        self.updates = 0
        rt.spawn(self._watch(), 'ring-watch')

    async def _watch(self) -> None:
        def update(value: Any) -> bool:
            if value is not None:
                self.ring = Ring(value, *self.cfg, now=self.rt.wall, strategy=self.strategy)
                self.updates += 1
                self._export()
            return True
        await self.kv.watch_key(self.key, update)

    def _export(self) -> None:
        """dskit's updateRingMetrics, run when the watched ring changes: members and the oldest
        heartbeat timestamp per state, an instance whose heartbeat is older than the timeout counted as
        Unhealthy (judged now, so a dead instance shows only at the next change), and the token count."""
        count = {s: 0 for s in ('Unhealthy', ACTIVE, LEAVING, PENDING, JOINING)}
        oldest = dict.fromkeys(count, 0)
        for name in self.ring.names():
            inst = self.ring.instance(name)
            s = inst['state'] if self.ring.healthy(inst, REPORTING) else 'Unhealthy'
            if s not in count:
                continue
            count[s] += 1
            if oldest[s] == 0 or inst['timestamp'] < oldest[s]:
                oldest[s] = inst['timestamp']
        for s in count:
            self.rt.metric('ring_members', count[s], ring=self.key, state=s)
            self.rt.metric('ring_oldest_member_timestamp', oldest[s], ring=self.key, state=s)
        self.rt.metric('ring_tokens_total', len(self.ring.tokens), ring=self.key)

    def get(self, key: int, op: Op = WRITE) -> ReplicationSet:
        return self.ring.get(key, op)

    def shuffle_shard(self, identifier: str, size: int) -> Ring:
        return self.ring.shuffle_shard(identifier, size)

    def shuffle_shard_with_lookback(self, identifier: str, size: int, lookback: float) -> Ring:
        return self.ring.shuffle_shard_with_lookback(identifier, size, lookback, self.rt.wall())

    def healthy_count(self, op: Op = WRITE) -> int:
        return self.ring.healthy_count(op)


# --- the lifecycler ---------------------------------------------------------------------------

class Lifecycler:
    """dskit's BasicLifecycler with the delegates Mimir's distributor stacks: register with fresh
    tokens, count healthy instances, go LEAVING on stop, and auto-forget long-unhealthy instances."""

    def __init__(self, rt: Any, kv: Any, key: str, instance_id: str, addr: str | None = None, zone: str = '',
                 num_tokens: int = 128,               # -ingester.ring.num-tokens
                 heartbeat_period: float = 15.0,      # -*.ring.heartbeat-period
                 heartbeat_timeout: float = 60.0,     # -*.ring.heartbeat-timeout
                 register_state: str = ACTIVE,
                 auto_forget_periods: int = 10):      # -distributor.ring.auto-forget-unhealthy-periods
        self.rt, self.kv, self.key, self.id = rt, kv, key, instance_id
        self.addr, self.zone, self.num_tokens = addr or rt.name, zone, num_tokens
        self.period, self.timeout = heartbeat_period, heartbeat_timeout
        self.register_state, self.forget_after = register_state, auto_forget_periods * heartbeat_timeout
        self.rng = rt.rng('tokens')
        self.tokens: list[int] = []
        self.state = register_state
        self.healthy_instances_count = 0
        self.stats = {'heartbeats': 0, 'heartbeat_errors': 0}
        self._stopping = False
        self.registered = rt.event()  # set once registration has finished, failed or not
        self.error: Exception | None = None  # why registration failed: the service's start fails with it
        self._task = rt.spawn(self._run(), 'lifecycler')

    def _now(self) -> int:
        return int(self.rt.wall())

    async def _run(self) -> None:
        try:
            await self._register()
        except (CasFailed, RpcError, RpcTimeout, RpcUnavailable) as e:
            self.error = e  # BasicLifecycler.starting returns it: nothing is registered, nothing heartbeats
            self.registered.set()
            return
        self.registered.set()
        ticker = Ticker(self.rt, self.period, self.rt.monotonic() + self.period)
        while True:
            await ticker.wait()
            await self._heartbeat()

    def _generate(self, count: int, taken: set[int]) -> list[int]:
        out: list[int] = []
        while len(out) < count:
            candidate = self.rng.getrandbits(32)
            if candidate not in taken:
                taken.add(candidate)
                out.append(candidate)
        return sorted(out)

    async def _register(self) -> None:
        def register(value: Any) -> Any:
            desc = value or {'ingesters': {}}
            mine = desc['ingesters'].get(self.id)
            tokens = list(mine['tokens']) if mine else []
            taken = {t for i in desc['ingesters'].values() for t in i['tokens']}
            tokens = sorted(tokens + self._generate(self.num_tokens - len(tokens), taken))
            self.tokens, self.state = tokens, self.register_state
            now = self._now()
            desc['ingesters'][self.id] = {'addr': self.addr, 'zone': self.zone, 'state': self.state,
                                          'tokens': tokens, 'timestamp': now, 'registered_timestamp': now}
            return desc
        await self.kv.cas(self.key, register)

    async def _update(self, update: Callable[[dict, dict], bool]) -> bool:
        """dskit's updateInstance: re-adds a missing entry, and bumps the timestamp if `update` did not."""
        def fn(value: Any) -> Any:
            desc = value or {'ingesters': {}}
            mine = desc['ingesters'].get(self.id)
            existed = mine is not None
            if not existed:
                now = self._now()
                mine = {'addr': self.addr, 'zone': self.zone, 'state': self.state, 'tokens': self.tokens,
                        'timestamp': now, 'registered_timestamp': now}
            mine = dict(mine)
            prev = mine['timestamp']
            if not update(desc, mine) and existed:
                return None
            if mine['timestamp'] == prev:
                mine['timestamp'] = self._now()
            desc['ingesters'][self.id] = mine
            return desc
        try:
            await self.kv.cas(self.key, fn)
            return True
        except (CasFailed, RpcError, RpcTimeout, RpcUnavailable):
            return False

    async def _heartbeat(self) -> None:
        def beat(desc: dict, mine: dict) -> bool:
            now = self.rt.wall()
            if self.forget_after > 0:  # AutoForgetDelegate
                for name in sorted(desc['ingesters']):
                    if now - desc['ingesters'][name]['timestamp'] > self.forget_after:
                        del desc['ingesters'][name]
            # Mimir's healthyInstanceDelegate, counting over the ring this CAS read
            self.healthy_instances_count = sum(
                1 for i in desc['ingesters'].values()
                if i['state'] == ACTIVE and now - i['timestamp'] <= self.timeout)
            mine['timestamp'] = self._now()
            return True
        if await self._update(beat):
            self.stats['heartbeats'] += 1
        else:
            self.stats['heartbeat_errors'] += 1
        self.rt.metric('ring_heartbeat', 1, ring=self.key)

    async def change_state(self, state: str) -> bool:
        def change(desc: dict, mine: dict) -> bool:
            if mine['state'] == state:
                return False
            mine['state'] = state
            return True
        self.state = state
        return await self._update(change)

    async def stop(self) -> None:
        """LeaveOnStoppingDelegate: go LEAVING, then remove the entry."""
        self._task.cancel()
        await self.change_state(LEAVING)

        def remove(value: Any) -> Any:
            if value is None:
                return None
            value['ingesters'].pop(self.id, None)
            return value
        await self.kv.cas(self.key, remove)


class ClassicLifecycler:
    """dskit's classic Lifecycler (`ring/lifecycler.go`), which Mimir's ingesters run, at Mimir 3.2.7's
    ingester settings: no tokens file, `join-after` 0, observe period 0, min ready duration 15 s, final
    sleep 0, unregister on shutdown, and readiness judged on this instance's own entry
    (`ReadinessCheckRingHealth` is false for ingesters).

    - initRing: a missing entry is added PENDING with no tokens; a found entry is adopted: JOINING turns
      PENDING, LEAVING turns ACTIVE with its tokens topped up to `num_tokens`, any other state is kept,
      with its tokens;
    - after `join_after`, a PENDING instance takes the tokens it lacks and turns ACTIVE;
    - every heartbeat period a CAS writes the timestamp, state and tokens, re-adding a missing entry;
    - check_ready needs tokens, this instance ACTIVE and within the heartbeat timeout in the KV store, and
      then `min_ready_duration` more; once ready it stays ready;
    - stop turns it LEAVING, sleeps `final_sleep`, and removes the entry if `unregister_on_shutdown`.
    """

    def __init__(self, rt: Any, kv: Any, key: str, instance_id: str, addr: str | None = None, zone: str = '',
                 num_tokens: int = 128,             # -ingester.ring.num-tokens
                 heartbeat_period: float = 15.0,    # -ingester.ring.heartbeat-period
                 heartbeat_timeout: float = 60.0,   # -ingester.ring.heartbeat-timeout
                 join_after: float = 0.0,           # -ingester.ring.join-after (hidden)
                 min_ready_duration: float = 15.0,  # -ingester.ring.min-ready-duration
                 final_sleep: float = 0.0,          # -ingester.ring.final-sleep
                 unregister_on_shutdown: bool = True):  # -ingester.ring.unregister-on-shutdown
        self.rt, self.kv, self.key, self.id = rt, kv, key, instance_id
        self.addr, self.zone, self.num_tokens = addr or rt.name, zone, num_tokens
        self.period, self.timeout = heartbeat_period, heartbeat_timeout
        self.join_after, self.min_ready, self.final_sleep = join_after, min_ready_duration, final_sleep
        self.unregister_on_shutdown = unregister_on_shutdown
        self.rng = rt.rng('tokens')
        self.tokens: list[int] = []
        self.state = PENDING
        self.transitions: list[str] = []
        self.active_since: float | None = None
        self.ready, self.ready_since = False, None
        self.registered = 0
        self.stats = {'heartbeats': 0, 'heartbeat_errors': 0}
        self._task = rt.spawn(self._run(), 'lifecycler')

    def _now(self) -> int:
        return int(self.rt.wall())

    def _set_state(self, state: str) -> None:
        if state != self.state or not self.transitions:
            self.transitions.append(state)
        self.state = state
        if state == ACTIVE and self.active_since is None:
            self.active_since = self.rt.monotonic()

    def _generate(self, count: int, taken: set[int]) -> list[int]:
        out: list[int] = []
        while len(out) < count:
            candidate = self.rng.getrandbits(32)
            if candidate not in taken:
                taken.add(candidate)
                out.append(candidate)
        return out

    def _entry(self, now: int) -> dict:
        return {'addr': self.addr, 'zone': self.zone, 'state': self.state, 'tokens': list(self.tokens),
                'timestamp': now, 'registered_timestamp': self.registered}

    async def _run(self) -> None:
        await self._init_ring()
        join_at = self.rt.monotonic() + self.join_after
        ticker = Ticker(self.rt, self.period, self.rt.monotonic() + self.period)
        if self.state == PENDING:
            await self.rt.sleep(max(0.0, join_at - self.rt.monotonic()))
            if self.state == PENDING:
                await self._auto_join()
        while True:
            await ticker.wait()
            await self._heartbeat()

    async def _init_ring(self) -> None:
        def init(value: Any) -> Any:
            desc = value or {'ingesters': {}}
            mine = desc['ingesters'].get(self.id)
            if mine is None:
                self.registered = self._now()
                self.tokens = []
                self._set_state(PENDING)
                desc['ingesters'][self.id] = self._entry(self.registered)
                return desc
            mine = dict(mine)
            self.registered = mine.get('registered_timestamp', 0)
            if mine['state'] == JOINING:
                mine['state'] = PENDING
                desc['ingesters'][self.id] = mine
                self.tokens = list(mine['tokens'])
                self._set_state(PENDING)
                return desc
            tokens = list(mine['tokens'])
            if mine['state'] == LEAVING:
                if len(tokens) < self.num_tokens:
                    taken = {t for i in desc['ingesters'].values() for t in i['tokens']}
                    tokens = sorted(tokens + self._generate(self.num_tokens - len(tokens), taken))
                elif len(tokens) > self.num_tokens:
                    self.rng.shuffle(tokens)
                    tokens = sorted(tokens[:self.num_tokens])
                mine['state'], mine['tokens'] = ACTIVE, tokens
            self.tokens = tokens
            self._set_state(mine['state'])
            updated = dict(mine, addr=self.addr, zone=self.zone)
            if updated != desc['ingesters'][self.id]:
                updated['timestamp'] = self._now()
                desc['ingesters'][self.id] = updated
                return desc
            return None
        while True:
            try:
                await self.kv.cas(self.key, init)
                return
            except (CasFailed, RpcError, RpcTimeout, RpcUnavailable):
                await self.rt.sleep(1.0)  # the service fails and restarts in Mimir; retried here

    async def _auto_join(self) -> None:
        def join(value: Any) -> Any:
            desc = value or {'ingesters': {}}
            mine = desc['ingesters'].get(self.id)
            have = list(mine['tokens']) if mine else []
            taken = {t for i in desc['ingesters'].values() for t in i['tokens']}
            self.tokens = sorted(have + self._generate(self.num_tokens - len(have), taken))
            self._set_state(ACTIVE)
            desc['ingesters'][self.id] = self._entry(self._now())
            return desc
        while True:
            try:
                await self.kv.cas(self.key, join)
                return
            except (CasFailed, RpcError, RpcTimeout, RpcUnavailable):
                await self.rt.sleep(1.0)

    async def _update(self) -> bool:
        def fn(value: Any) -> Any:
            desc = value or {'ingesters': {}}
            desc['ingesters'][self.id] = self._entry(self._now())
            return desc
        try:
            await self.kv.cas(self.key, fn)
            return True
        except (CasFailed, RpcError, RpcTimeout, RpcUnavailable):
            return False

    async def _heartbeat(self) -> None:
        if await self._update():
            self.stats['heartbeats'] += 1
        else:
            self.stats['heartbeat_errors'] += 1

    async def change_state(self, state: str) -> bool:
        self._set_state(state)
        return await self._update()

    async def check_ready(self) -> bool:
        """The readiness probe: ready once the instance holds tokens and the ring in the store shows it ACTIVE with a
        heartbeat younger than the timeout, held for `min_ready` seconds. Once ready, it stays ready."""
        if self.ready:
            return True
        ok = bool(self.tokens)
        if ok:
            try:
                desc = await self.kv.get(self.key)
            except (RpcError, RpcTimeout, RpcUnavailable):
                desc = None
            mine = (desc or {'ingesters': {}})['ingesters'].get(self.id)
            ok = mine is not None and mine['state'] == ACTIVE and self.rt.wall() - mine['timestamp'] <= self.timeout
        if not ok:
            self.ready_since = None
            return False
        if self.ready_since is None:
            self.ready_since = self.rt.monotonic()
        if self.rt.monotonic() - self.ready_since < self.min_ready:
            return False
        self.ready = True
        return True

    async def stop(self, flush: Any = None) -> None:
        """processShutdown: LEAVING, then the flush when one is asked for (flush on shutdown), then the final sleep
        and the removal."""
        self._task.cancel()
        await self.change_state(LEAVING)
        if flush is not None:
            await flush()
        await self.rt.sleep(self.final_sleep)
        if not self.unregister_on_shutdown:
            return

        def remove(value: Any) -> Any:
            if value is None:
                return None
            value['ingesters'].pop(self.id, None)
            return value
        try:
            await self.kv.cas(self.key, remove)
        except (CasFailed, RpcError, RpcTimeout, RpcUnavailable):
            pass


class BoundedCount:
    """v6-SA's membership count for a limit divided over a ring (the M10 design note): the count
    a lifecycler saw at its last heartbeat, bounded below by `floor` of the configured `replicas` (rounded up), a
    drop applied only once it has held for `hold` seconds, a rise at once, and the configured replicas while no
    heartbeat has succeeded for `timeout` seconds, so that a view that stopped updating fails closed and any drop
    after it waits the whole hold again. The counter
    reads the view when asked, so a drop is timed from the first read that sees it."""

    def __init__(self, rt: Any, view: Any, *, replicas: int, floor: float = 0.5, hold: float = 120.0,
                 timeout: float = 60.0):
        if replicas < 1:
            raise ValueError('a bounded count needs the configured replicas, got %r' % replicas)
        self.rt, self.view, self.replicas, self.hold, self.timeout = rt, view, replicas, hold, timeout
        self.floor = math.ceil(floor * replicas)
        self.current = replicas
        self.lower_since: float | None = None
        self.beats, self.beat_at = view.stats['heartbeats'], rt.monotonic()

    def count(self) -> int:
        """The member count to divide the limit by, read now: the configured replicas while no heartbeat has succeeded
        for `timeout` seconds, otherwise the count held as the class describes, never below the floor."""
        now = self.rt.monotonic()
        beats = self.view.stats['heartbeats']
        if beats != self.beats:
            self.beats, self.beat_at = beats, now
        if now - self.beat_at > self.timeout:
            self.current, self.lower_since = self.replicas, None  # a drop after the stall holds again
            return self.replicas
        seen = self.view.healthy_instances_count
        if seen >= self.current:
            self.current, self.lower_since = seen, None
        elif self.lower_since is None:
            self.lower_since = now
        elif now - self.lower_since >= self.hold:
            self.current, self.lower_since = seen, None
        return max(self.floor, self.current)
