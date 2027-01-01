"""The adaptive concurrency limit (Envoy's gradient controller) in front of the query-frontend's downstream
requests, per copy or pooled, and the scheduler's cap set from capacity, the owner's face (the M10 design note).

Run: python3 -m unittest discover -s tests -p test_adaptive.py
"""
import unittest

import model_path  # noqa: F401
from cairn.media.adaptive import Gradient
from cairn.rt.sim import World
from test_frontend import DAY, HOUR, Env, midnight


class Clock:
    """The two things the controller reads from its runtime: the time and a named random stream."""
    def __init__(self):
        self.t = 0.0
        self.w = World(seed=1)
        self.node = self.w.node('x')

    def monotonic(self):
        return self.t

    def rng(self, name):
        return self.node.rng(name)


def settle(g, c, rtts, at):
    """Complete, at time `at`, one request per RTT, each sent that long before."""
    c.t = at
    for rtt in rtts:
        assert g.try_acquire()
        g.release(at - rtt)


def warm(share=1):
    """A controller past its first minRTT window: minRTT 0.1 s, limit at the floor (3)."""
    c = Clock()
    g = Gradient(c, window=1.0, min_rtt_interval=1000.0, min_rtt_requests=4, share=share)
    settle(g, c, [0.1] * 4, 0.1)
    return g, c


class GradientTest(unittest.TestCase):
    def test_the_first_window_pins_the_limit_to_the_floor(self):
        c = Clock()
        g = Gradient(c, window=1.0, min_rtt_interval=1000.0, min_rtt_requests=4)
        self.assertEqual(g.limit(), 3)
        for _ in range(3):
            self.assertTrue(g.try_acquire())
        self.assertFalse(g.try_acquire())

    def test_the_limit_follows_envoys_update(self):
        g, c = warm()
        settle(g, c, [0.1] * 3, 0.5)
        c.t = 1.2
        # raw gradient (0.1 * 1.25) / 0.1 = 1.25; 3 * 1.25 = 3.75; + sqrt(3.75) = 5.69, truncated
        self.assertEqual(g.limit(), 5)
        settle(g, c, [0.5] * 3, 1.5)
        c.t = 2.3
        # raw 0.25, clamped to 0.5; 5 * 0.5 = 2.5; + sqrt(2.5) = 4.08, truncated
        self.assertEqual(g.limit(), 4)

    def test_the_sample_rtt_is_the_windows_median(self):
        g, c = warm()
        settle(g, c, [0.1, 0.1, 0.1, 5.0, 5.0], 0.5)
        c.t = 1.2
        self.assertEqual(g.limit(), 5)  # the median is 0.1: two slow requests do not move it

    def test_an_empty_window_holds_the_limit(self):
        g, c = warm()
        settle(g, c, [0.1] * 3, 0.5)
        c.t = 1.2
        self.assertEqual(g.limit(), 5)
        c.t = 3.5
        self.assertEqual(g.limit(), 5)

    def test_the_limit_stays_between_floor_and_ceiling(self):
        c = Clock()
        g = Gradient(c, window=1.0, min_rtt_interval=1000.0, min_rtt_requests=4, ceiling=6)
        settle(g, c, [0.1] * 4, 0.1)
        for k in range(1, 6):
            settle(g, c, [0.01] * 3, k - 0.5)
            c.t = k + 0.01
            g.limit()
        self.assertEqual(g.limit(), 6)

    def test_the_next_minrtt_window_pins_the_floor_then_restores_the_limit(self):
        c = Clock()
        g = Gradient(c, window=1.0, min_rtt_interval=10.0, min_rtt_requests=4, jitter=0.0)
        settle(g, c, [0.1] * 4, 0.1)
        settle(g, c, [0.1] * 3, 0.5)
        c.t = 1.2
        self.assertEqual(g.limit(), 5)
        c.t = 10.5
        self.assertEqual(g.limit(), 3)
        settle(g, c, [0.2] * 4, 10.8)
        self.assertEqual(g.limit(), 5)
        self.assertAlmostEqual(g.min_rtt, 0.2)

    def test_a_cancelled_request_releases_without_a_sample(self):
        g, c = warm()
        c.t = 0.5
        self.assertTrue(g.try_acquire())
        g.release(None)  # cancelled
        c.t = 1.2
        self.assertEqual(g.limit(), 3)  # no sample in the window: held
        self.assertEqual(g.outstanding, 0)

    def test_a_request_sent_before_the_minrtt_window_is_not_a_sample(self):
        c = Clock()
        g = Gradient(c, window=1.0, min_rtt_interval=10.0, min_rtt_requests=4, jitter=0.0)
        settle(g, c, [0.1] * 4, 0.1)
        c.t = 9.0
        for _ in range(3):
            self.assertTrue(g.try_acquire())  # sent before the window opens at 10
        c.t = 10.5
        self.assertEqual(g.limit(), 3)
        for _ in range(3):
            g.release(9.0)  # 1.5 s each: these would inflate minRTT
        self.assertEqual(g.outstanding, 0)
        settle(g, c, [0.2] * 4, 10.8)
        self.assertAlmostEqual(g.min_rtt, 0.2)

    def test_a_pool_takes_its_share_of_the_probing(self):
        g, c = warm(share=4)
        self.assertEqual(g.limit(), 3)
        settle(g, c, [0.1] * 3, 0.5)
        c.t = 1.2
        # the pool's limit is 4 * 3 = 12; 12 * 1.25 = 15; + sqrt(15) = 18.87, truncated to 18; the copy holds the
        # whole part of 18 / 4, since it admits whole requests
        self.assertEqual(g.limit(), 4)

    def test_the_copies_of_a_pool_together_admit_no_more_than_its_limit(self):
        copies = []
        for _ in range(4):
            g, c = warm(share=4)
            settle(g, c, [0.1] * 3, 0.5)
            c.t = 1.2
            copies.append(g)
        admitted = 0
        for g in copies:
            while g.try_acquire():
                admitted += 1
        self.assertEqual(admitted, 16)  # four copies of 4 under the pool's 18

    def test_a_window_of_instant_round_trips_doubles_the_limit_as_envoy_clamps_it(self):
        g, c = warm()
        settle(g, c, [0.0] * 3, 0.5)
        c.t = 1.2
        # the gradient is infinite and clamped to 2; 3 * 2 = 6; + sqrt(6) = 8.45, truncated
        self.assertEqual(g.limit(), 8)

    def test_a_share_below_one_is_refused(self):
        with self.assertRaises(ValueError):
            Gradient(Clock(), share=0)


class FrontendTest(unittest.TestCase):
    def test_a_blocked_request_is_a_local_503_and_is_retried(self):
        e = Env(streams=8, adaptive='copy', adaptive_min_rtt_requests=1000)  # stays in the first window: limit 3
        e.hold = 1.0
        d = midnight(e.now_ms()) - 6 * DAY
        e.query('a', d, d + 5 * DAY - 1)  # five day splits at once
        e.run(30.0)
        self.assertEqual(e.peak, 3)
        self.assertGreater(e.f.stats['adaptive_blocked'], 0)
        self.assertGreater(e.f.stats['retries'], 0)

    def test_without_the_option_nothing_is_limited(self):
        e = Env(streams=8)
        e.hold = 1.0
        d = midnight(e.now_ms()) - 6 * DAY
        e.query('a', d, d + 5 * DAY - 1)
        e.run(30.0)
        self.assertEqual(e.peak, 5)
        self.assertNotIn('adaptive_blocked', e.f.stats)

    def test_an_unknown_scope_is_refused(self):
        with self.assertRaises(ValueError):
            Env(adaptive='zone')


class OwnerTest(unittest.TestCase):
    def test_the_owner_refuses_past_capacity_and_the_frontend_does_not_retry(self):
        e = Env(streams=2, sched_params={'owner_capacity': 2})
        e.hold = 5.0
        d = midnight(e.now_ms()) - 6 * DAY
        e.query('a', d, d + 2 * DAY - 1, at=1.0)  # two splits: both admitted
        e.query('b', d, d + HOUR, at=1.5)          # a third outstanding request: refused
        e.run(20.0)
        self.assertEqual(e.answers['b'], 429)
        self.assertIsInstance(e.answers['a'], dict)
        self.assertEqual(e.f.stats['retries'], 0)
        self.assertEqual(e.s['qs1'].stats['rejected'], 1)


if __name__ == '__main__':
    unittest.main()
