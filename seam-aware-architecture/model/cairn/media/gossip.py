"""The key-value medium on gossip: hashicorp/memberlist with dskit's memberlist KV, as Mimir runs it.

From v5 the rings live here. Each process holds its own copy of every key, and the copies meet only
through gossip, so the medium's inside is the protocol's own timing. It is read from memberlist's
source (`config.go`, `util.go`, `suspicion.go`, `state.go`), dskit's `kv/memberlist` and Mimir 3.2's
flag defaults:

**Transport (dskit's TCP transport).** Every memberlist "packet" goes on a new TCP connection
(`rt.push`): a dial of at most `packet_dial_timeout` (500 ms), so a lost SYN or SYN-ACK, which waits for
the 1 s SYN timer, loses the packet. At most `max_concurrent_writes` (5) packets are being sent at once;
a sender waits up to `acquire_writer_timeout` (1 s) for a writer and then drops the packet. Push-pull
and joins use a stream exchange bounded by `stream_timeout` (2 s).

**Failure detection (memberlist, SWIM with Lifeguard).**
- Members are probed one at a time in a shuffled round-robin order, one probe per `probe_interval`
  (dskit sets 5 s), skipping dead members. A probe waits `probe_timeout` (2 s) for an ack, then asks
  `indirect_checks` (3) alive members to ping the target, and waits until the probe interval, scaled by
  the node's awareness, has passed. A node that is not alive is pinged with the suspicion attached, so it
  can refute it at once.
- No ack: the target is suspected. The suspicion lasts from
  `max = suspicion_max_timeout_mult * min` down to
  `min = suspicion_mult * max(1, log10(n)) * probe_interval`, falling with the logarithm of independent
  confirmations: `max - ln(c + 1) / ln(k + 1) * (max - min)` with `k = suspicion_mult - 2`. When it
  runs out the member is dead.
- A member that hears it is suspected or dead refutes it with a higher incarnation. An alive message
  changes a member's state only with a higher incarnation, so an old member's alive message cannot
  revive it.
- Awareness (Lifeguard): a missed probe raises the node's health score by the nacks it expected and did
  not get (or by 1 with no indirect peers); a direct ack lowers it by 1; a refutation raises it by 1. The
  probe interval is multiplied by score + 1, up to `awareness_max_multiplier` (8).

**Dissemination.** Every `gossip_interval` (200 ms) a node sends its queued messages to `gossip_nodes`
(3) random members: alive or suspect, or dead for less than `gossip_to_dead_nodes_time` (30 s). Each
message is sent `retransmit_factor * ceil(log10(n + 1))` times (4 x 2 = 8 for 20 nodes), fewest-sent
first; with nothing queued nothing is sent. A newer message about the same member, or the same key's
same content, replaces the older one.

**Anti-entropy.** Every `pullpush_interval` (30 s) a node exchanges its whole state with one random
*alive* member. The receiver answers with its state as it was before merging. Remote dead or suspect
entries are merged as suspicions, not deaths.

**Joining.** dskit starts a process in two steps: before anything that reads the store, `fast_join` exchanges
state with a few members one at a time, retransmit_factor * ceil(log10(seeds + 1)) of them in random order,
passing over those that do not answer; then, in the background, the process joins the whole list. A caller
asks for the first step with `defer_join`. The join of the list, by push-pull, is retried with a backoff from
1 s to 1 min up to 10 times. Seeds may be a function, which each join calls: a headless service lists the
pods that are ready at that moment. With `rejoin_interval` above 0 it joins its seeds again every interval (the first after
a random delay in [1 s, interval)); at 0 it never does. Dead members are dropped from the list after
`gossip_to_dead_nodes_time`, at the next wrap of the probe order. So two sides that each declared the
other dead more than 30 s before a partition heals never speak again unless a rejoin crosses: Mimir
issue #16254.

**Leaving.** `leave` waits up to 10 s until this process's own updates have been sent, so a tombstone written
on the way out spreads, then announces its own departure and waits up to 20 s for that to go out.
memberlist keeps a member that left apart from one that died (it is not gossiped to for 30 s more); here
both are dead. A process started again keeps its name here and refutes the news of its departure at its
first join. dskit adds a random suffix to each start's name, so there the new process is a new member.

**The key-value layer (dskit).** A value per key, merged by the key's codec. A CAS merges the new value
locally and queues the change for gossip; a received change that alters the local value notifies the
key's watchers and is gossiped onward. Push-pull carries every key's full value.

A codec gives `merge(local, incoming) -> (merged, change)`, where `change` is the part of `incoming`
that altered `local` (None if nothing did). Merging must be commutative, associative and idempotent.
It may give `content(change) -> set` naming what a change covers, so a newer change covering at least
the same content replaces a queued older one.

Not modelled, each a ruling in the plan: compression (sizes are JSON sizes), dead-node
reclaim (0 by default), the TCP fallback ping (dskit disables it), push-pull scaling above 32 nodes,
and the KV layer's message history and CAS retries (a CAS here is a local step and cannot conflict).
"""
from __future__ import annotations

import json
import math
from typing import Any, Callable

from cairn.media.kv import Backoff, CasFailed, instrumented
from cairn.media.sync import Gate, Ticker, wait_for
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable

ALIVE, SUSPECT, DEAD = 'alive', 'suspect', 'dead'

DEFAULTS = {
    # Mimir 3.2 -memberlist.* flags
    'gossip_interval': 0.2,
    'gossip_nodes': 3,
    'pullpush_interval': 30.0,
    'retransmit_factor': 4,
    'gossip_to_dead_nodes_time': 30.0,
    'stream_timeout': 2.0,
    'packet_dial_timeout': 0.5,
    'max_concurrent_writes': 5,
    'acquire_writer_timeout': 1.0,
    'rejoin_interval': 0.0,
    'min_join_backoff': 1.0,
    'max_join_backoff': 60.0,
    'max_join_retries': 10,
    # dskit memberlist KV
    'left_ingesters_timeout': 300.0,  # -memberlist.left-ingesters-timeout
    'broadcast_timeout_on_shutdown': 10.0,  # -memberlist.broadcast-timeout-for-local-updates-on-shutdown
    'leave_timeout': 20.0,            # -memberlist.leave-timeout
    'max_cas_retries': 10,            # maxCasRetries (a constant in dskit)
    'no_change_retry_sleep': 1.0,     # noChangeDetectedRetrySleep (a constant in dskit)
    # set by dskit over memberlist's LAN defaults
    'probe_interval': 5.0,
    'probe_timeout': 2.0,
    # memberlist DefaultLANConfig
    'indirect_checks': 3,
    'suspicion_mult': 4,
    'suspicion_max_timeout_mult': 6,
    'awareness_max_multiplier': 8,
}


class _Member:
    __slots__ = ('inc', 'state', 'changed', 'suspicion')

    def __init__(self, inc: int, state: str, changed: float):
        self.inc, self.state, self.changed = inc, state, changed
        self.suspicion: _Suspicion | None = None


class _Suspicion:
    """memberlist's suspicion timer: from max down towards min as independent confirmations arrive."""

    def __init__(self, node: 'GossipNode', name: str, inc: int, k: int, lo: float, hi: float, origin: str):
        self.node, self.name, self.inc = node, name, inc
        self.k, self.lo, self.hi = k, lo, hi
        self.start = node.rt.monotonic()
        self.confirmed = {origin}
        self.n = 0
        self.timer = None
        self._arm(hi if k >= 1 else lo)

    def _arm(self, remaining: float) -> None:
        if self.timer is not None:
            self.timer.cancel()

        async def fire() -> None:
            await self.node.rt.sleep(max(0.0, remaining))
            self.timer = None
            self.node._suspicion_expired(self)
        self.timer = self.node.rt.spawn(fire(), 'suspicion')

    def confirm(self, origin: str) -> bool:
        if self.n >= self.k or origin in self.confirmed:
            return False
        self.confirmed.add(origin)
        self.n += 1
        frac = math.log(self.n + 1) / math.log(self.k + 1)
        timeout = max(self.lo, math.floor((self.hi - frac * (self.hi - self.lo)) * 1000) / 1000)
        self._arm(timeout - (self.node.rt.monotonic() - self.start))
        return True

    def stop(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None


class _Queue:
    """memberlist's TransmitLimitedQueue: each message is sent up to a limit, fewest-sent first."""

    def __init__(self) -> None:
        self.items: list[list] = []  # [transmits, seq, msg, key]
        self.seq = 0

    def add(self, msg: dict, key: Any, invalidates: Callable[[Any], bool]) -> None:
        self.items = [it for it in self.items if not invalidates(it[3])]
        self.seq += 1
        self.items.append([0, self.seq, msg, key])

    def take(self, limit: int) -> list[dict]:
        self.items.sort(key=lambda it: (it[0], -it[1]))
        out = [it[2] for it in self.items]
        for it in self.items:
            it[0] += 1
        self.items = [it for it in self.items if it[0] < limit]
        return out

    def __len__(self) -> int:
        return len(self.items)


class GossipNode:
    """One process's memberlist and dskit memberlist KV. Implements the KVClient surface:
    `get`, `cas`, `watch_key`."""

    def __init__(self, rt: Any, seeds: list[str] | Callable[[], list[str]], codecs: dict[str, Any], defer_join: bool = False, **params: Any):
        unknown = set(params) - set(DEFAULTS)
        if unknown:
            raise ValueError('unknown gossip parameters %s' % sorted(unknown))
        self.rt, self.name = rt, rt.name
        self.p = dict(DEFAULTS, **params)
        self._seeds = seeds
        self.codecs = codecs
        self.rng = rt.rng('memberlist')
        self.members: dict[str, _Member] = {self.name: _Member(1, ALIVE, rt.monotonic())}  # incarnations start at 1
        self.awareness = 0
        self.leaving = False
        self.probe_order: list[str] = []
        self.probe_index = 0
        self.seq = 0
        self.pending: dict[int, dict] = {}       # probe seq -> {ev, acked, nacks}
        self.relays: dict[int, tuple[str, int]] = {}  # our ping seq -> (origin, origin's seq)
        self.ml_queue = _Queue()
        self.kv_local, self.kv_gossip = _Queue(), _Queue()
        self.kv: dict[str, Any] = {}
        self.watchers: dict[str, list] = {}
        self.writers = Gate(rt, self.p['max_concurrent_writes'])
        self.stats = {'dropped': 0, 'send_errors': 0, 'sent': 0, 'refutes': 0, 'joins': 0}
        self._crosses: Callable[[str], bool] | None = None
        self.gauges: dict[tuple, float] = {}
        self._export()
        rt.serve('ml_packet', self._on_packet)
        rt.serve('ml_pushpull', self._on_pushpull)
        for name, fn in (('probe', self._probe_loop), ('gossip', self._gossip_loop), ('pushpull', self._pushpull_loop)):
            rt.spawn(fn(), 'memberlist-' + name)
        if not defer_join:
            rt.spawn(self._join_on_start(), 'memberlist-join')
        if self.p['rejoin_interval'] > 0 and (callable(seeds) or self.seeds):
            rt.spawn(self._rejoin_loop(), 'memberlist-rejoin')

    @property
    def seeds(self) -> list[str]:
        found = self._seeds() if callable(self._seeds) else self._seeds
        return [s for s in found if s != self.name]

    # --- views ----------------------------------------------------------------------------------

    def alive(self) -> list[str]:
        """Members this node believes alive, itself included, sorted."""
        return sorted(n for n, m in self.members.items() if m.state == ALIVE)

    def state_of(self, name: str) -> str | None:
        m = self.members.get(name)
        return m.state if m is not None else None

    def _n(self) -> int:
        return len(self.members)

    def _k_random(self, k: int, keep: Callable[[str, _Member], bool]) -> list[str]:
        names = sorted(n for n, m in self.members.items() if n != self.name and keep(n, m))
        return self.rng.sample(names, min(k, len(names)))

    def _export(self) -> None:
        """dskit's memberlist gauges, emitted whenever one changes (Prometheus reads them at scrape
        time): members not dead (memberlist's NumMembers), the health score (awareness), the messages
        waiting in each KV broadcast queue, and the number of keys held."""
        values = {('memberlist_client_cluster_members_count', ()):
                  sum(1 for m in self.members.values() if m.state != DEAD),
                  ('memberlist_client_cluster_node_health_score', ()): self.awareness,
                  ('memberlist_client_messages_in_broadcast_queue', (('queue', 'local'),)): len(self.kv_local),
                  ('memberlist_client_messages_in_broadcast_queue', (('queue', 'gossip'),)): len(self.kv_gossip),
                  ('memberlist_client_kv_store_count', ()): len(self.kv)}
        for key, value in values.items():
            if self.gauges.get(key) != value:
                self.gauges[key] = value
                self.rt.metric(key[0], value, **dict(key[1]))

    # --- sending --------------------------------------------------------------------------------

    def cut(self, crosses: Callable[[str], bool]) -> None:
        """Partition this node's gossip: a packet to a peer for which `crosses(peer)` holds fails at once as a send
        error, without taking a writer, and a push-pull with such a peer fails after the stream timeout, as a dial
        into a silent network does."""
        self._crosses = crosses

    def heal(self) -> None:
        """End a `cut`."""
        self._crosses = None

    async def _send(self, target: str, msgs: list[dict]) -> None:
        """Hand a packet to a writer, waiting up to acquire_writer_timeout; the write itself runs on."""
        if self._crosses is not None and self._crosses(target):
            self.stats['send_errors'] += 1
            return
        if not await self.writers.acquire(self.p['acquire_writer_timeout']):
            self.stats['dropped'] += 1
            self.rt.metric('memberlist_packets_dropped', 1)
            return

        async def write() -> None:
            try:
                await self.rt.push(target, 'ml_packet', {'from': self.name, 'msgs': msgs},
                                   self.p['packet_dial_timeout'])
                self.stats['sent'] += 1
            except (RpcTimeout, RpcUnavailable):
                self.stats['send_errors'] += 1
            finally:
                self.writers.release()
        self.rt.spawn(write(), 'memberlist-write')

    def _broadcast(self, msg: dict) -> None:
        name = msg['node']
        self.ml_queue.add(msg, name, lambda other: other == name)

    # --- failure detection ----------------------------------------------------------------------

    def _scaled(self, t: float) -> float:
        return t * (self.awareness + 1)

    def _aware(self, delta: int) -> None:
        self.awareness = max(0, min(self.p['awareness_max_multiplier'] - 1, self.awareness + delta))
        self._export()

    def _next_target(self) -> str | None:
        for _ in range(2 * len(self.members) + 1):
            if self.probe_index >= len(self.probe_order):
                self._reset_probe_order()
                if not self.probe_order:
                    return None
            name = self.probe_order[self.probe_index]
            self.probe_index += 1
            m = self.members.get(name)
            if name != self.name and m is not None and m.state != DEAD:
                return name
        return None

    def _reset_probe_order(self) -> None:
        """On each wrap: drop members dead for longer than gossip-to-the-dead, and reshuffle."""
        now = self.rt.monotonic()
        for name in sorted(self.members):
            m = self.members[name]
            if m.state == DEAD and now - m.changed > self.p['gossip_to_dead_nodes_time']:
                del self.members[name]
        self.probe_order = sorted(self.members)
        self.rng.shuffle(self.probe_order)
        self.probe_index = 0

    async def _probe_loop(self) -> None:
        interval = self.p['probe_interval']
        ticker = Ticker(self.rt, interval, self.rt.monotonic() + self.rng.uniform(0, interval))
        while True:
            await ticker.wait()
            target = self._next_target()
            if target is not None:
                await self._probe(target)

    async def _probe(self, target: str) -> None:
        m = self.members[target]
        self.seq += 1
        seq = self.seq
        probe = {'ev': self.rt.event(), 'acked': False, 'nacks': 0}
        self.pending[seq] = probe
        start = self.rt.monotonic()
        msgs = [{'type': 'ping', 'seq': seq, 'target': target}]
        if m.state != ALIVE:
            msgs.append({'type': SUSPECT, 'node': target, 'inc': m.inc, 'from': self.name})
        try:
            await self._send(target, msgs)
            if await wait_for(self.rt, probe['ev'], self.p['probe_timeout'] - (self.rt.monotonic() - start)):
                self._aware(-1)
                return
            peers = self._k_random(self.p['indirect_checks'], lambda n, mm: n != target and mm.state == ALIVE)
            for peer in peers:
                await self._send(peer, [{'type': 'ping_req', 'seq': seq, 'target': target}])
            probe['ev'] = self.rt.event()
            remaining = self._scaled(self.p['probe_interval']) - (self.rt.monotonic() - start)
            if probe['acked'] or await wait_for(self.rt, probe['ev'], remaining):
                return
            self._aware((len(peers) - probe['nacks']) if peers else 1)
            cur = self.members.get(target)
            if cur is not None:
                self._suspect(target, cur.inc, self.name)
        finally:
            del self.pending[seq]

    def _suspicion_expired(self, s: _Suspicion) -> None:
        m = self.members.get(s.name)
        if m is not None and m.state == SUSPECT and m.inc == s.inc and m.suspicion is s:
            self._dead(s.name, s.inc, self.name)

    def _refute(self, accused: int) -> None:
        if self.leaving:  # hasLeft: it does not deny its own departure
            return
        me = self.members[self.name]
        me.inc = max(me.inc, accused) + 1
        self.stats['refutes'] += 1
        self._aware(1)
        self._broadcast({'type': ALIVE, 'node': self.name, 'inc': me.inc})

    def _alive(self, name: str, inc: int) -> None:
        m = self.members.get(name)
        if name == self.name:
            if inc > self.members[name].inc:
                self._refute(inc)
            return
        if m is None:
            self.members[name] = _Member(inc, ALIVE, self.rt.monotonic())
        else:
            if inc <= m.inc:
                return
            if m.suspicion is not None:
                m.suspicion.stop()
                m.suspicion = None
            m.inc, m.state, m.changed = inc, ALIVE, self.rt.monotonic()
        self._broadcast({'type': ALIVE, 'node': name, 'inc': inc})
        self._export()

    def _suspect(self, name: str, inc: int, origin: str) -> None:
        m = self.members.get(name)
        if m is None or inc < m.inc:
            return
        if m.suspicion is not None:
            if m.suspicion.confirm(origin):
                self._broadcast({'type': SUSPECT, 'node': name, 'inc': inc, 'from': origin})
            return
        if m.state != ALIVE:
            return
        if name == self.name:
            self._refute(inc)
            return
        m.inc, m.state, m.changed = inc, SUSPECT, self.rt.monotonic()
        self._broadcast({'type': SUSPECT, 'node': name, 'inc': inc, 'from': origin})
        n = self._n()
        k = self.p['suspicion_mult'] - 2
        if n - 2 < k:
            k = 0
        lo = self.p['suspicion_mult'] * max(1.0, math.log10(max(1.0, n))) * self.p['probe_interval']
        hi = self.p['suspicion_max_timeout_mult'] * lo
        m.suspicion = _Suspicion(self, name, inc, k, lo, hi, origin)

    def _dead(self, name: str, inc: int, origin: str) -> None:
        m = self.members.get(name)
        if m is None or inc < m.inc or m.state == DEAD:
            return
        if name == self.name:
            self._refute(inc)
            return
        if m.suspicion is not None:
            m.suspicion.stop()
            m.suspicion = None
        m.inc, m.state, m.changed = inc, DEAD, self.rt.monotonic()
        self._broadcast({'type': DEAD, 'node': name, 'inc': inc, 'from': origin})
        self._export()

    # --- packets --------------------------------------------------------------------------------

    async def _on_packet(self, caller: str, p: dict) -> None:
        for msg in p['msgs']:
            kind = msg['type']
            if kind == 'ping':
                await self._send(caller, [{'type': 'ack', 'seq': msg['seq']}])
            elif kind == 'ack':
                self._acked(msg['seq'])
            elif kind == 'nack':
                probe = self.pending.get(msg['seq'])
                if probe is not None:
                    probe['nacks'] += 1
            elif kind == 'ping_req':
                self.rt.spawn(self._relay(caller, msg['seq'], msg['target']), 'memberlist-relay')
            elif kind == ALIVE:
                self._alive(msg['node'], msg['inc'])
            elif kind == SUSPECT:
                self._suspect(msg['node'], msg['inc'], msg['from'])
            elif kind == DEAD:
                self._dead(msg['node'], msg['inc'], msg['from'])
            elif kind == 'kv':
                self._merge_kv(msg['key'], msg['value'], local=False)

    def _acked(self, seq: int) -> None:
        relay = self.relays.pop(seq, None)
        if relay is not None:
            origin, origin_seq = relay
            self.rt.spawn(self._send(origin, [{'type': 'ack', 'seq': origin_seq}]), 'memberlist-ack')
            return
        probe = self.pending.get(seq)
        if probe is not None:
            probe['acked'] = True
            probe['ev'].set()

    async def _relay(self, origin: str, origin_seq: int, target: str) -> None:
        """An indirect probe: ping the target for the origin, and send a nack if no ack comes in time."""
        self.seq += 1
        seq = self.seq
        self.relays[seq] = (origin, origin_seq)
        await self._send(target, [{'type': 'ping', 'seq': seq, 'target': target}])
        await self.rt.sleep(self.p['probe_timeout'])
        if self.relays.pop(seq, None) is not None:
            await self._send(origin, [{'type': 'nack', 'seq': origin_seq}])

    # --- dissemination --------------------------------------------------------------------------

    def _limit(self, n: int) -> int:
        return self.p['retransmit_factor'] * int(math.ceil(math.log10(n + 1)))

    def _take_broadcasts(self) -> list[dict]:
        msgs = self.ml_queue.take(self._limit(self._n()))
        alive = len(self.alive())
        queued = len(self.kv_local) + len(self.kv_gossip)
        msgs += self.kv_local.take(self._limit(alive))
        msgs += self.kv_gossip.take(self._limit(alive))
        if queued:
            self._export()
        return msgs

    async def _gossip_loop(self) -> None:
        interval = self.p['gossip_interval']
        ticker = Ticker(self.rt, interval, self.rt.monotonic() + self.rng.uniform(0, interval))
        while True:
            await ticker.wait()
            now = self.rt.monotonic()
            targets = self._k_random(self.p['gossip_nodes'], lambda n, m: m.state in (ALIVE, SUSPECT) or (
                m.state == DEAD and now - m.changed <= self.p['gossip_to_dead_nodes_time']))
            for target in targets:
                msgs = self._take_broadcasts()
                if msgs:
                    await self._send(target, msgs)

    # --- push-pull and joining ------------------------------------------------------------------

    def _state(self) -> dict:
        return {'members': [[n, m.inc, m.state] for n, m in sorted(self.members.items())],
                'kv': dict(sorted(self.kv.items()))}

    def _merge_state(self, state: dict) -> None:
        for name, inc, st in state['members']:
            if st == ALIVE:
                self._alive(name, inc)
            else:  # a remote dead or suspect entry is only a suspicion here
                if name not in self.members:
                    continue
                self._suspect(name, inc, self.name)
        for key, value in state['kv'].items():
            self._merge_kv(key, value, local=False)

    async def _on_pushpull(self, caller: str, p: dict) -> dict:
        mine = self._state()
        self._merge_state(p)
        return mine

    async def _push_pull(self, peer: str) -> bool:
        if self._crosses is not None and self._crosses(peer):
            await self.rt.sleep(self.p['stream_timeout'])
            return False
        try:
            # memberlist dials with TCPTimeout, then sets the same deadline for the exchange
            out = await self.rt.rpc(peer, 'ml_pushpull', self._state(), 2 * self.p['stream_timeout'],
                                    connect_timeout=self.p['stream_timeout'])
        except (RpcError, RpcTimeout, RpcUnavailable):
            return False
        self._merge_state(out)
        return True

    async def _pushpull_loop(self) -> None:
        interval = self.p['pullpush_interval']
        await self.rt.sleep(self.rng.uniform(0, interval))
        while True:
            peers = self._k_random(1, lambda n, m: m.state == ALIVE)
            if peers:
                await self._push_pull(peers[0])
            await self.rt.sleep(interval)

    async def _join(self) -> int:
        joined = 0
        for seed in self.seeds:
            if await self._push_pull(seed):
                joined += 1
        self.stats['joins'] += joined
        return joined

    async def fast_join(self) -> int:
        """fastJoinMembersOnStartup: how many members answered. The full join starts when it returns."""
        seeds = list(self.seeds)
        self.rng.shuffle(seeds)
        wanted, reached = self.p['retransmit_factor'] * math.ceil(math.log10(len(seeds) + 1)), 0
        for seed in seeds:
            if reached == wanted:
                break
            reached += await self._push_pull(seed)
        self.stats['joins'] += reached
        self.rt.spawn(self._join_on_start(), 'memberlist-join')
        return reached

    async def _join_on_start(self) -> None:
        if not callable(self._seeds) and not self._seeds:
            return
        backoff = Backoff(self.rt.rng('memberlist-join'), self.p['min_join_backoff'], self.p['max_join_backoff'])
        for _ in range(self.p['max_join_retries']):
            if await self._join():
                return
            await self.rt.sleep(backoff.next_delay())

    async def leave(self) -> None:
        """KV.stopping: wait for this process's own updates to be sent, then for the news that it is gone. The
        process ends after this call."""
        await self._drained(self.kv_local, self.p['broadcast_timeout_on_shutdown'])
        self.leaving = True
        self._broadcast({'type': DEAD, 'node': self.name, 'inc': self.members[self.name].inc, 'from': self.name})
        await self._drained(self.ml_queue, self.p['leave_timeout'])

    async def _drained(self, queue: _Queue, timeout: float) -> None:
        deadline = self.rt.monotonic() + timeout
        while len(queue) and len(self.alive()) > 1 and self.rt.monotonic() < deadline:
            await self.rt.sleep(0.25)

    async def _rejoin_loop(self) -> None:
        interval = self.p['rejoin_interval']
        await self.rt.sleep(self.rng.uniform(1.0, interval) if interval > 1.0 else interval)
        while True:
            await self._join()
            await self.rt.sleep(interval)

    # --- the key-value surface ------------------------------------------------------------------

    @staticmethod
    def _copy(value: Any) -> Any:
        """The value as it crosses the codec: a fresh copy that shares nothing with the sender, with tuples turned
        into lists and keys into strings, as a value encoded on the wire comes back. Not a clone: copy.deepcopy
        would keep tuples and integer keys that no peer ever receives."""
        return json.loads(json.dumps(value))

    def _view(self, key: str) -> Any:
        """What a client sees: a copy, with every tombstone removed (dskit's KV.get)."""
        value = self.kv.get(key)
        if value is None:
            return None
        value = self._copy(value)
        codec = self.codecs[key]
        return codec.remove_tombstones(value, None) if hasattr(codec, 'remove_tombstones') else value

    def _merge_kv(self, key: str, incoming: Any, local: bool) -> bool:
        """dskit's mergeValueForKey: merge, drop tombstones older than left_ingesters_timeout, queue the
        change for gossip and notify watchers. A merge over an existing value from a local CAS is a
        local merge, which lets the codec turn entries missing from `incoming` into tombstones."""
        codec = self.codecs[key]
        current = self.kv.get(key)
        incoming = self._copy(incoming)
        if current is None:
            merged, change = incoming, self._copy(incoming)
        else:
            merged, change = codec.merge(current, incoming, local_cas=local)
        content = codec.content(change) if change is not None and hasattr(codec, 'content') else None
        if change is None or (content is not None and not content):
            return False
        if hasattr(codec, 'remove_tombstones'):
            limit = self.rt.wall() - self.p['left_ingesters_timeout']
            merged = codec.remove_tombstones(merged, limit)
            change = codec.remove_tombstones(change, limit)
            content = codec.content(change) if hasattr(codec, 'content') else content
        self.kv[key] = merged
        for ev in self.watchers.get(key, []):
            ev.set()
        if content is not None and not content:
            self._export()
            return True  # stored, but nothing left worth gossiping

        def invalidates(other: Any) -> bool:
            return (content is not None and other is not None and other[0] == key
                    and other[1] is not None and other[1] <= content)
        queue = self.kv_local if local else self.kv_gossip
        queue.add({'type': 'kv', 'key': key, 'value': change, 'node': None},
                  (key, frozenset(content)) if content is not None else None, invalidates)
        self._export()
        return True

    async def get(self, key: str) -> Any:
        self.rt.touch('ring:' + key, 'read')

        async def read() -> Any:
            return self._view(key)
        return await instrumented(self.rt, 'GET', read())

    async def cas(self, key: str, fn: Callable[[Any], Any]) -> None:
        """dskit's memberlist CAS: a local merge. When the merge sees no change (the ring stamps
        entries in whole seconds), sleep a second and run `fn` again, up to max_cas_retries times."""
        self.rt.touch('ring:' + key, 'write')
        await instrumented(self.rt, 'CAS', self._cas(key, fn))

    async def _cas(self, key: str, fn: Callable[[Any], Any]) -> None:
        for attempt in range(self.p['max_cas_retries']):
            if attempt > 0:
                await self.rt.sleep(self.p['no_change_retry_sleep'])
            new = fn(self._view(key))
            if new is None:
                return
            if self._merge_kv(key, new, local=True):
                return
        raise CasFailed('failed to CAS-update key %s: no change detected' % key)

    async def overwrite(self, key: str, value: Any, timeout: float) -> None:
        """One local merge of `value`, as the multi client mirrors a write: entries missing from it become
        tombstones, and a value that changes nothing fails. Nothing here waits, so the timeout is not used."""
        self.rt.touch('ring:' + key, 'write')

        async def once() -> None:
            if not self._merge_kv(key, value, local=True):
                raise CasFailed('failed to CAS-update key %s: no change detected' % key)
        await instrumented(self.rt, 'CAS', once())

    async def watch_key(self, key: str, fn: Callable[[Any], bool]) -> None:
        self.rt.touch('ring:' + key, 'read')
        ev = self.rt.event()
        self.watchers.setdefault(key, []).append(ev)
        try:
            if key in self.kv and not fn(self._view(key)):
                return
            while True:
                await ev.wait()
                ev.clear()
                if not fn(self._view(key)):
                    return
        finally:
            self.watchers[key].remove(ev)
