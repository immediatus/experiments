"""The runtime overrides: one file every process rereads, and the path a change takes to each of them.

- The kubelet projects a ConfigMap into each pod at that pod's own sync, 60 to 90 s apart (kubelet v1.34:
  syncFrequency 1m, jittered by up to half; changes are watched, so nothing else is waited for).
- Each process rereads the file on its own 10 s ticker and applies it only if its SHA-256 changed
  (dskit's runtimeconfig manager at Mimir 3.2.7's pin).
- A file that does not load leaves a running process on its last good configuration, and stops a starting one.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from cairn.media.overrides import ConfigMap, Overrides, RuntimeConfig, assign_class, tenant_classes
from cairn.rt.sim import World

PATH = '/etc/mimir/runtime.json'


class Pod:
    """One process that mounts the ConfigMap and logs every configuration it applies, with the time."""

    def __init__(self, world, cm, name, start=0.0):
        self.world, self.rt = world, world.node(name)
        cm.mount(name)
        self.applied, self.failed = [], None
        self.config = RuntimeConfig(self.rt)
        self.config.subscribe(lambda old, new: self.applied.append((world.now(), old, new)))

        async def main():
            await self.rt.sleep(start)
            try:
                await self.config.start()
            except ValueError as e:
                self.failed = str(e)
        self.rt.spawn(main(), 'main')

    def loaded(self):
        rows = [r for r in self.world.recorder.metrics if r[1] == self.rt.name
                and r[2] == 'cortex_runtime_config_last_reload_successful']
        return rows[-1][4] if rows else None


def world(seed=1, content=None):
    w = World(seed=seed)
    return w, ConfigMap(w, 'overrides', content or {'overrides': {}})


class Projection(unittest.TestCase):
    def test_a_mounted_pod_has_the_file_at_once(self):
        w, cm = world(content={'overrides': {'t1': {'x': 1}}})
        p = Pod(w, cm, 'a')
        w.run(until=1)
        self.assertEqual(p.config.current(), {'overrides': {'t1': {'x': 1}}})

    def test_a_change_lands_at_each_pods_own_sync_within_ninety_seconds(self):
        landed = []
        for seed in range(40):
            w, cm = world(seed)
            w.node('a')
            cm.mount('a')
            w.run(until=200)
            before = w.disks['a'].read(PATH)
            cm.publish({'overrides': {'t1': {'x': 2}}})
            self.assertEqual(w.disks['a'].read(PATH), before)  # nothing lands at the moment of the change
            t = 200
            while w.disks['a'].read(PATH) == before:
                t += 1
                w.run(until=t)
            landed.append(t - 200)
        self.assertLessEqual(max(landed), 91)
        self.assertGreater(max(landed), 45)
        self.assertLess(min(landed), 20)

    def test_publish_numbers_versions_and_the_last_one_wins(self):
        w, cm = world()
        p = Pod(w, cm, 'a')
        self.assertEqual([cm.publish({'overrides': {'t1': {'x': i}}}) for i in (1, 2)], [2, 3])
        w.run(until=120)
        self.assertEqual(p.config.current(), {'overrides': {'t1': {'x': 2}}})


    def test_a_deleted_pods_volume_is_no_longer_synced(self):
        w, cm = world()
        w.node('a')
        cm.mount('a')
        w.run(until=1)
        w.delete('a')
        cm.unmount('a')
        w.disks['a'].delete(PATH)
        cm.publish({'overrides': {'t1': {'x': 2}}})
        w.run(until=200)
        self.assertFalse(w.disks['a'].exists(PATH))

    def test_a_pod_mounted_again_before_its_next_sync_keeps_one_sync_loop(self):
        w, cm = world()
        w.node('a')
        synced = []
        project = cm._project
        cm._project = lambda node: (synced.append(w.now()), project(node))
        cm.mount('a')
        w.run(until=10)
        cm.unmount('a')
        cm.mount('a')  # the first loop's next sync is still pending
        w.run(until=610)
        syncs = [t for t in synced if t > 10]
        self.assertTrue(all(b - a >= 60.0 for a, b in zip(syncs, syncs[1:])), syncs)
        self.assertLessEqual(len(syncs), 10, syncs)


class Reload(unittest.TestCase):
    def test_each_process_applies_a_change_at_its_own_ticker_phase(self):
        w, cm = world()
        a, b = Pod(w, cm, 'a'), Pod(w, cm, 'b', start=3.0)
        w.run(until=100)
        cm.publish({'overrides': {'t1': {'x': 1}}})
        w.run(until=300)
        (ta, _, _), (tb, _, _) = a.applied[-1], b.applied[-1]
        self.assertNotAlmostEqual(ta, tb, places=1)
        for t in (ta, tb):
            self.assertGreater(t, 100)
            self.assertLessEqual(t, 100 + 90 + 10 + 0.1)
        self.assertAlmostEqual(ta % 10, 0.0, places=1)  # a started at 0, b at 3: each keeps its phase
        self.assertAlmostEqual(tb % 10, 3.0, places=1)

    def test_an_unchanged_file_is_not_reapplied(self):
        w, cm = world()
        p = Pod(w, cm, 'a')
        w.run(until=50)
        n = len(p.applied)
        cm.publish({'overrides': {}})
        w.run(until=300)
        self.assertEqual((n, len(p.applied)), (1, 1))

    def test_a_file_that_does_not_parse_keeps_the_last_good_config(self):
        w, cm = world(content={'overrides': {'t1': {'x': 1}}})
        p = Pod(w, cm, 'a')
        w.run(until=50)
        self.assertEqual(p.loaded(), 1)
        cm.publish_raw(b'{"overrides": ')
        w.run(until=200)
        self.assertEqual(p.config.current(), {'overrides': {'t1': {'x': 1}}})
        self.assertEqual((p.loaded(), len(p.applied)), (0, 1))
        cm.publish({'overrides': {'t1': {'x': 1}}})  # reverted: the hash is the last good one, so it only reports
        w.run(until=400)
        self.assertEqual((p.loaded(), len(p.applied)), (1, 1))

    def test_a_process_that_starts_on_a_broken_file_does_not_start(self):
        w, cm = world()
        a = Pod(w, cm, 'a')
        w.run(until=10)
        cm.publish_raw(b'{"overrides": ')
        b = Pod(w, cm, 'b')
        w.run(until=200)
        self.assertIsNone(a.failed)
        self.assertIn('failed to load runtime config', b.failed)

    def test_a_document_that_is_not_a_mapping_does_not_load(self):
        w, cm = world()
        p = Pod(w, cm, 'a')
        w.run(until=10)
        cm.publish_raw(b'[1]')
        w.run(until=200)
        self.assertEqual((p.loaded(), p.config.current()), (0, {'overrides': {}}))


class Limits(unittest.TestCase):
    def test_a_tenants_override_wins_over_the_default_and_moves_with_the_file(self):
        w, cm = world(content={'overrides': {'t1': {'rate': 5}}})
        p = Pod(w, cm, 'a')
        limits = Overrides(p.config, {'rate': 1, 'burst': 2})
        w.run(until=10)
        self.assertEqual([limits.get('t1', 'rate'), limits.get('t1', 'burst'), limits.get('t2', 'rate')], [5, 2, 1])
        cm.publish({'overrides': {'t2': {'rate': 7}}})
        w.run(until=200)
        self.assertEqual([limits.get('t1', 'rate'), limits.get('t2', 'rate')], [1, 7])

    def test_an_unknown_limit_is_an_error(self):
        w, cm = world()
        p = Pod(w, cm, 'a')
        w.run(until=10)
        with self.assertRaises(KeyError):
            Overrides(p.config, {'rate': 1}).get('t1', 'raet')

    def test_the_multi_kv_section_is_empty_until_set(self):
        w, cm = world()
        p = Pod(w, cm, 'a')
        limits = Overrides(p.config, {})
        w.run(until=10)
        self.assertEqual(limits.multi_kv(), {})
        cm.publish({'overrides': {}, 'multi_kv_config': {'primary': 'memberlist', 'mirror_enabled': True}})
        w.run(until=200)
        self.assertEqual(limits.multi_kv(), {'primary': 'memberlist', 'mirror_enabled': True})


class Classes(unittest.TestCase):
    def test_classes_scale_counts_and_keep_the_jsonnet_shard_sizes(self):
        c = tenant_classes()
        self.assertEqual(list(c), ['extra_small', 'medium_small', 'small', 'medium', 'big', 'super'])
        self.assertEqual([c['extra_small'][k] for k in ('series', 'rate', 'burst', 'ingester_shard')], [150, 10, 200, 3])
        self.assertEqual([c['medium_small'][k] for k in ('series', 'ingester_shard')], [300, 6])
        # max(3, series x 3 x 0.5 / 100,000 rounded up to a multiple of 3)
        self.assertEqual([v['ingester_shard'] for v in c.values()], [3, 6, 15, 45, 90, 180])
        self.assertEqual([v['store_gateway_shard'] for v in c.values()], [3, 3, 6, 9, 12, 18])
        self.assertEqual([v['ruler_shard'] for v in c.values()], [2, 2, 2, 2, 3, 6])

    def test_the_scale_changes_counts_and_no_shard(self):
        a, b = tenant_classes(1e-3), tenant_classes(1e-2)
        for k in a:
            self.assertAlmostEqual(b[k]['series'], 10 * a[k]['series'])
            self.assertEqual(b[k]['ingester_shard'], a[k]['ingester_shard'])

    def test_a_tenant_gets_the_smallest_class_with_twice_its_series(self):
        c = tenant_classes()
        self.assertEqual([assign_class(n, c) for n in (1, 75, 76, 150, 151, 6000)],
                         ['extra_small', 'extra_small', 'medium_small', 'medium_small', 'small', 'super'])
        with self.assertRaises(ValueError):
            assign_class(6001, c)


class FlagsOnly(unittest.TestCase):
    def test_a_process_without_the_file_gives_every_tenant_the_flags_value(self):
        o = Overrides(None, {'max_queriers_per_tenant': 10})
        self.assertEqual([o.get(t, 'max_queriers_per_tenant') for t in ('t1', 't2')], [10, 10])
        with self.assertRaises(KeyError):
            o.get('t1', 'typo')


if __name__ == '__main__':
    unittest.main()
