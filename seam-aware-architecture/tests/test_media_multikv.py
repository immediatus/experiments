"""The multi KV client: one ring key held in two stores while a deployment moves from one to the other.

dskit's `kv/multi.go`, `kv/consul/client.go` and the memberlist client at Mimir 3.2.7's pin:
- every read, watch and check-and-set uses the primary, and a check-and-set then writes its result to the other;
- that second write is synchronous, bounded by `mirror-timeout` (2 s) and only counted when it fails. Into Consul
  it is a check-and-set of up to 10 attempts whose pauses do not watch the timeout. Into memberlist it is one
  attempt and a merge: a member missing from the mirrored value becomes a tombstone;
- a switch of the primary moves the watches at once and leaves a check-and-set in flight on the old primary;
- each process applies the switch when it rereads the overrides.

Run: python3 -m unittest discover -s tests
"""
import tempfile
import unittest

import model_path  # noqa: F401
from cairn.media.gossip import GossipNode
from cairn.media.kv import ConsensusClient, ConsensusServer
from cairn.media.multikv import MultiClient, multi_kv
from cairn.media.overrides import ConfigMap, Overrides, RuntimeConfig
from cairn.media.ring import LEFT, RingCodec
from cairn.rt.real import RealCluster
from cairn.rt.sim import World

LEADER = 11.0  # Consul has elected itself by then


class Merge:
    """A grow-only map of field -> number: merging keeps the larger number."""

    def merge(self, local, incoming, local_cas=False):
        local = dict(local or {})
        change = {f: v for f, v in sorted(incoming.items()) if f not in local or v > local[f]}
        return dict(local, **change), change or None


class Env:
    def __init__(self, seed=1, codec=Merge, names=('a',), latency=0.001, **kw):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: latency)
        ConsensusServer(self.w.node('consul'))
        self.rt, self.consul, self.gossip, self.kv = {}, {}, {}, {}
        for name in names:
            rt = self.rt[name] = self.w.node(name)
            made = codec(rt.wall) if codec is RingCodec else codec()
            self.consul[name] = ConsensusClient(rt, 'consul')
            self.gossip[name] = GossipNode(rt, [names[0]], {'k': made})
            args = dict({'primary': 'consul', 'mirror_enabled': True}, **kw)
            self.kv[name] = MultiClient(rt, {'consul': self.consul[name], 'memberlist': self.gossip[name]}, **args)
        self.w.run(until=LEADER)

    def do(self, coro, name='a', within=60.0):
        """Run one client call to its end; returns its result and how long it took."""
        box = []

        async def run():
            t0 = self.rt[name].monotonic()
            out = await coro
            box.append((out, self.rt[name].monotonic() - t0))
        self.rt[name].spawn(run(), 'call')
        self.w.run(until=self.w.now() + within)
        self.w.end()
        assert not self.w.errors, self.w.errors
        assert box, 'the call did not end'
        return box[0]

    def metric(self, name, node='a', **labels):
        return [r[4] for r in self.w.recorder.metrics if r[1] == node and r[2] == name and labels.items() <= r[3].items()]


class Primary(unittest.TestCase):
    def test_reads_and_cas_go_to_the_primary(self):
        e = Env(mirror_enabled=False)
        e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))
        self.assertEqual(e.do(e.consul['a'].get('k'))[0], {'x': 1})
        self.assertIsNone(e.do(e.gossip['a'].get('k'))[0])
        self.assertEqual(e.do(e.kv['a'].get('k'))[0], {'x': 1})
        e.kv['a'].apply({'primary': 'memberlist'})
        self.assertIsNone(e.do(e.kv['a'].get('k'))[0])

    def test_two_different_known_stores_are_needed(self):
        e = Env()
        with self.assertRaises(ValueError):
            MultiClient(e.rt['a'], {'consul': e.consul['a']}, 'consul')
        with self.assertRaises(ValueError):
            MultiClient(e.rt['a'], {'consul': e.consul['a'], 'memberlist': e.gossip['a']}, 'etcd')


class Mirror(unittest.TestCase):
    def test_a_successful_cas_is_mirrored_once_with_the_value_written(self):
        e = Env()
        seen = []
        e.do(e.kv['a'].cas('k', lambda v: seen.append(v) or {'x': 1}))
        self.assertEqual(seen, [None])  # the caller's function runs against the primary only
        self.assertEqual(e.do(e.gossip['a'].get('k'))[0], {'x': 1})
        self.assertEqual(e.metric('multikv_mirror_writes_total'), [1])
        self.assertEqual(e.metric('multikv_mirror_write_errors_total'), [])

    def test_a_cas_that_writes_nothing_is_not_mirrored(self):
        e = Env()
        e.do(e.kv['a'].cas('k', lambda v: None))
        self.assertEqual(e.metric('multikv_mirror_writes_total'), [])

    def test_into_consul_the_mirror_overwrites_and_into_memberlist_it_merges(self):
        e = Env(primary='memberlist')
        e.do(e.consul['a'].cas('k', lambda v: {'old': 9}))
        e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))
        self.assertEqual(e.do(e.consul['a'].get('k'))[0], {'x': 1})  # 'old' is gone
        e = Env(primary='consul')
        e.do(e.gossip['a'].cas('k', lambda v: {'old': 9}))
        e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))
        self.assertEqual(e.do(e.gossip['a'].get('k'))[0], {'old': 9, 'x': 1})

    def test_a_ring_member_missing_from_the_mirrored_value_is_marked_left(self):
        e = Env(codec=RingCodec)

        def member(t):
            return {'addr': 'x', 'timestamp': t, 'state': 'ACTIVE', 'tokens': [t], 'zone': '', 'registered': 1}
        e.do(e.gossip['a'].cas('k', lambda v: {'ingesters': {'m1': member(1), 'm2': member(2)}}))
        e.do(e.kv['a'].cas('k', lambda v: {'ingesters': {'m1': member(3)}}))
        held = e.gossip['a'].kv['k']['ingesters']
        self.assertEqual((held['m1']['timestamp'], held['m2']['state']), (3, LEFT))

    def test_a_mirror_write_memberlist_already_has_fails_once_and_is_counted(self):
        e = Env()
        e.do(e.gossip['a'].cas('k', lambda v: {'x': 1}))
        _, took = e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))
        self.assertLess(took, 0.1)  # one attempt, without the 1 s pause of a memberlist CAS that retries
        self.assertEqual(e.metric('multikv_mirror_write_errors_total'), [1])

    def test_a_failed_mirror_write_is_counted_and_does_not_fail_the_cas(self):
        e = Env(primary='memberlist')
        e.w.crash('consul')
        e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))
        self.assertEqual(e.do(e.kv['a'].get('k'))[0], {'x': 1})
        self.assertEqual(e.metric('multikv_mirror_writes_total'), [1])
        self.assertEqual(e.metric('multikv_mirror_write_errors_total'), [1])

    def test_a_silent_consul_holds_the_caller_past_the_mirror_timeout(self):
        # the first read waits out the 2 s; nine pauses of one draw under 1 s follow, each with no request
        took = []
        for seed in range(12):
            e = Env(seed=seed, primary='memberlist')
            e.w.crash('consul', host=True)
            took.append(e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))[1])
        self.assertGreaterEqual(min(took), 2.0)
        self.assertLessEqual(max(took), 11.0)
        self.assertGreater(max(took), 8.0)

    def test_a_plain_cas_keeps_its_own_timeout(self):
        e = Env()
        e.w.crash('consul', host=True)
        box = []

        async def call():
            try:
                await e.consul['a'].cas('k', lambda v: {'x': 1})
            except Exception as x:  # noqa: BLE001 - the time it took is what is tested
                box.append((type(x).__name__, e.rt['a'].monotonic()))
        t0 = e.rt['a'].monotonic()
        e.rt['a'].spawn(call(), 'call')
        e.w.run(until=LEADER + 400)
        self.assertEqual(box[0][0], 'CasFailed')
        self.assertGreaterEqual(box[0][1] - t0, 200.0)  # ten reads of 20 s each


class Switch(unittest.TestCase):
    def test_a_switch_during_cas_finishes_on_the_old_primary(self):
        e = Env(latency=0.05)

        async def flip():
            await e.rt['a'].sleep(0.06)  # between the CAS's read and its write
            e.kv['a'].apply({'primary': 'memberlist'})
        e.rt['a'].spawn(flip(), 'flip')
        e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))
        self.assertEqual(e.do(e.consul['a'].get('k'))[0], {'x': 1})
        self.assertEqual(e.do(e.gossip['a'].get('k'))[0], {'x': 1})  # mirrored into the store that is now primary

    def test_a_switch_moves_the_watch(self):
        e = Env(mirror_enabled=False)
        seen = []
        e.rt['a'].spawn(e.kv['a'].watch_key('k', lambda v: seen.append(v) or True), 'watch')
        e.do(e.consul['a'].cas('k', lambda v: {'x': 1}))
        e.kv['a'].apply({'primary': 'memberlist'})
        e.do(e.consul['a'].cas('k', lambda v: {'x': 2}))
        e.do(e.gossip['a'].cas('k', lambda v: {'x': 3}))
        self.assertEqual(seen, [{'x': 1}, {'x': 3}])

    def test_a_switch_moves_a_watch_started_in_the_same_instant(self):
        e = Env(mirror_enabled=False)
        seen = []

        async def both():
            e.rt['a'].spawn(e.kv['a'].watch_key('k', lambda v: seen.append(v) or True), 'watch')
            await e.rt['a'].sleep(0)
            e.kv['a'].apply({'primary': 'memberlist'})
        e.do(both())
        e.do(e.gossip['a'].cas('k', lambda v: {'x': 3}))
        self.assertEqual(seen, [{'x': 3}])

    def test_a_watch_ends_when_its_callback_says_so_and_when_cancelled(self):
        e = Env()
        e.do(e.kv['a'].cas('k', lambda v: {'x': 1}))
        e.do(e.kv['a'].watch_key('k', lambda v: False))
        seen = []
        task = e.rt['a'].spawn(e.kv['a'].watch_key('k', lambda v: seen.append(v) or True), 'watch')
        e.w.run(until=e.w.now() + 20)
        task.cancel()
        e.w.run(until=e.w.now() + 1)
        e.do(e.consul['a'].cas('k', lambda v: {'x': 2}))
        self.assertEqual(seen, [{'x': 1}])

    def test_an_empty_section_or_an_unknown_store_changes_nothing(self):
        e = Env()
        kv = e.kv['a']
        kv.apply({'primary': 'memberlist', 'mirror_enabled': False})
        for cfg in ({}, {'primary': None, 'mirror_enabled': None}, {'primary': 'etcd'}):
            kv.apply(cfg)
            self.assertEqual((kv.primary, kv.mirror_enabled), ('memberlist', False))

    def test_metrics_report_primary_and_mirroring(self):
        e = Env(mirror_enabled=False)
        e.kv['a'].apply({'primary': 'memberlist', 'mirror_enabled': True})
        self.assertEqual(e.metric('multikv_primary_store', store='consul'), [1, 0])
        self.assertEqual(e.metric('multikv_primary_store', store='memberlist'), [0, 1])
        self.assertEqual(e.metric('multikv_mirror_enabled'), [0, 1])


class FromOverrides(unittest.TestCase):
    def deployment(self):
        w = World(seed=3)
        cm = ConfigMap(w, 'overrides', {'multi_kv_config': {'mirror_enabled': True}})
        ConsensusServer(w.node('consul'))
        kv = {}

        def pod(name, start):
            rt = w.node(name)
            cm.mount(name)

            async def main():
                await rt.sleep(start)
                config = RuntimeConfig(rt)
                await config.start()
                stores = {'consul': ConsensusClient(rt, 'consul'), 'memberlist': GossipNode(rt, [], {'k': Merge()})}
                kv[name] = multi_kv(stores, Overrides(config, {}), primary='consul')(rt)
            rt.spawn(main(), 'main')
        return w, cm, kv, pod

    def test_the_processes_switch_one_by_one(self):
        w, cm, kv, pod = self.deployment()
        for i in range(6):
            pod('p%d' % i, 1.3 * i)
        w.run(until=100)
        self.assertEqual({c.mirror_enabled for c in kv.values()}, {True})  # loaded before the client was made
        cm.publish({'multi_kv_config': {'mirror_enabled': True, 'primary': 'memberlist'}})
        counts = []
        for t in range(101, 202):
            w.run(until=t)
            counts.append(sum(c.primary == 'memberlist' for c in kv.values()))
        self.assertEqual((counts[0], counts[-1]), (0, 6))
        self.assertEqual(counts, sorted(counts))
        self.assertGreater(len([c for c in counts if 0 < c < 6]), 10)  # seconds with both stores primary somewhere

    def test_removing_the_section_leaves_running_processes_where_they_are_and_new_ones_on_their_flags(self):
        w, cm, kv, pod = self.deployment()
        pod('old', 0)
        cm.publish({'multi_kv_config': {'primary': 'memberlist', 'mirror_enabled': True}})
        w.run(until=150)
        cm.publish({})
        w.run(until=300)
        pod('new', 0)
        w.run(until=310)
        self.assertEqual((kv['old'].primary, kv['new'].primary), ('memberlist', 'consul'))


class RealMode(unittest.TestCase):
    def test_the_same_client_runs_on_the_real_runtime(self):
        with tempfile.TemporaryDirectory() as base:
            cluster = RealCluster(base, seed=1)
            srv, a = cluster.node('consul'), cluster.node('a')
            out, seen, done = [], [], []

            async def serve():
                ConsensusServer(srv, election_timeout=0.05)
            cluster.spawn(srv, serve(), 'main')

            async def run():
                gossip = GossipNode(a, [], {'k': Merge()})
                kv = MultiClient(a, {'consul': ConsensusClient(a, 'consul', cas_retry_delay=0.05), 'memberlist': gossip},
                                 'consul', mirror_enabled=True)
                await a.sleep(0.3)
                a.spawn(kv.watch_key('k', lambda v: seen.append(v) or True), 'watch')
                kv.apply({'primary': 'memberlist'})
                await kv.cas('k', lambda v: {'x': 1})
                kv.apply({'primary': 'consul'})
                out.append(await kv.get('k'))
                await a.sleep(0.2)
                done.append(True)
            cluster.spawn(a, run(), 'run')
            cluster.run(30.0, until=lambda: done)
            cluster.close()
            self.assertEqual(cluster.errors, [])
            self.assertEqual(out, [{'x': 1}])
            self.assertEqual(seen[-1], {'x': 1})


if __name__ == '__main__':
    unittest.main()
