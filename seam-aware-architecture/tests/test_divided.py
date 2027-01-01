"""A limit divided over a membership view, and the bounded count of v6-SA (the M10 design note): bounded below by a
fraction of the configured replicas, a drop applied only after it has held, a rise at once, and the configured
replicas while the view has stopped updating.

Run: python3 -m unittest discover -s tests -p test_divided.py
"""
import unittest

import model_path  # noqa: F401
from cairn.media.ring import BoundedCount
from incidence.divided import divided_run
from test_distributor import Cluster


class Clock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t


class View:
    """What the counter reads from a lifecycler: its last count and how many heartbeats have succeeded."""
    def __init__(self, seen):
        self.healthy_instances_count = seen
        self.stats = {'heartbeats': 1}


def counter(seen, replicas=6, hold=120.0, timeout=60.0):
    c, v = Clock(), View(seen)
    return c, v, BoundedCount(c, v, replicas=replicas, floor=0.5, hold=hold, timeout=timeout)


class BoundedCountTest(unittest.TestCase):
    def test_it_starts_at_the_configured_replicas(self):
        _, _, b = counter(0)
        self.assertEqual(b.count(), 6)

    def test_a_drop_waits_for_the_hold(self):
        c, v, b = counter(6)
        self.assertEqual(b.count(), 6)
        v.healthy_instances_count = 4
        for t in (10.0, 60.0, 129.0):
            c.t, v.stats['heartbeats'] = t, v.stats['heartbeats'] + 1
            self.assertEqual(b.count(), 6, t)
        c.t, v.stats['heartbeats'] = 131.0, v.stats['heartbeats'] + 1
        self.assertEqual(b.count(), 4)

    def test_a_rise_applies_at_once(self):
        c, v, b = counter(6)
        v.healthy_instances_count = 4
        c.t = 10.0
        b.count()
        c.t, v.stats['heartbeats'] = 140.0, 5
        self.assertEqual(b.count(), 4)
        v.healthy_instances_count, v.stats['heartbeats'] = 6, 6
        c.t = 141.0
        self.assertEqual(b.count(), 6)

    def test_a_drop_that_recovers_inside_the_hold_never_applies(self):
        c, v, b = counter(6)
        v.healthy_instances_count = 3
        c.t = 10.0
        b.count()
        v.healthy_instances_count, c.t, v.stats['heartbeats'] = 6, 50.0, 3
        b.count()
        v.healthy_instances_count, c.t, v.stats['heartbeats'] = 3, 100.0, 4
        b.count()
        c.t, v.stats['heartbeats'] = 200.0, 5
        self.assertEqual(b.count(), 6)  # the second drop started at 100
        c.t, v.stats['heartbeats'] = 221.0, 6
        self.assertEqual(b.count(), 3)

    def test_the_count_never_falls_below_the_floor(self):
        c, v, b = counter(6)
        v.healthy_instances_count = 1
        c.t = 1.0
        b.count()
        c.t, v.stats['heartbeats'] = 200.0, 9
        self.assertEqual(b.count(), 3)

    def test_a_view_that_stopped_updating_fails_closed(self):
        c, v, b = counter(6)
        v.healthy_instances_count = 2
        c.t = 1.0
        b.count()
        c.t = 130.0  # no heartbeat has succeeded since time 0
        self.assertEqual(b.count(), 6)

    def test_a_drop_armed_before_a_stall_holds_again_after_it(self):
        c, v, b = counter(6)
        v.healthy_instances_count = 4
        c.t, v.stats['heartbeats'] = 10.0, 2
        self.assertEqual(b.count(), 6)  # the drop is armed at 10
        c.t = 100.0  # no heartbeat since 10: failed closed
        self.assertEqual(b.count(), 6)
        c.t, v.stats['heartbeats'] = 200.0, 3  # heartbeats resume, still showing 4
        self.assertEqual(b.count(), 6)
        c.t, v.stats['heartbeats'] = 319.0, 4
        self.assertEqual(b.count(), 6)
        c.t, v.stats['heartbeats'] = 321.0, 5
        self.assertEqual(b.count(), 4)

    def test_a_count_lowered_before_a_stall_returns_to_the_replicas_after_it(self):
        c, v, b = counter(6)
        v.healthy_instances_count = 4
        c.t, v.stats['heartbeats'] = 10.0, 2
        b.count()
        c.t, v.stats['heartbeats'] = 140.0, 3
        self.assertEqual(b.count(), 4)  # the drop applied after its hold
        c.t = 250.0  # no heartbeat since 140: failed closed
        self.assertEqual(b.count(), 6)
        c.t, v.stats['heartbeats'] = 300.0, 4  # heartbeats resume, still showing 4
        self.assertEqual(b.count(), 6)
        c.t, v.stats['heartbeats'] = 421.0, 5
        self.assertEqual(b.count(), 4)


class DistributorTest(unittest.TestCase):
    def test_without_the_option_a_crashed_peer_stops_counting_after_its_timeout(self):
        c = Cluster([20.0, 21.0, 22.0])
        c.offer('d0', 60.0, 200.0)
        self._crash(c, 'd2', 100.0)
        c.run(200)
        self.assertAlmostEqual(c.rate('d0', 188, 200), 150, delta=6)

    def test_the_bounded_count_keeps_a_crashed_peer_for_the_hold(self):
        c = Cluster([20.0, 21.0, 22.0], membership='bounded', membership_replicas=3, membership_hold=120.0)
        c.offer('d0', 60.0, 360.0)
        self._crash(c, 'd2', 100.0)
        c.run(360)
        self.assertAlmostEqual(c.rate('d0', 188, 260), 100, delta=3)
        self.assertAlmostEqual(c.rate('d0', 330, 360), 150, delta=6)

    def test_the_bounded_count_starts_at_the_configured_replicas(self):
        c = Cluster([20.0, 21.0, 22.0], membership='bounded', membership_replicas=6, membership_hold=120.0)
        c.offer('d0', 70.0, 300.0)
        c.run(300)
        self.assertAlmostEqual(c.rate('d0', 75, 150), 50, delta=3)
        self.assertAlmostEqual(c.rate('d0', 250, 300), 100, delta=3)

    def test_an_unknown_membership_is_refused(self):
        c = Cluster([20.0], membership='quorum')
        c.w.run(until=40)
        c.w.end()
        [(task, error)] = c.w.errors  # the distributor refuses at start, and nothing else fails
        self.assertEqual(task, 'd0/main')
        self.assertIsInstance(error, ValueError)
        self.assertIn("'quorum'", str(error))

    @staticmethod
    def _crash(c, name, at):
        async def crash():
            await c.client.sleep(at - c.client.monotonic())
            c.w.crash(name)
        c.client.spawn(crash(), 'crash')




class PartitionTest(unittest.TestCase):
    """Proposition 8's scenario on v6 (ruling M10-f of the M10 design note): one distributor cut off from the gossip cluster
    for 20 minutes, a tenant offering about twice its rate, spread over the three distributors. A push carries up to
    350 samples, so a window admits whole pushes and the admitted rate sits below the nominal one; the assertions
    compare each window with the deployment's own level before the cut."""

    @classmethod
    def setUpClass(cls):
        cls.seen = divided_run('seen', 1, at=900.0, duration=1200.0)
        cls.bounded = divided_run('bounded', 1, at=900.0, duration=1200.0)
        cls.seen_rejoin = divided_run('seen', 1, at=900.0, duration=1200.0, rejoin=60.0)

    def test_a_split_view_admits_the_sum_of_each_sides_share(self):
        r = self.seen
        level = r['before_admitted'] / r['rate']
        self.assertGreater(r['cut_admitted'] / r['before_admitted'], 1.4)
        self.assertAlmostEqual(r['cut_admitted'], level * r['cut_predicted'], delta=0.15 * level * r['cut_predicted'])

    def test_the_bounded_count_caps_the_over_admission(self):
        r = self.bounded
        self.assertLessEqual(r['cut_admitted'] / r['before_admitted'], 1.5 * 1.1)
        self.assertLess(r['cut_admitted'], self.seen['cut_admitted'])

    def test_the_bounded_count_holds_the_rate_until_its_hold_expires(self):
        r = self.bounded
        self.assertAlmostEqual(r['held_admitted'] / r['before_admitted'], 1.0, delta=0.15)

    def test_without_a_rejoin_the_split_outlasts_the_heal(self):
        for r in (self.seen, self.bounded):
            self.assertEqual(r['counts']['dist3']['after_seen'], 1, r['membership'])
        self.assertGreater(self.seen['after_admitted'] / self.seen['before_admitted'], 1.4)

    def test_with_a_rejoin_the_view_heals_and_the_level_returns(self):
        r = self.seen_rejoin
        self.assertEqual({c['after_seen'] for c in r['counts'].values()}, {3})
        self.assertAlmostEqual(r['after_admitted'] / r['before_admitted'], 1.0, delta=0.15)


if __name__ == '__main__':
    unittest.main()
