"""The simulator's public scheduling API: an action after a delay or at an absolute moment, each optionally
cancelled by a liveness check, so model code outside the simulator never reaches its private members."""
import unittest

import model_path  # noqa: F401
from tally.rt.sim import World


class Schedule(unittest.TestCase):

    def test_after_runs_the_action_a_delay_from_now(self):
        w = World(seed=1)
        seen = []
        w.run(until=5.0)
        w.after(2.5, lambda: seen.append(w.now()))
        w.run(until=10.0)
        self.assertEqual(seen, [7.5])

    def test_at_runs_the_action_at_an_absolute_moment_even_when_the_clock_has_moved(self):
        w = World(seed=1)
        seen = []
        w.run(until=4.0)
        w.at(9.0, lambda: seen.append(w.now()))
        w.run(until=10.0)
        self.assertEqual(seen, [9.0])

    def test_at_refuses_a_moment_already_past(self):
        w = World(seed=1)
        w.run(until=4.0)
        with self.assertRaises(ValueError):
            w.at(3.0, lambda: None)

    def test_a_cancelled_action_does_not_run_and_does_not_move_the_clock(self):
        w = World(seed=1)
        seen = []
        w.after(3.0, lambda: seen.append('ran'), live=lambda: False)
        w.at(2.0, lambda: seen.append(w.now()))
        w.run(until=10.0)
        self.assertEqual(seen, [2.0])

    def test_public_and_private_scheduling_draw_the_same_tie_order(self):
        def order(schedule):
            w = World(seed=7)
            seen = []
            for i in range(20):
                schedule(w, 1.0, lambda i=i: seen.append(i))
            w.run(until=2.0)
            return seen
        self.assertEqual(order(lambda w, d, a: w.after(d, a)), order(lambda w, d, a: w._schedule(d, a)))



class WrapHandler(unittest.TestCase):
    """A scenario observes a node's calls by wrapping the handler it serves, through public calls only."""

    def test_the_served_handler_can_be_read_and_wrapped(self):
        w = World(seed=1)
        seen, replies = [], []
        s, c = w.node('s'), w.node('c')

        async def echo(caller, payload):
            return payload
        s.serve('echo', echo)
        inner = s.handler('echo')

        async def watched(caller, payload):
            seen.append((caller, payload))
            return await inner(caller, payload)
        s.serve('echo', watched)

        async def client():
            replies.append(await c.rpc('s', 'echo', 7, timeout=5.0))
        c.spawn(client(), 'client')
        w.run(until=5.0)
        self.assertIs(inner, echo)
        self.assertEqual(seen, [('c', 7)])
        self.assertEqual(replies, [7])

if __name__ == '__main__':
    unittest.main()
