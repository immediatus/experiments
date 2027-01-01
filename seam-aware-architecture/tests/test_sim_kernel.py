"""The simulation kernel: virtual time, tasks in a deterministic order, cancellation and errors.

Run: python3 -m unittest discover -s tests
"""
import gc
import unittest
import warnings

import model_path  # noqa: F401
from cairn.rt.api import Cancelled
from cairn.rt.sim import World


class KernelTest(unittest.TestCase):
    def setUp(self):
        self.world = World(seed=1)
        self.rt = self.world.node('a')
        self.log = []

    def test_sleep_advances_virtual_time(self):
        async def task():
            await self.rt.sleep(5)
            self.log.append(self.rt.monotonic())
        self.rt.spawn(task(), 't')
        self.world.run()
        self.assertEqual(self.world.now(), 5.0)
        self.assertEqual(self.log, [5.0])

    def ties(self, seed):
        world = World(seed=seed)
        rt = world.node('a')
        log = []

        def make(label):
            async def task():
                await rt.sleep(1)
                log.append(label)
            return task()
        for label in ('A', 'B', 'C'):
            rt.spawn(make(label), label)
        world.run()
        return ''.join(log)

    def test_ties_replay_exactly_per_seed(self):
        self.assertEqual([self.ties(s) for s in range(20)], [self.ties(s) for s in range(20)])

    def test_ties_explore_every_interleaving(self):
        # audit F1: a fixed tie order explores one interleaving forever; a seeded shuffle explores all
        counts = {}
        for seed in range(300):
            order = self.ties(seed)
            counts[order] = counts.get(order, 0) + 1
        self.assertEqual(sorted(counts), ['ABC', 'ACB', 'BAC', 'BCA', 'CAB', 'CBA'])
        for order, n in sorted(counts.items()):
            self.assertTrue(0.10 <= n / 300 <= 0.24, (order, n))

    def test_run_until_stops_at_bound(self):
        async def task():
            await self.rt.sleep(10)
            self.log.append('done')
        handle = self.rt.spawn(task(), 't')
        self.world.run(until=3)
        self.assertEqual(self.world.now(), 3.0)
        self.assertFalse(handle.done())
        self.world.run()
        self.assertEqual(self.world.now(), 10.0)
        self.assertTrue(handle.done())
        self.assertEqual(self.log, ['done'])

    def test_cancel_blocked_task_never_resumes(self):
        async def sleeper():
            await self.rt.sleep(5)
            self.log.append('resumed')
        handle = self.rt.spawn(sleeper(), 'sleeper')

        async def canceller():
            await self.rt.sleep(1)
            handle.cancel()
        self.rt.spawn(canceller(), 'canceller')
        self.world.run()
        self.assertEqual(self.log, [])
        self.assertTrue(handle.done())
        with self.assertRaises(Cancelled):
            handle.result()
        self.assertEqual(self.world.errors, [])

    def test_exception_in_task_is_recorded(self):
        async def bad():
            await self.rt.sleep(1)
            raise ValueError('boom')
        self.rt.spawn(bad(), 't')
        self.world.run()
        self.assertEqual(len(self.world.errors), 1)
        name, exc = self.world.errors[0]
        self.assertEqual(name, 'a/t')
        self.assertIsInstance(exc, ValueError)

    def test_spawn_from_task_and_await_handle(self):
        async def child():
            await self.rt.sleep(2)
            return 7

        async def parent():
            handle = self.rt.spawn(child(), 'child')
            self.log.append(await handle)
            self.log.append(self.rt.monotonic())
        self.rt.spawn(parent(), 'parent')
        self.world.run()
        self.assertEqual(self.log, [7, 2.0])

    def test_awaited_exception_propagates_to_awaiter_not_errors(self):
        async def child():
            raise KeyError('k')

        async def parent():
            try:
                await self.rt.spawn(child(), 'child')
            except KeyError:
                self.log.append('caught')
        self.rt.spawn(parent(), 'parent')
        self.world.run()
        self.assertEqual(self.log, ['caught'])
        self.assertEqual(self.world.errors, [])

    def test_negative_sleep_rejected(self):
        async def task():
            await self.rt.sleep(-1)
        self.rt.spawn(task(), 't')
        self.world.run()
        self.assertIsInstance(self.world.errors[0][1], ValueError)

    def test_cancel_twice_delivers_one_cancellation(self):
        async def stubborn():
            try:
                await self.rt.sleep(5)
            except Cancelled:
                self.log.append('cancelled once')
                await self.rt.sleep(1)
                self.log.append('cleaned up')
        handle = self.rt.spawn(stubborn(), 's')

        async def canceller():
            await self.rt.sleep(1)
            handle.cancel()
            handle.cancel()
        self.rt.spawn(canceller(), 'c')
        self.world.run()
        self.assertEqual(self.log, ['cancelled once', 'cleaned up'])
        self.assertEqual(self.world.now(), 2.0)

    def test_failure_retrieved_later_by_parent_is_not_an_error(self):
        async def child():
            raise KeyError('k')

        async def parent():
            handle = self.rt.spawn(child(), 'child')
            await self.rt.sleep(3)
            try:
                await handle
            except KeyError:
                self.log.append('caught late')
        self.rt.spawn(parent(), 'parent')
        self.world.run()
        self.assertEqual(self.log, ['caught late'])
        self.assertEqual(self.world.errors, [])




class EventTest(unittest.TestCase):
    def test_a_process_cannot_wait_on_another_process_event(self):
        world = World(seed=1)
        a, b = world.node('a'), world.node('b')
        ev = a.event()
        log = []

        async def intruder():
            try:
                await ev.wait()
            except RuntimeError as e:
                log.append(str(e))
        b.spawn(intruder(), 'intruder')
        world.run()
        self.assertEqual(len(log), 1)
        self.assertIn('cannot share events', log[0])

    def test_a_killed_waiter_leaves_the_event(self):
        world = World(seed=1)
        a = world.node('a')
        ev = a.event()

        async def waiter():
            await ev.wait()
        a.spawn(waiter(), 'w')
        world.run()
        self.assertEqual(len(ev._waiters), 1)
        world.crash('a')
        self.assertEqual(len(ev._waiters), 0)


class CallerGoneTest(unittest.TestCase):
    """The server side of a held call, when its caller dies (rt.caller_gone)."""

    def held(self, host):
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.01)
        a, b = w.node('a'), w.node('b')
        seen = []

        async def hold(caller, payload):
            await b.caller_gone().wait()
            seen.append(w.now())
            return {}
        b.serve('hold', hold)

        async def call():
            await a.rpc('b', 'hold', {}, 100.0)
        a.spawn(call(), 'call')
        w.run(until=1.0)
        w.crash('a', host=host)
        w.run(until=50.0)
        return seen

    def test_a_process_crash_reaches_the_handler_one_latency_later(self):
        seen = self.held(host=False)
        self.assertEqual(len(seen), 1)
        self.assertAlmostEqual(seen[0], 1.01, places=6)

    def test_a_lost_host_never_tells_the_handler(self):
        # nothing is sent: only a keepalive the component runs itself can find out
        self.assertEqual(self.held(host=True), [])


class KillTest(unittest.TestCase):
    def test_killing_a_task_that_never_started_leaves_no_unawaited_coroutine(self):
        def run():
            world = World(seed=1)
            a = world.node('a')

            async def never():
                pass
            a.spawn(never(), 'never')
            world.crash('a')  # before the task's first step
            world.run()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            run()
            gc.collect()
        self.assertEqual([str(w.message) for w in caught if issubclass(w.category, RuntimeWarning)], [])


if __name__ == '__main__':
    unittest.main()
