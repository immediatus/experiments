"""Failure semantics of the simulation kernel, pinned after the Milestone 1 review.

Each test names the review finding it reproduces. The common thread: the simulation must keep the
ambiguities a real deployment has (a timed-out call may still have been applied, a write survives the
writer giving up) and must never hide a component's failure.

Run: python3 -m unittest discover -s tests
"""
import random
import time
import unittest

import model_path  # noqa: F401
from tally.rt.api import Cancelled, RpcTimeout, RpcUnavailable
from tally.rt.sim import SimDisk, World


def fixed(seconds):
    return lambda rng, src, dst: seconds


class RequestOutlivesCaller(unittest.TestCase):
    """C1: a request in flight is applied whatever happens to the caller afterwards."""

    def setUp(self):
        self.setUp_seed(1)

    def runTest(self):
        pass

    def setUp_seed(self, seed):
        self.w = World(seed=seed)
        self.w.net.latency(fixed(0.010))
        self.a, self.b = self.w.node('a'), self.w.node('b')
        self.applied, self.log = [], []

        async def put(caller, payload):
            self.applied.append(payload['v'])
            return {}
        self.b.serve('put', put)

    def caller(self, timeout):
        async def run():
            try:
                await self.a.rpc('b', 'put', {'v': 1}, timeout)
                self.log.append('ok')
            except RpcTimeout:
                self.log.append('timeout')
            except RpcUnavailable:
                self.log.append('reset')
            except Cancelled:
                self.log.append('cancelled')
                raise
        return run()

    def test_applied_after_caller_timeout(self):
        self.a.spawn(self.caller(0.005), 'c')
        self.w.run()
        self.assertEqual((self.log, self.applied, self.w.errors), (['timeout'], [1], []))

    def test_applied_after_caller_cancelled(self):
        task = self.a.spawn(self.caller(1.0), 'c')
        self.w.run(until=0.004)
        task.cancel()
        self.w.run()
        self.assertEqual((self.log, self.applied, self.w.errors), (['cancelled'], [1], []))

    def test_applied_after_caller_node_crashed(self):
        self.a.spawn(self.caller(1.0), 'c')
        self.w.run(until=0.004)
        self.w.crash('a')
        self.w.run()
        self.assertEqual((self.log, self.applied), ([], [1]))

    def test_reply_at_the_deadline_races_the_timeout(self):
        # a reply and a timeout due at the same instant: either may win, exactly one does, and the
        # request is applied either way (audit F1)
        outcomes = set()
        for seed in range(60):
            t = RequestOutlivesCaller(methodName='runTest')
            t.setUp_seed(seed)
            t.w.net.bandwidth(None)  # the race needs the reply due at exactly the deadline
            t.w.net.latency(fixed(0.5))
            t.a.spawn(t.caller(1.0), 'c')
            t.w.run()
            self.assertEqual((len(t.log), t.applied, t.w.errors), (1, [1], []))
            outcomes.add(t.log[0])
        self.assertEqual(outcomes, {'ok', 'timeout'})

    def test_request_to_old_incarnation_is_reset(self):
        # I3: the request was addressed to b's first process; the restarted process must not see it.
        # The first process's crash closed the connection, so the caller learns of it as a reset.
        self.w.net.latency(fixed(0.5))
        self.a.spawn(self.caller(2.0), 'c')
        self.w.run(until=0.1)
        self.w.crash('b')

        async def main(rt):
            async def put(caller, payload):
                self.applied.append(('new', payload['v']))
                return {}
            rt.serve('put', put)
        self.w.restart('b', main)
        self.w.run()
        self.assertEqual((self.log, self.applied, self.w.errors), (['reset'], [], []))


class DiskOutlivesWriter(unittest.TestCase):
    """C1 for the disk: an operation the kernel accepted completes unless the node dies first. Writes
    land in the page cache at once, so the operation in flight is the fsync that makes them durable."""

    def setUp(self):
        self.setUp_seed(1)

    def runTest(self):
        pass

    def setUp_seed(self, seed):
        self.w = World(seed=seed)
        self.w.disk_profile({'latency': 0.010, 'iops': 1e6, 'bandwidth': 1e12})
        self.a = self.w.node('a')
        self.log = []

    def start_sync(self):
        async def sync():
            await self.a.disk.write('f', b'x' * 1000)
            await self.a.disk.fsync_dir()  # the name is durable at 0.010
            await self.a.disk.fsync('f')   # the contents would be at 0.020
        return self.a.spawn(sync(), 'sync')

    def test_fsync_applied_after_its_caller_cancelled(self):
        task = self.start_sync()
        self.w.run(until=0.015)
        task.cancel()
        self.w.run()
        self.w.crash('a', host=True)
        self.assertEqual((self.w.disks['a'].read('f'), self.w.errors), (b'x' * 1000, []))

    def test_fsync_lost_when_the_node_crashes_first(self):
        lengths = set()
        for seed in range(20):
            self.setUp_seed(seed)
            self.start_sync()
            self.w.run(until=0.015)
            self.w.crash('a', host=True)
            lengths.add(len(self.w.disks['a'].read('f')))
        self.assertTrue(lengths <= set(range(1001)))
        self.assertTrue(any(n < 1000 for n in lengths), lengths)

    def test_data_is_taken_when_the_call_is_made(self):
        # I4: a buffer changed after the call must not change what is written
        buf = bytearray(b'ab')

        async def write():
            await self.a.disk.write('f', buf)
            self.log.append(await self.a.disk.read('f'))
        self.a.spawn(write(), 'w')
        self.w.run(until=0.001)
        buf[0] = ord('z')
        self.w.run()
        self.assertEqual(self.log, [b'ab'])

    def test_non_bytes_fails_the_caller_not_the_world(self):
        # I4
        async def write():
            await self.a.disk.write('f', 'text')
        self.a.spawn(write(), 'w')
        self.w.run()
        self.assertEqual([type(e).__name__ for _, e in self.w.errors], ['TypeError'])

    def test_read_range(self):
        async def run():
            await self.a.disk.write('f', b'0123456789')
            self.log.append(await self.a.disk.read('f', 2, 3))
            self.log.append(await self.a.disk.read('f', 8))
        self.a.spawn(run(), 'r')
        self.w.run()
        self.assertEqual(self.log, [b'234', b'89'])


class FailuresAreNeverSwallowed(unittest.TestCase):
    def setUp(self):
        self.w = World(seed=1)
        self.a, self.b = self.w.node('a'), self.w.node('b')

    def test_failure_reported_when_its_awaiter_was_cancelled(self):
        # I1
        async def child():
            await self.a.sleep(1)
            raise ValueError('boom')

        async def parent():
            await self.a.spawn(child(), 'child')
        task = self.a.spawn(parent(), 'parent')
        self.w.run(until=0.5)
        task.cancel()
        self.w.run()
        self.w.end()
        self.assertEqual([(n, type(e).__name__) for n, e in self.w.errors], [('a/child', 'ValueError')])

    def test_failure_retrieved_after_a_stepped_run_is_not_an_error(self):
        # M2, re-graded: fault plans run the world in steps
        async def child():
            raise ValueError('later')

        async def parent():
            handle = self.a.spawn(child(), 'child')
            await self.a.sleep(5)
            try:
                handle.result()
            except ValueError:
                pass
        self.a.spawn(parent(), 'parent')
        self.w.run(until=1)
        self.w.run(until=10)
        self.w.end()
        self.assertEqual(self.w.errors, [])

    def test_spawn_onto_another_node_is_refused(self):
        # I2: a node's code runs only on that node
        async def work():
            return 1

        async def parent():
            self.b.spawn(work(), 'w')
        self.a.spawn(parent(), 'p')
        self.w.run()
        self.assertEqual([type(e).__name__ for _, e in self.w.errors], ['RuntimeError'])

    def test_await_across_nodes_is_refused(self):
        # I2: processes cannot share task handles
        async def work():
            await self.b.sleep(1)
            return 1
        handle = self.b.spawn(work(), 'w')

        async def parent():
            await handle
        self.a.spawn(parent(), 'p')
        self.w.run()
        self.assertEqual([(n, type(e).__name__) for n, e in self.w.errors], [('a/p', 'RuntimeError')])

    def test_failing_latency_function_fails_the_caller(self):
        # I4: a bad parameter is the caller's failure; the world keeps running
        self.w.net.latency(lambda rng, src, dst: 1 / 0)

        async def call():
            await self.a.rpc('b', 'x', {}, 1.0)
        self.a.spawn(call(), 'c')
        self.w.run()
        self.assertEqual([type(e).__name__ for _, e in self.w.errors], ['ZeroDivisionError'])


class HoldDown(unittest.TestCase):
    """A scenario keeps a process down past its backoff, as a lost machine does, and later brings it back under
    the same restart policy, through the world's public calls."""

    def world(self):
        w = World(seed=1)
        starts = []

        async def main(rt):
            starts.append(w.now())
            await rt.sleep(10 ** 9)
        w.restart_policy('p', main)
        w.node('p')
        return w, starts

    def test_a_held_process_stays_down_past_its_backoff(self):
        w, starts = self.world()
        w.run(until=5)
        policy = w.hold_down('p')
        w.run(until=100)
        self.assertEqual(starts, [])
        self.assertFalse(w.nodes['p'].alive)
        self.assertEqual(policy['backoff'], 10.0)

    def test_bring_back_restarts_it_now_and_its_policy_applies_again(self):
        w, starts = self.world()
        w.run(until=5)
        w.hold_down('p')
        w.run(until=50)
        w.bring_back('p')
        w.run(until=50.5)
        self.assertEqual(starts, [50.0])
        w.run(until=60)
        w.crash('p')
        w.run(until=71)
        self.assertEqual(starts, [50.0, 70.0])


class RestartPolicy(unittest.TestCase):
    """The kubelet's restartPolicy Always, as Kubernetes documents it: a container that exits is started
    again after a backoff of 10 s, doubling up to 5 minutes, reset once it has run 10 minutes; the pod's
    volume survives. A lost host takes its pods with it: they come back only when a scenario says so."""

    def world(self):
        w = World(seed=1)
        starts = []

        async def main(rt):
            starts.append(w.now())
            await rt.sleep(10 ** 9)
        w.restart_policy('p', main)
        w.node('p')
        return w, starts

    def test_a_killed_process_is_restarted_after_ten_seconds(self):
        w, starts = self.world()
        w.run(until=5)
        w.crash('p')
        w.run(until=14.9)
        self.assertEqual(starts, [])
        w.run(until=15.1)
        self.assertEqual(starts, [15.0])
        self.assertTrue(w.nodes['p'].alive)

    def test_repeated_crashes_double_the_backoff_to_five_minutes(self):
        w, starts = self.world()
        crashes = []
        t = 0.0
        for _ in range(7):
            w.run(until=t + 1)
            w.crash('p')
            crashes.append(w.now())
            n = len(starts)
            while len(starts) == n:
                w.run(until=w.now() + 1)
            t = starts[-1]
        gaps = [round(b - a, 6) for a, b in zip(crashes, starts)]
        self.assertEqual(gaps, [10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0])

    def test_ten_minutes_of_running_resets_the_backoff(self):
        w, starts = self.world()
        w.run(until=1)
        w.crash('p')
        w.run(until=12)
        w.crash('p')  # second crash: 20 s
        w.run(until=12 + 20 + 601)
        w.crash('p')  # ran 10 minutes: back to 10 s
        t = w.now()
        w.run(until=t + 11)
        self.assertEqual(round(starts[-1] - t, 6), 10.0)

    def test_a_lost_host_leaves_the_backoff_untouched(self):
        w, starts = self.world()
        w.run(until=1)
        w.crash('p', host=True)

        async def main(rt):
            starts.append(w.now())
            await rt.sleep(10 ** 9)
        w.restart('p', main)  # the scenario brings the host back
        w.run(until=6)
        w.crash('p')
        w.run(until=30)
        self.assertEqual([round(t, 6) for t in starts], [1.0, 16.0])

    def test_a_lost_host_is_not_restarted(self):
        w, starts = self.world()
        w.run(until=1)
        w.crash('p', host=True)
        w.run(until=1000)
        self.assertEqual(starts, [])
        self.assertFalse(w.nodes['p'].alive)

class TraceHash(unittest.TestCase):
    """I5: the digest is a function of the run only, and covers the clock and the events run."""

    keep: list = []

    def failing_run(self):
        w = World(seed=1)
        a = w.node('a')
        obj = object()
        self.keep.append(obj)  # alive, so the next run's object has a different address

        class Foreign:
            def __await__(self):
                yield self

        async def bad():
            raise ValueError(repr(obj))

        async def foreign():
            await Foreign()
        a.spawn(bad(), 'bad')
        a.spawn(foreign(), 'foreign')
        w.run()
        return w.trace_hash()

    def test_memory_addresses_do_not_enter_the_digest(self):
        self.assertEqual(self.failing_run(), self.failing_run())

    def test_digest_covers_clock_and_event_count(self):
        def run(sleep):
            w = World(seed=1)
            a = w.node('a')
            if sleep:
                async def nap():
                    await a.sleep(1)
                a.spawn(nap(), 'nap')
            w.run(until=2)
            return w.trace_hash()
        self.assertNotEqual(run(False), run(True))
        w1, w2 = World(seed=1), World(seed=1)
        w1.run(until=5)
        w2.run(until=6)
        self.assertNotEqual(w1.trace_hash(), w2.trace_hash())


class CrashIsPessimistic(unittest.TestCase):
    """I11: unsynced changes may survive whole, in part, or not at all; synced data always survives."""

    def outcomes(self, prepare):
        seen = set()
        for seed in range(300):
            d = SimDisk()
            prepare(d)
            d.crash(random.Random(seed))
            seen.add(d.read('f') if d.exists('f') else None)
        return seen

    def test_synced_data_always_survives(self):
        def prepare(d):
            d.write('f', b'abc')
            d.fsync('f')
            d.fsync_dir()
        self.assertEqual(self.outcomes(prepare), {b'abc'})

    def test_unsynced_overwrite_may_leave_old_empty_or_torn_new(self):
        def prepare(d):
            d.write('f', b'old')
            d.fsync('f')
            d.fsync_dir()
            d.write('f', b'newdata')
        seen = self.outcomes(prepare)
        self.assertIn(b'old', seen)
        self.assertIn(b'', seen)
        self.assertTrue(any(o not in (b'old', b'') for o in seen))
        self.assertTrue(all(o in (b'old', b'') or b'newdata'.startswith(o) for o in seen))

    def test_unsynced_append_may_leave_a_torn_tail_never_less_than_synced(self):
        def prepare(d):
            d.write('f', b'abc')
            d.fsync('f')
            d.fsync_dir()
            d.append('f', b'defg')
        seen = self.outcomes(prepare)
        self.assertTrue(all(b'abcdefg'.startswith(o) and len(o) >= 3 for o in seen))
        self.assertIn(b'abc', seen)
        self.assertTrue(any(3 < len(o) < 7 for o in seen))

    def test_world_crash_is_seeded(self):
        def run():
            w = World(seed=7)
            w.writeback(None)  # under POSIX a crash draws what survives; under ext4 nothing is drawn
            a = w.node('a')
            out = []

            async def write():
                for i in range(20):
                    await a.disk.write('f%d' % i, b'x' * 10)
                await a.disk.fsync_dir()
            a.spawn(write(), 'w')
            w.run()
            w.crash('a', host=True)

            async def main(rt):
                for i in range(20):
                    out.append(await rt.disk.read('f%d' % i))
            w.restart('a', main)
            w.run()
            return out
        first = run()
        self.assertEqual(first, run())
        self.assertGreater(len(set(first)), 1)


class Scale(unittest.TestCase):
    """I10: costs must stay linear for long runs with many nodes."""

    def test_appends_are_linear(self):
        d = SimDisk()
        d.write('log', b'')
        start = time.perf_counter()
        for _ in range(50_000):
            d.append('log', b'x' * 100)
            d.fsync('log')
        self.assertLess(time.perf_counter() - start, 1.5)
        self.assertEqual(len(d.read('log')), 5_000_000)

    def test_deleted_files_release_their_data(self):
        d = SimDisk()
        for i in range(100):
            d.write('s%d' % i, b'x' * 1000)
            d.fsync('s%d' % i)
            d.fsync_dir()
            d.delete('s%d' % i)
        d.fsync_dir()
        self.assertEqual(d.inode_count(), 0)

    def test_many_live_tasks_spawn_in_linear_time(self):
        w = World(seed=1)
        a = w.node('a')

        async def nap():
            await a.sleep(1)
        start = time.perf_counter()
        for i in range(20_000):
            a.spawn(nap(), 'n%d' % i)
        w.run()
        self.assertLess(time.perf_counter() - start, 2.0)

    def test_finished_calls_do_not_pile_up_in_the_heap(self):
        w = World(seed=1)
        a, b = w.node('a'), w.node('b')
        sizes = []

        async def h(caller, payload):
            return {}
        b.serve('h', h)

        async def client():
            for _ in range(20_000):
                await a.rpc('b', 'h', {}, 30.0)
            sizes.append(len(w._heap))
        a.spawn(client(), 'c')
        w.run()
        self.assertLess(sizes[0], 2_000)


class PodReplacement(unittest.TestCase):
    """A StatefulSet pod deleted for good (its workload scaled down or removed): no restart, its name free for a later
    pod, and its volume, retained, attachable to another pod (an operator rebinding the claim)."""

    def test_a_deleted_pod_is_not_restarted_and_its_name_can_be_used_again(self):
        w, starts = World(seed=1), []

        async def main(rt):
            starts.append((w.now(), rt.incarnation))
            await rt.sleep(10 ** 9)
        w.restart_policy('p', main)
        rt = w.node('p')
        rt.spawn(main(rt), 'main')
        w.run(until=5)
        w.delete('p')
        w.run(until=60)
        self.assertEqual(starts, [(0.0, 0)])
        self.assertFalse(w.nodes['p'].alive)
        again = w.node('p')
        again.spawn(main(again), 'main')
        w.run(until=61)
        self.assertEqual(starts, [(0.0, 0), (60.0, 1)])

    def test_a_new_pod_takes_a_deleted_pods_volume(self):
        w, got = World(seed=1), []

        async def write(rt):
            await rt.disk.write('tsdb/x', b'kept')
        a = w.node('a')
        a.spawn(write(a), 'write')
        w.run(until=1)
        w.delete('a')
        b = w.node('b', disk_of='a')

        async def read(rt):
            got.append(await rt.disk.read('tsdb/x'))
        b.spawn(read(b), 'read')
        w.run(until=2)
        self.assertEqual(got, [b'kept'])
        self.assertNotIn('a', w.disks)
        with self.assertRaises(ValueError):
            w.node('c', disk_of='b')   # a running pod keeps its volume


if __name__ == '__main__':
    unittest.main()
