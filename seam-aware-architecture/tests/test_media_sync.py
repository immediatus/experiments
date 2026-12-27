"""The waiting helpers the media share: a deadline on an event, a FIFO gate, Go's ticker, a broadcast.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from cairn.media.sync import Signal
from cairn.rt.sim import World


class SignalTest(unittest.TestCase):
    def test_a_waiter_that_times_out_does_not_wake_the_others(self):
        # a shared event set by one waiter's timer would wake every later waiter at once
        w = World(seed=1)
        rt = w.node('a')
        sig = Signal(rt)
        out = []

        async def waiter(name, timeout):
            out.append((name, await sig.wait(timeout), w.now()))

        async def notifier():
            await rt.sleep(3.0)
            sig.notify()
        rt.spawn(waiter('short', 1.0), 'short')
        rt.spawn(waiter('long', 5.0), 'long')
        rt.spawn(notifier(), 'notify')
        w.run()

        async def after():
            out.append(('later', await sig.wait(2.0), w.now()))
        rt.spawn(after(), 'later')
        w.run()
        self.assertEqual(out, [('short', False, 1.0), ('long', True, 3.0), ('later', False, 5.0)])
