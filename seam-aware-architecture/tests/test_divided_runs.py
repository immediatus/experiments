"""A limit divided over a membership view, run in the simulation: distributors and partitions dividing a global limit
by what their view counts, with and without v6-SA's bounded count. Simulation tests (experiment.json).

Run: python3 -m unittest discover -s tests -p test_divided_runs.py
"""
import unittest

import model_path  # noqa: F401
from incidence.divided import divided_run
from test_distributor import Cluster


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
