"""The bounded count of v6-SA (the M10 design note): bounded below by a fraction of the configured replicas, a drop
applied only after it has held, a rise at once, and the configured replicas while the view has stopped updating;
and a distributor refuses a membership it does not know. Fast: on a hand-driven clock and view.

Run: python3 -m unittest discover -s tests -p test_divided.py
"""
import unittest

import model_path  # noqa: F401
from cairn.media.ring import BoundedCount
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


if __name__ == '__main__':
    unittest.main()
