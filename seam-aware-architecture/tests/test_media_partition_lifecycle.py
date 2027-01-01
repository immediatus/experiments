"""The partition lifecycler and the partition ring watcher.

Read from dskit's `ring/partition_instance_lifecycler.go`, `partition_ring_watcher.go`, `partition_ring_editor.go`
and Mimir's `pkg/ingester/ingester_partition_ring.go`, `ingester_http.go` (prepare shutdown, prepare partition
downscale) and `pkg/storage/ingest/config.go` (the partition is the ordinal of the instance name):
- on start the lifecycler creates its partition PENDING if it is missing and registers itself as an owner;
- it reconciles at start and every 5 s: its own PENDING partition goes ACTIVE once the minimum number of
  owners (1) were each last updated more than the minimum duration (10 s) ago; any other partition INACTIVE
  for longer than the delete delay (13 h) with no owners is removed;
- a stop keeps the owner unless the prepare-shutdown path asked for its removal;
- a watcher keeps the latest snapshot of the key and counts partitions by state.

Run: python3 -m unittest discover -s tests -p test_media_partition_lifecycle.py
"""
import inspect
import tempfile
import unittest

import model_path  # noqa: F401
from cairn.media.gossip import GossipNode
from cairn.media.partition_ring import (
    ACTIVE,
    INACTIVE,
    PENDING,
    PartitionCodec,
    PartitionLifecycler,
    PartitionRingWatcher,
    partition_of,
)
from cairn.rt.real import RealCluster
from cairn.rt.sim import World

KEY = 'collectors/ingester-partitions'
START = 2.0


class Env:
    """Ingesters on one gossip cluster, each with a partition lifecycler and a watcher."""

    def __init__(self, names=('ingester-zone-a-0',), seed=1, **lc):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        self.names, self.lc_args = list(names), lc
        self.rt, self.kv, self.lc, self.watch = {}, {}, {}, {}
        # dskit's owner merge reads a missing owner as stamped at second 0 and takes only a strictly newer
        # stamp, so an owner stamped in Unix second 0 never spreads. Real clocks are never there; the
        # simulated wall clock starts there, so processes start after its first seconds.
        self.w.run(until=START)
        for name in self.names:
            rt = self.w.node(name)
            rt.spawn(self.main(rt), 'main')

    async def main(self, rt):
        """As a Mimir process starts: memberlist's fast join first, then the services that read the store."""
        name = rt.name
        self.rt[name] = rt
        self.kv[name] = GossipNode(rt, [n for n in self.names if n != name], {KEY: PartitionCodec(rt.wall)},
                                   defer_join=True)
        await self.kv[name].fast_join()
        self.lc[name] = PartitionLifecycler(rt, self.kv[name], partition_of(name), name, **self.lc_args)
        self.watch[name] = PartitionRingWatcher(rt, self.kv[name])

    def call(self, name, coro):
        self.rt[name].spawn(coro, 'call')

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def ring(self, viewer):
        return self.watch[viewer].ring()

    def metric(self, name, node, **labels):
        return [r[4] for r in self.w.recorder.metrics if r[1] == node and r[2] == name and labels.items() <= r[3].items()]


class Names(unittest.TestCase):
    def test_the_partition_is_the_ordinal_of_the_pod_name(self):
        self.assertEqual(partition_of('ingester-zone-b-3'), 3)
        self.assertEqual(partition_of('ingester-zone-a-12'), 12)
        for bad in ('ingester', 'ingester-zone-a', 'ingester-3x'):
            with self.assertRaises(ValueError):
                partition_of(bad)


class Lifecycle(unittest.TestCase):
    def test_the_defaults_are_mimirs(self):
        p = inspect.signature(PartitionLifecycler).parameters
        self.assertEqual(p['key'].default, KEY)
        self.assertEqual(p['min_owners'].default, 1)
        self.assertEqual(p['min_owners_duration'].default, 10.0)
        self.assertEqual(p['delete_inactive_after'].default, 13 * 3600)
        self.assertEqual(p['poll'].default, 5.0)
        self.assertTrue(p['create_on_startup'].default)
        self.assertFalse(p['remove_owner_on_shutdown'].default)

    def test_a_new_partition_is_pending_until_an_owner_has_held_it_ten_seconds(self):
        env = Env()
        name = env.names[0]
        env.run(START + 1.0)
        ring = env.ring(name)
        self.assertEqual(ring.state(0), PENDING)
        self.assertEqual(ring.owners(0), [name])
        registered = env.kv[name]._view(KEY)['owners'][name]['updated_timestamp']
        t, active_at = START + 1.0, None
        while active_at is None and t < 40:
            t += 0.25
            env.run(t)
            if env.ring(name).state(0) == ACTIVE:
                active_at = env.rt[name].wall()
        self.assertIsNotNone(active_at)
        # strictly more than 10 whole seconds after the owner's stamp, at the first poll after that
        self.assertGreater(active_at - registered, 10.0)
        self.assertLessEqual(active_at - registered, 10.0 + 5.0 + 1.0 + 0.25)
        self.assertGreater(sum(self.metric_rows(env, name, 'owned-partition')), 2)

    @staticmethod
    def metric_rows(env, name, kind):
        return env.metric('partition_ring_lifecycler_reconciles_total', name, type=kind)

    def test_a_partition_waits_for_the_minimum_number_of_owners(self):
        env = Env(names=('ingester-zone-a-0',), min_owners=2)
        env.run(40)
        self.assertEqual(env.ring('ingester-zone-a-0').state(0), PENDING)

    def test_a_restart_keeps_ownership_and_the_downscale_path_removes_it(self):
        names = ('ingester-zone-a-0', 'ingester-zone-b-0')
        env = Env(names=names)
        env.run(30)
        a, b = names
        stamp = env.ring(b).desc['owners'][a]['updated_timestamp']
        env.call(a, env.lc[a].stop())
        env.run(35)
        self.assertEqual(env.ring(b).owners(0), [a, b])
        env.w.crash(a)
        env.run(40)
        env.w.restart(a, env.main)
        env.run(60)
        self.assertEqual(env.ring(b).state(0), ACTIVE)
        self.assertEqual(env.ring(b).desc['owners'][a]['updated_timestamp'], stamp)
        # the prepare-shutdown path: no partition creation on start, the owner removed on stop
        env.lc[a].create_on_startup = False
        env.lc[a].remove_owner_on_shutdown = True
        env.call(a, env.lc[a].stop())
        env.run(65)
        self.assertEqual(env.ring(b).owners(0), [b])
        self.assertEqual(env.ring(b).state(0), ACTIVE)

    def test_without_creation_on_startup_it_waits_for_the_partition(self):
        # Mimir's shutdown marker found at startup: the ingester does not create its partition, it waits for
        # one to exist and only then registers as its owner
        names = ('ingester-zone-a-5', 'ingester-zone-b-5')
        env = Env(names=names[:1], create_on_startup=False)
        a, b = names
        env.run(30)
        self.assertEqual(env.ring(a).partition_ids(), [])
        self.assertFalse(env.lc[a].started.is_set())
        env.names.append(b)
        env.lc_args = {}
        env.w.node(b).spawn(env.main(env.w.nodes[b]), 'main')
        env.run(45)
        self.assertTrue(env.lc[a].started.is_set())
        self.assertEqual(env.ring(a).owners(5), [a, b])

    def test_state_changes_follow_dskits_allowed_transitions(self):
        env = Env()
        name = env.names[0]
        env.run(30)
        out = []

        async def go():
            out.append(await env.lc[name].set_state(INACTIVE))
            out.append(await env.lc[name].set_state(INACTIVE))
            out.append(await env.lc[name].set_state(ACTIVE))
            try:
                await env.lc[name].set_state(PENDING)
            except ValueError:
                out.append('refused')
        env.call(name, go())
        env.run(35)
        self.assertEqual(out, [True, False, True, 'refused'])

    def test_an_ownerless_inactive_partition_is_deleted_after_the_delay(self):
        names = ('ingester-zone-a-0', 'ingester-zone-a-1')
        env = Env(names=names, delete_inactive_after=600.0)
        a, b = names
        env.run(30)
        self.assertEqual(env.ring(a).partition_ids(), [0, 1])
        env.lc[b].remove_owner_on_shutdown = True

        async def downscale():
            await env.lc[b].set_state(INACTIVE)
            await env.lc[b].stop()
        env.call(b, downscale())
        env.run(31)
        inactive_at = env.ring(a).desc['partitions']['1']['state_timestamp']
        self.assertEqual(env.ring(a).state(1), INACTIVE)
        self.assertEqual(env.ring(a).owners(1), [])
        t, gone_at = 31.0, None
        while gone_at is None and t < 700:
            t += 1.0
            env.run(t)
            if 1 not in env.ring(a).partition_ids():
                gone_at = env.rt[a].wall()
        self.assertIsNotNone(gone_at)
        self.assertGreater(gone_at - inactive_at, 600.0)
        self.assertLessEqual(gone_at - inactive_at, 600.0 + 5.0 + 1.0 + 1.0)

    def test_an_inactive_partition_with_an_owner_is_kept(self):
        names = ('ingester-zone-a-0', 'ingester-zone-a-1')
        env = Env(names=names, delete_inactive_after=60.0)
        a, b = names
        env.run(30)
        env.call(b, env.lc[b].set_state(INACTIVE))
        env.run(200)
        self.assertEqual(env.ring(a).state(1), INACTIVE)


class Watcher(unittest.TestCase):
    def test_a_watcher_sees_a_state_change_within_one_gossip_round(self):
        names = ('ingester-zone-a-0', 'ingester-zone-b-0')
        env = Env(names=names)
        a, b = names
        env.run(30)
        seen = []
        env.watch[b].subscribe(lambda old, new: seen.append((env.rt[b].monotonic(), new.state(0))))
        env.call(a, env.lc[a].set_state(INACTIVE))
        t0 = env.rt[a].monotonic()
        env.run(31)
        changed = [t for t, s in seen if s == INACTIVE]
        self.assertTrue(changed)
        self.assertLess(changed[0] - t0, 0.2 + 0.01)
        # dskit's CleanName labels, every state but DELETED set, zeros included
        counts = {s: env.metric('partition_ring_partitions', b, state=s)[-1] for s in ('Pending', 'Active', 'Inactive')}
        self.assertEqual(counts, {'Pending': 0, 'Active': 0, 'Inactive': 1})

    def test_the_lifecycler_and_watcher_run_on_the_real_runtime(self):
        with tempfile.TemporaryDirectory() as base:
            cluster = RealCluster(base, seed=1)
            a, b = cluster.node('ingester-zone-a-0'), cluster.node('ingester-zone-b-0')
            box = {}

            async def run_a():
                kv = GossipNode(a, [], {KEY: PartitionCodec(a.wall)})
                PartitionLifecycler(a, kv, 0, 'ingester-zone-a-0', min_owners_duration=0.0, poll=0.1)

            async def run_b():
                await b.sleep(0.05)
                kv = GossipNode(b, ['ingester-zone-a-0'], {KEY: PartitionCodec(b.wall)})
                box['watch'] = PartitionRingWatcher(b, kv)
            cluster.spawn(a, run_a(), 'a')
            cluster.spawn(b, run_b(), 'b')

            def settled():  # partition 0 seen ACTIVE with its one owner, as the assertions below require
                ring = box['watch'].ring() if 'watch' in box else None
                return ring is not None and 0 in ring.partition_ids() and ring.state(0) == ACTIVE and ring.owners(0) == [
                    'ingester-zone-a-0']
            cluster.run(30.0, until=settled)
            cluster.close()
            self.assertEqual(cluster.errors, [])
            ring = box['watch'].ring()
            self.assertEqual(ring.state(0), ACTIVE)
            self.assertEqual(ring.owners(0), ['ingester-zone-a-0'])


if __name__ == '__main__':
    unittest.main()
