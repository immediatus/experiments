"""The hash ring: dskit's ring descriptor, lifecycler and ring client, as Mimir 3.2.7 vendors them.

Read from dskit's `ring/model.go`, `ring.go`, `replication_strategy.go`, `basic_lifecycler.go`,
`basic_lifecycler_delegates.go`, `token_generator.go`, `shard/shard.go`, and Mimir's
`pkg/distributor/instance_count.go`:
- an instance entry carries a heartbeat timestamp in whole seconds of its writer's clock, and merges
  take the strictly newer entry; at equal timestamps a LEFT tombstone wins;
- a local CAS turns every entry missing from the new value into a LEFT tombstone stamped now;
- an instance is healthy for an operation when its state suits it and the reader's clock is at most
  the heartbeat timeout past its timestamp;
- a key's replicas are the next distinct instances clockwise from it (distinct zones when zone-aware),
  extended past states the operation cannot use; a quorum of the set must be healthy;
- a tenant's shuffle shard is drawn from a generator seeded by md5(tenant), one per zone;
- a lifecycler registers with random tokens, heartbeats every period, and on stopping goes LEAVING and
  removes itself; the distributor counts healthy ACTIVE instances only at its own heartbeats.

Run: python3 -m unittest discover -s tests
"""
import hashlib
import random
import types
import unittest

import model_path  # noqa: F401
from cairn.media.gossip import GossipNode
from cairn.media.kv import CasFailed, ConsensusClient, ConsensusServer
from cairn.media.ring import (
    ACTIVE,
    IGNORE_UNHEALTHY,
    JOINING,
    LEAVING,
    LEFT,
    PENDING,
    READ,
    READ_NO_EXTEND,
    WRITE,
    EmptyRing,
    Lifecycler,
    Ring,
    RingClient,
    RingCodec,
    TooFewReplicas,
    shuffle_shard_seed,
    wait_instance_state,
)
from cairn.rt.sim import World


def inst(ts, state=ACTIVE, tokens=(), zone='', addr='a'):
    return {'addr': addr, 'zone': zone, 'state': state, 'tokens': sorted(tokens), 'timestamp': ts,
            'registered_timestamp': 1}


def desc(**instances):
    return {'ingesters': dict(instances)}


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class CodecTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.codec = RingCodec(self.clock)

    def merged(self, a, b, local_cas=False):
        out, _ = self.codec.merge(a, b, local_cas=local_cas)
        return out

    def histories(self, rng):
        """Every instance writes its own entry with rising timestamps and keeps its own tokens; it may end
        LEFT, possibly in the same second as its last write."""
        out = {}
        for i in range(6):
            tokens = rng.sample(range(i * 1000, i * 1000 + 1000), 4)
            versions, ts = [], 0
            for _ in range(rng.randint(1, 4)):
                ts += rng.randint(1, 3)
                versions.append(inst(ts, rng.choice([ACTIVE, JOINING, LEAVING]), tokens))
            if rng.random() < 0.5:
                versions.append(inst(ts if rng.random() < 0.5 else ts + 1, LEFT))
            out['i%d' % i] = versions
        return out

    def sample(self, rng, histories):
        return desc(**{name: rng.choice(v) for name, v in sorted(histories.items()) if rng.random() < 0.7})

    def test_merge_is_commutative_associative_and_idempotent(self):
        rng = random.Random(7)
        for _ in range(300):
            h = self.histories(rng)
            a, b, c = (self.sample(rng, h) for _ in range(3))
            self.assertEqual(self.merged(a, b), self.merged(b, a))
            self.assertEqual(self.merged(self.merged(a, b), c), self.merged(a, self.merged(b, c)))
            self.assertEqual(self.merged(a, a), a)

    def test_merge_leaves_its_inputs_alone(self):
        a = desc(x=inst(5, tokens=[1, 2]))
        b = desc(x=inst(6, tokens=[3]), y=inst(1, tokens=[4]))
        before = (repr(a), repr(b))
        self.codec.merge(a, b)
        self.assertEqual((repr(a), repr(b)), before)

    def test_the_change_is_the_entries_that_won(self):
        out, change = self.codec.merge(desc(x=inst(5), y=inst(5)), desc(x=inst(6), y=inst(4), z=inst(1)))
        self.assertEqual(sorted(change['ingesters']), ['x', 'z'])
        self.assertEqual(self.codec.content(change), {'x', 'z'})
        self.assertIsNone(self.codec.merge(out, desc(y=inst(4)))[1])

    def test_a_left_tombstone_wins_at_equal_timestamp_and_drops_its_tokens(self):
        out = self.merged(desc(x=inst(5, tokens=[1, 2])), desc(x=inst(5, LEFT, tokens=[1, 2])))
        self.assertEqual(out['ingesters']['x']['state'], LEFT)
        self.assertEqual(out['ingesters']['x']['tokens'], [])

    def test_an_older_active_copy_does_not_resurrect_a_tombstone(self):
        out = self.merged(desc(x=inst(9, LEFT)), desc(x=inst(8, ACTIVE, tokens=[1])))
        self.assertEqual(out['ingesters']['x']['state'], LEFT)

    def test_a_local_cas_turns_missing_entries_into_tombstones_stamped_now(self):
        out, change = self.codec.merge(desc(x=inst(5, tokens=[1]), y=inst(5, tokens=[2])), desc(x=inst(6, tokens=[1])),
                                       local_cas=True)
        self.assertEqual(out['ingesters']['y']['state'], LEFT)
        self.assertEqual(out['ingesters']['y']['timestamp'], 1000)
        self.assertEqual(sorted(change['ingesters']), ['x', 'y'])
        # a gossiped merge never deletes
        out = self.merged(desc(x=inst(5), y=inst(5)), desc(x=inst(6)))
        self.assertEqual(out['ingesters']['y']['state'], ACTIVE)

    def test_conflicting_tokens_go_to_the_non_leaving_then_the_lower_name(self):
        out = self.merged(desc(b=inst(5, tokens=[1, 2]), c=inst(5, LEAVING, tokens=[3])),
                          desc(a=inst(5, tokens=[2]), d=inst(5, tokens=[3])))
        tokens = {n: i['tokens'] for n, i in out['ingesters'].items()}
        self.assertEqual(tokens, {'a': [2], 'b': [1], 'c': [], 'd': [3]})

    def test_tombstones_older_than_the_limit_are_removed(self):
        d = desc(x=inst(5, LEFT), y=inst(9, LEFT), z=inst(1))
        self.assertEqual(sorted(self.codec.remove_tombstones(d, 6)['ingesters']), ['y', 'z'])
        self.assertEqual(sorted(self.codec.remove_tombstones(d, None)['ingesters']), ['z'])


def ring_of(n, now=1000, zones=None, tokens=32, seed=3, rf=3, **kw):
    rng = random.Random(seed)
    instances = {}
    for i in range(n):
        zone = zones[i % len(zones)] if zones else ''
        instances['ing-%02d' % i] = inst(now, tokens=rng.sample(range(2 ** 32), tokens), zone=zone, addr='ing-%02d' % i)
    return Ring(desc(**instances), replication_factor=rf, heartbeat_timeout=60.0,
                zone_awareness=bool(zones), now=lambda: now, **kw)


class ReplicationTest(unittest.TestCase):
    def test_replicas_are_the_next_distinct_instances_clockwise(self):
        ring = Ring(desc(a=inst(1000, tokens=[10, 40]), b=inst(1000, tokens=[20]), c=inst(1000, tokens=[30]),
                         d=inst(1000, tokens=[50])), replication_factor=3, heartbeat_timeout=60.0,
                    now=lambda: 1000)
        names = lambda key: [ring.name_of(i) for i in ring.get(key, WRITE).instances]  # noqa: E731
        self.assertEqual(names(15), ['b', 'c', 'a'])
        self.assertEqual(names(20), ['c', 'a', 'd'])  # the first token above the key, not at it
        self.assertEqual(names(55), ['a', 'b', 'c'])  # wraps around

    def test_replicas_are_distinct_and_in_distinct_zones_when_zone_aware(self):
        ring = ring_of(12, zones=['z1', 'z2', 'z3'])
        rng = random.Random(1)
        for _ in range(500):
            rs = ring.get(rng.getrandbits(32), WRITE).instances
            self.assertEqual(len(rs), 3)
            self.assertEqual(len({ring.name_of(i) for i in rs}), 3)
            self.assertEqual(len({i['zone'] for i in rs}), 3)

    def test_an_instance_is_healthy_exactly_until_its_heartbeat_is_a_timeout_old(self):
        for now, healthy in ((1060, True), (1061, False)):
            ring = Ring(desc(a=inst(1000, tokens=[1])), replication_factor=1, heartbeat_timeout=60.0,
                        now=lambda now=now: now)
            if healthy:
                self.assertEqual(len(ring.get(5, WRITE).instances), 1)
            else:
                with self.assertRaises(TooFewReplicas):
                    ring.get(5, WRITE)

    def test_a_quorum_of_the_replica_set_must_be_healthy(self):
        def ring(stale):
            return Ring(desc(a=inst(1000 - (100 if 'a' in stale else 0), tokens=[10]),
                             b=inst(1000 - (100 if 'b' in stale else 0), tokens=[20]),
                             c=inst(1000 - (100 if 'c' in stale else 0), tokens=[30])),
                        replication_factor=3, heartbeat_timeout=60.0, now=lambda: 1000)
        rs = ring('a').get(5, WRITE)
        self.assertEqual((len(rs.instances), rs.max_errors), (2, 0))
        with self.assertRaises(TooFewReplicas):
            ring('ab').get(5, WRITE)

    def test_the_ignore_unhealthy_strategy_needs_one_healthy_replica(self):
        # dskit's ignoreUnhealthyInstancesReplicationStrategy (the store-gateway ring): the healthy part of the
        # set, all but one of which may fail; an error only when none is healthy
        def ring(stale):
            return Ring(desc(a=inst(1000 - (100 if 'a' in stale else 0), tokens=[10]),
                             b=inst(1000 - (100 if 'b' in stale else 0), tokens=[20]),
                             c=inst(1000 - (100 if 'c' in stale else 0), tokens=[30])),
                        replication_factor=3, heartbeat_timeout=60.0, now=lambda: 1000, strategy=IGNORE_UNHEALTHY)
        rs = ring('ab').get(5, WRITE)
        self.assertEqual(([ring('ab').name_of(i) for i in rs.instances], rs.max_errors), (['c'], 0))
        rs = ring('').get(5, WRITE)
        self.assertEqual((len(rs.instances), rs.max_errors), (3, 2))
        with self.assertRaises(TooFewReplicas):
            ring('abc').get(5, WRITE)

    def test_a_joining_instance_extends_the_write_set_and_raises_the_quorum(self):
        ring = Ring(desc(a=inst(1000, JOINING, tokens=[10]), b=inst(1000, tokens=[20]), c=inst(1000, tokens=[30]),
                         d=inst(1000, tokens=[40])), replication_factor=3, heartbeat_timeout=60.0, now=lambda: 1000)
        rs = ring.get(5, WRITE)
        self.assertEqual(sorted(ring.name_of(i) for i in rs.instances), ['b', 'c', 'd'])
        self.assertEqual(rs.max_errors, 0)  # 4 in the set, so 3 must succeed
        rs = ring.get(5, READ)  # READ also extends past JOINING, and cannot use it either
        self.assertEqual((sorted(ring.name_of(i) for i in rs.instances), rs.max_errors), (['b', 'c', 'd'], 0))

    def test_a_leaving_instance_serves_reads_not_writes(self):
        ring = Ring(desc(a=inst(1000, LEAVING, tokens=[10]), b=inst(1000, tokens=[20]), c=inst(1000, tokens=[30]),
                         d=inst(1000, tokens=[40])), replication_factor=3, heartbeat_timeout=60.0, now=lambda: 1000)
        self.assertEqual(sorted(ring.name_of(i) for i in ring.get(5, READ).instances), ['a', 'b', 'c'])
        self.assertEqual(sorted(ring.name_of(i) for i in ring.get(5, WRITE).instances), ['b', 'c', 'd'])


class WholeRingReadTest(unittest.TestCase):
    """dskit's GetReplicationSetForOperation without zones, with Mimir's readNoExtend (ACTIVE or PENDING):
    every healthy instance, of which max(total, RF) - RF/2 must answer."""

    def ring(self, **states):
        return Ring(desc(**{n: inst(ts, st, tokens=[10 * (i + 1)]) for i, (n, (st, ts)) in enumerate(sorted(states.items()))}),
                    replication_factor=3, heartbeat_timeout=60.0, now=lambda: 1000)

    def test_all_healthy_six_tolerate_one_error(self):
        rs = self.ring(**{c: (ACTIVE, 1000) for c in 'abcdef'}).replication_set_for_operation(READ_NO_EXTEND)
        self.assertEqual((len(rs.instances), rs.max_errors), (6, 1))

    def test_one_unhealthy_of_six_leaves_no_error_to_spare(self):
        rs = self.ring(**{c: (ACTIVE, 1000 if c != 'f' else 900) for c in 'abcdef'}).replication_set_for_operation(READ_NO_EXTEND)
        self.assertEqual((len(rs.instances), rs.max_errors), (5, 0))

    def test_two_unhealthy_of_six_refuse_the_read(self):
        with self.assertRaises(TooFewReplicas):
            self.ring(**{c: (ACTIVE, 1000 if c not in 'ef' else 900) for c in 'abcdef'}).replication_set_for_operation(READ_NO_EXTEND)

    def test_a_leaving_instance_is_unhealthy_for_reads_without_extension(self):
        rs = self.ring(a=(LEAVING, 1000), b=(ACTIVE, 1000), c=(PENDING, 1000), d=(ACTIVE, 1000)).replication_set_for_operation(READ_NO_EXTEND)
        self.assertEqual(sorted(self.ring(a=(LEAVING, 1000), b=(ACTIVE, 1000), c=(PENDING, 1000), d=(ACTIVE, 1000)).name_of(i) for i in rs.instances), ['b', 'c', 'd'])
        self.assertEqual(rs.max_errors, 0)

    def test_fewer_instances_than_the_replication_factor_still_need_two(self):
        rs = self.ring(a=(ACTIVE, 1000), b=(ACTIVE, 1000)).replication_set_for_operation(READ_NO_EXTEND)
        self.assertEqual(rs.max_errors, 0)
        with self.assertRaises(TooFewReplicas):
            self.ring(a=(ACTIVE, 1000), b=(ACTIVE, 900)).replication_set_for_operation(READ_NO_EXTEND)

    def test_an_empty_ring_is_an_error(self):
        with self.assertRaises(EmptyRing):
            Ring(None, replication_factor=3, heartbeat_timeout=60.0, now=lambda: 1000).replication_set_for_operation(READ_NO_EXTEND)

class ShuffleShardTest(unittest.TestCase):
    def tenants(self):
        return ['tenant-%d' % i for i in range(200)]

    def test_a_shard_is_stable_while_membership_is(self):
        a, b = ring_of(30, seed=3), ring_of(30, seed=3)
        for t in self.tenants():
            self.assertEqual(a.shuffle_shard(t, 6).names(), b.shuffle_shard(t, 6).names())
            self.assertEqual(len(a.shuffle_shard(t, 6).names()), 6)

    def test_adding_an_instance_moves_at_most_about_one_member_per_shard(self):
        before = ring_of(30, seed=3)
        grown = ring_of(31, seed=3)  # the same 30 instances (same draws) plus one
        moved = [len(set(before.shuffle_shard(t, 6).names()) - set(grown.shuffle_shard(t, 6).names()))
                 for t in self.tenants()]
        self.assertLessEqual(max(moved), 1)
        self.assertLess(sum(moved) / len(moved), 0.5)  # 6 of 31 members: about one tenant in five moves

    def test_a_zone_aware_shard_takes_the_same_count_from_each_zone(self):
        ring = ring_of(30, zones=['z1', 'z2', 'z3'])
        for t in self.tenants()[:50]:
            shard = ring.shuffle_shard(t, 7)  # rounded up to 3 per zone
            zones = [shard.instance(n)['zone'] for n in shard.names()]
            self.assertEqual(sorted(zones), ['z1'] * 3 + ['z2'] * 3 + ['z3'] * 3)

    def test_different_tenants_get_different_shards(self):
        ring = ring_of(30)
        shards = {tuple(ring.shuffle_shard(t, 6).names()) for t in self.tenants()}
        self.assertGreater(len(shards), 190)

    def test_the_seed_is_md5_of_the_tenant_with_the_zone_after_a_nul(self):
        # dskit's ShuffleShardSeed: each zone gets its own generator, so growing one zone or adding a
        # zone leaves the other zones' picks alone
        for zone, data in (('', b'tenant-1'), ('z2', b'tenant-1\x00z2')):
            want = int.from_bytes(hashlib.md5(data).digest()[:8], 'big', signed=True)
            self.assertEqual(shuffle_shard_seed('tenant-1', zone), want)

    def test_size_zero_is_the_whole_ring(self):
        ring = ring_of(10)
        self.assertEqual(len(ring.shuffle_shard('t', 0).names()), 10)

    def test_a_shard_larger_than_the_ring_is_the_whole_ring(self):
        for zones in (None, ['z1', 'z2', 'z3']):
            ring = ring_of(9, zones=zones)
            self.assertEqual(ring.shuffle_shard('t', 60).names(), ring.names())

    @staticmethod
    def joined(ring, times):
        """The same ring with each instance's registration time, in name order; the missing ones joined at 1."""
        desc = {n: dict(i, registered_timestamp=dict(zip(ring.names(), times)).get(n, 1))
                for n, i in ring.desc['ingesters'].items()}
        return Ring({'ingesters': desc}, ring.rf, ring.timeout, ring.zone_aware, ring.now)

    def at(self, ring, t):
        """The ring as it was at time `t`: without the instances that joined later."""
        return Ring({'ingesters': {n: i for n, i in ring.desc['ingesters'].items() if i['registered_timestamp'] <= t}},
                    ring.rf, ring.timeout, ring.zone_aware, ring.now)

    def test_lookback_holds_every_shard_the_tenant_had_within_it(self):
        for zones in (None, ['z1', 'z2', 'z3']):
            ring = self.joined(ring_of(30, zones=zones), [900, 920, 940, 960, 980, 300])
            extended = 0
            for tenant in self.tenants():
                wide = set(ring.shuffle_shard_with_lookback(tenant, 6, lookback=200, now=1000).names())
                for t in (800, 899, 900, 930, 950, 970, 1000):
                    self.assertLessEqual(set(self.at(ring, t).shuffle_shard(tenant, 6).names()), wide)
                now = set(ring.shuffle_shard(tenant, 6).names())
                extended += len(wide) > len(now)
            self.assertGreater(extended, 20)

    def test_lookback_takes_a_recent_instance_as_an_extra_and_an_older_one_as_a_member(self):
        ring = self.joined(ring_of(30), [])
        for tenant in self.tenants()[:20]:
            member = ring.shuffle_shard(tenant, 6).names()[0]
            for registered, size in ((800, 7), (799, 6)):  # registered exactly a lookback ago is still recent
                desc = {n: dict(i, registered_timestamp=registered if n == member else 1)
                        for n, i in ring.desc['ingesters'].items()}
                wide = Ring({'ingesters': desc}, 3, 60.0, False, ring.now).shuffle_shard_with_lookback(
                    tenant, 6, lookback=200, now=1000)
                self.assertEqual(len(wide.names()), size)
                self.assertIn(member, wide.names())

    def test_lookback_returns_the_whole_ring_when_every_instance_is_recent(self):
        ring = ring_of(30)
        fresh = self.joined(ring, [900] * 30)
        self.assertEqual(fresh.shuffle_shard_with_lookback('t', 6, lookback=200, now=1000).names(), ring.names())

    def test_lookback_of_zero_is_the_plain_shard_and_size_zero_the_whole_ring(self):
        ring = self.joined(ring_of(30), [1000] * 10)
        for tenant in self.tenants()[:20]:
            self.assertEqual(ring.shuffle_shard_with_lookback(tenant, 6, lookback=0, now=1000).names(),
                             ring.shuffle_shard(tenant, 6).names())
        self.assertEqual(len(ring.shuffle_shard_with_lookback('t', 0, lookback=200, now=1000).names()), 30)

    def test_the_writable_count_ignores_heartbeats_and_states_and_skips_members_without_tokens(self):
        desc = ring_of(5).desc
        names = sorted(desc['ingesters'])
        desc['ingesters'][names[0]]['timestamp'] = -300  # silent for five minutes
        desc['ingesters'][names[1]]['state'] = LEAVING
        desc['ingesters'][names[2]]['tokens'] = []
        ring = Ring(desc, 3, 60.0, now=lambda: 0.0)
        self.assertEqual(ring.writable_instances_with_tokens_count(), 4)
        self.assertLess(ring.healthy_count(), 4)


class Env:
    """N processes on one backend, each with a lifecycler and a ring client."""

    def __init__(self, backend, n=3, seed=1, **lc):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        self.names = ['d%d' % i for i in range(n)]
        self.lc, self.ring = {}, {}
        if backend == 'consul':
            ConsensusServer(self.w.node('consul'))
            self.w.run(until=12.0)  # Consul is up and has elected itself before the ring's users start
        for name in self.names:
            rt = self.w.node(name)
            if backend == 'consul':
                kv = ConsensusClient(rt, 'consul')
            else:
                kv = GossipNode(rt, self.names[:1], {'ring': RingCodec(rt.wall)})
            self.lc[name] = Lifecycler(rt, kv, 'ring', name, zone='', num_tokens=128, **lc)
            self.ring[name] = RingClient(rt, kv, 'ring')
        self.backend = backend

    def run(self, until):
        self.w.run(until=until)
        self.w.end()  # a failed task is reported only at the end of a run
        assert not self.w.errors, self.w.errors

    def states(self, viewer):
        d = self.ring[viewer].ring.desc
        return {n: i['state'] for n, i in sorted(d['ingesters'].items())}


class LifecycleTest(unittest.TestCase):
    """The same ring code over both key-value backends."""

    def test_a_registration_that_cannot_cas_ends_the_lifecycler_with_its_error(self):
        # BasicLifecycler.starting: registerInstance's error fails the service; nothing heartbeats
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(w.node('consul'), election_timeout=1000.0)  # no leader for the whole run: every CAS fails
        rt = w.node('d0')
        lc = Lifecycler(rt, ConsensusClient(rt, 'consul'), 'ring', 'd0', num_tokens=8)
        w.run(until=30.0)  # 10 attempts, at most 1 s apart
        w.end()
        self.assertEqual(w.errors, [])
        self.assertTrue(lc.registered.is_set())
        self.assertIsInstance(lc.error, CasFailed)
        self.assertEqual(lc.stats['heartbeats'], 0)
        ok = Env('consul', n=1)
        ok.run(20)
        self.assertTrue(ok.lc['d0'].registered.is_set())
        self.assertIsNone(ok.lc['d0'].error)

    def test_instances_register_heartbeat_and_leave_on_both_backends(self):
        for backend in ('consul', 'gossip'):
            env = Env(backend)
            env.run(60)
            for viewer in env.names:
                self.assertEqual(env.states(viewer), {'d0': ACTIVE, 'd1': ACTIVE, 'd2': ACTIVE}, backend)
                self.assertEqual(env.ring[viewer].ring.healthy_count(WRITE), 3, backend)
            now = env.w.nodes['d0'].wall()
            for i in env.ring['d0'].ring.desc['ingesters'].values():  # each heartbeat is under 15 s old
                self.assertLess(now - i['timestamp'], 15.0 + 1.0 + 1.0, backend)

            async def stop():
                await env.lc['d2'].stop()
            env.w.nodes['d2'].spawn(stop(), 'stop')
            env.run(90)
            for viewer in ('d0', 'd1'):
                self.assertEqual(env.states(viewer), {'d0': ACTIVE, 'd1': ACTIVE}, backend)

    def test_tokens_do_not_collide_and_are_kept_on_rejoin(self):
        env = Env('gossip')
        env.run(60)
        d = env.ring['d0'].ring.desc['ingesters']
        tokens = [t for i in d.values() for t in i['tokens']]
        self.assertEqual(len(tokens), 3 * 128)
        self.assertEqual(len(set(tokens)), len(tokens))

    def test_a_restarted_instance_keeps_the_tokens_its_entry_still_holds(self):
        # a crash leaves the entry in the ring; the next incarnation (with its own random draws) finds
        # it and keeps its tokens, so its series land where they did before
        env = Env('gossip')
        env.run(60)
        before = list(env.lc['d2'].tokens)
        env.w.crash('d2')
        env.run(70)

        def main(rt):
            async def run():
                kv = GossipNode(rt, env.names[:1], {'ring': RingCodec(rt.wall)})
                await rt.sleep(5.0)  # join, and receive the ring by push-pull
                env.lc['d2'] = Lifecycler(rt, kv, 'ring', 'd2', num_tokens=128)
            return run()
        env.w.restart('d2', main)
        env.run(120)
        self.assertEqual(env.lc['d2'].tokens, before)
        self.assertEqual(env.ring['d0'].ring.instance('d2')['tokens'], before)

    def test_a_crashed_instance_turns_unhealthy_a_timeout_after_its_last_heartbeat(self):
        env = Env('gossip')
        env.run(60)
        env.w.crash('d2')
        last = env.ring['d0'].ring.desc['ingesters']['d2']['timestamp']
        t = 60.0
        while env.ring['d0'].ring.healthy_count(WRITE) == 3:
            t += 0.5
            env.run(t)
        # the reader's clock is past last + 60 s, judged in whole seconds of the writer's clock
        self.assertGreater(env.w.nodes['d0'].wall(), last + 60)
        self.assertLess(env.w.nodes['d0'].wall(), last + 62)

    def test_the_distributor_count_is_zero_until_its_first_heartbeat(self):
        # over Consul, whose users start at 12 s: a gossip entry stamped in the simulation's first second has
        # timestamp 0, which no merge takes for news
        env = Env('consul', n=2)
        env.run(until=26.0)  # both registered, and the first heartbeat a period (15 s) after that
        self.assertEqual(sorted(env.states('d0')), ['d0', 'd1'])
        self.assertEqual(env.lc['d0'].healthy_instances_count, 0)
        env.run(until=31.0)
        self.assertEqual(env.lc['d0'].healthy_instances_count, 2)

    def test_the_distributor_count_moves_only_at_its_own_heartbeat(self):
        # Mimir divides global limits by this count; it lags the ring by up to a heartbeat period
        env = Env('gossip', n=4)
        env.run(60)
        self.assertEqual(env.lc['d0'].healthy_instances_count, 4)
        env.w.crash('d3')
        last = env.ring['d0'].ring.desc['ingesters']['d3']['timestamp']
        t, seen_ring, seen_count = 60.0, None, None
        while seen_count is None:
            t += 0.25
            env.run(t)
            if seen_ring is None and env.ring['d0'].ring.healthy_count(WRITE) == 3:
                seen_ring = t
            if env.lc['d0'].healthy_instances_count == 3:
                seen_count = t
        self.assertIsNotNone(seen_ring)
        self.assertGreaterEqual(seen_count, seen_ring)
        self.assertLessEqual(seen_count - seen_ring, 15.0 + 0.5)
        self.assertGreater(env.w.nodes['d0'].wall(), last + 60)

    def test_an_unhealthy_instance_is_forgotten_after_ten_timeouts(self):
        env = Env('gossip', auto_forget_periods=10)
        env.run(60)
        env.w.crash('d2')
        env.run(60 + 10 * 60 - 30)
        self.assertIn('d2', env.ring['d0'].ring.desc['ingesters'])
        env.run(60 + 10 * 60 + 30)
        self.assertNotIn('d2', env.ring['d0'].ring.desc['ingesters'])


class TombstoneTest(unittest.TestCase):
    def test_a_stale_copy_resurrects_an_instance_once_its_tombstone_expires(self):
        # the tombstone guards for -memberlist.left-ingesters-timeout (5 min); an older copy arriving
        # later (a node that was partitioned away) brings the instance back with its old heartbeat
        w = World(seed=1)
        rt = w.node('a')
        node = GossipNode(rt, [], {'ring': RingCodec(rt.wall)})
        old = desc(x=inst(int(rt.wall()) + 1, tokens=[1, 2]))
        out = []

        async def run():
            await rt.sleep(2.0)
            await node.cas('ring', lambda v: old)
            await rt.sleep(2.0)
            await node.cas('ring', lambda v: desc(y=inst(int(rt.wall()), tokens=[3])))  # x missing: LEFT
            node._merge_kv('ring', old, local=False)
            out.append(sorted((await node.get('ring'))['ingesters']))
            await rt.sleep(301.0)
            await node.cas('ring', lambda v: desc(y=inst(int(rt.wall()), tokens=[3])))
            node._merge_kv('ring', old, local=False)
            out.append(sorted((await node.get('ring'))['ingesters']))
        rt.spawn(run(), 'run')
        w.run(until=400)
        self.assertEqual(w.errors, [])
        self.assertEqual(out, [['y'], ['x', 'y']])


class WaitInstanceState(unittest.TestCase):
    """dskit's ring.WaitInstanceState, which every component that joins a ring waits on."""

    def test_it_polls_the_view_backing_off_from_100_ms_to_1_s(self):
        w = World(seed=1)
        rt = w.node('c')
        view = types.SimpleNamespace(ring=types.SimpleNamespace(desc={'ingesters': {}}))
        done = []

        async def waiter():
            await wait_instance_state(rt, view, 'c', ACTIVE)
            done.append(round(rt.monotonic(), 6))
        rt.spawn(waiter(), 'wait')
        w.at(0.5, lambda: view.ring.desc['ingesters'].__setitem__('c', {'state': JOINING}))
        w.at(1.0, lambda: view.ring.desc['ingesters'].__setitem__('c', {'state': ACTIVE}))
        w.run(until=10.0)
        self.assertEqual(done, [1.5])  # checks at 0, 0.1, 0.3, 0.7, 1.5: the first after ACTIVE
