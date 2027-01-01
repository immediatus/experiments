"""Real-mode failure semantics pinned after the Milestone 1 review: framing, crashed nodes, failures of
tasks components spawn, and identifiers that stay unique across processes.

Run: python3 -m unittest discover -s tests
"""
import asyncio
import struct
import tempfile
import time
import unittest

import model_path  # noqa: F401
from cairn.rt.api import RpcTimeout, RpcUnavailable
from cairn.rt.real import RealCluster


class RealFaults(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory(prefix='cairn-real-')
        self.cluster = RealCluster(self._dir.name, seed=1)
        self.a = self.cluster.node('a')

    def tearDown(self):
        self.cluster.close()
        self._dir.cleanup()

    def test_truncated_reply_is_a_reset_with_the_span_closed(self):
        # C2: a peer that dies mid-reply resets the connection
        async def half(reader, writer):
            await reader.read(4)
            writer.write(struct.pack('>I', 100) + b'{"ok"')
            await writer.drain()
            writer.close()
        server = self.cluster.loop.run_until_complete(asyncio.start_server(half, '127.0.0.1', 0))
        self.cluster.addresses['z'] = server.sockets[0].getsockname()[:2]
        log = []

        async def call():
            try:
                await self.a.rpc('z', 'm', {}, 1.0)
            except RpcUnavailable:
                log.append('reset')
        self.cluster.spawn(self.a, call(), 'c')
        self.cluster.run(0.2)
        server.close()
        self.assertEqual(log, ['reset'])
        client = [s for s in self.cluster.spans() if s['kind'] == 'client']
        self.assertEqual([s['attrs'].get('error') for s in client], ['RpcUnavailable'])

    def test_crashed_node_runs_nothing(self):
        # I6: cleanup code that spawns more work must not keep a dead node running
        ticks = []

        async def loop():
            while True:
                ticks.append(1)
                await self.a.sleep(0.01)

        async def main():
            try:
                await self.a.sleep(10)
            finally:
                self.a.spawn(loop(), 'zombie')
        self.cluster.spawn(self.a, main(), 'main')
        self.cluster.run(0.05)
        self.cluster.crash('a')
        seen = len(ticks)
        self.cluster.run(0.1)
        self.assertEqual(len(ticks), seen)

    def test_a_stopped_node_ends_a_task_that_swallows_a_cancel(self):
        # before Python 3.12, asyncio.wait_for drops a cancel that arrives as its call completes, so a node's task can
        # outlive one cancel; stopping the node must still end it, as a crash ends every task of the process
        swallowed = []

        async def stubborn():
            while True:
                try:
                    await self.a.sleep(10)
                except asyncio.CancelledError:
                    if swallowed:
                        raise
                    swallowed.append(True)
        self.cluster.spawn(self.a, stubborn(), 'stubborn')
        self.cluster.run(0.05)
        start = time.monotonic()
        self.cluster.loop.run_until_complete(asyncio.wait_for(self.a.stop(), 5.0))
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(swallowed, [True])

    def test_rpc_from_a_crashed_node_is_refused(self):
        self.cluster.node('b')
        self.cluster.crash('a')
        with self.assertRaises(RpcTimeout):
            self.cluster.loop.run_until_complete(self.a.rpc('b', 'm', {}, 1.0))

    def test_span_ids_unique_across_processes_and_incarnations(self):
        # I8: a second cluster on the same base stands for a second process
        other = RealCluster(self._dir.name, seed=1)
        try:
            b = other.node('b')

            async def work(rt):
                with rt.span('s'):
                    await rt.sleep(0)
            self.cluster.spawn(self.a, work(self.a), 'w')
            other.spawn(b, work(b), 'w')
            self.cluster.run(0.02)
            other.run(0.02)
            self.cluster.crash('a')
            self.cluster.restart('a', work)
            self.cluster.run(0.02)
        finally:
            other.close()
        spans = self.cluster.spans()
        self.assertEqual(len(spans), 3)
        self.assertEqual(len({s['span'] for s in spans}), 3)
        self.assertEqual(len({s['trace'] for s in spans}), 3)

    def test_now_is_wall_clock_comparable_across_processes(self):
        # I8: span times from different processes must share one clock
        self.assertLess(abs(self.a.wall() - time.time()), 5.0)



class Run(unittest.TestCase):
    """A real-mode run lasts until its condition holds, `seconds` at most: a test waits for its work, not a guess."""

    def test_a_run_ends_once_its_condition_holds(self):
        with tempfile.TemporaryDirectory(prefix='cairn-run-') as base:
            cluster = RealCluster(base, seed=1)
            a, done = cluster.node('a'), []

            async def work():
                await a.sleep(0.1)
                done.append(True)
            cluster.spawn(a, work(), 'work')
            start = time.monotonic()
            held = cluster.run(30.0, until=lambda: done)
            cluster.close()
            self.assertTrue(held and done)
            self.assertLess(time.monotonic() - start, 5.0)

    def test_a_run_whose_condition_never_holds_lasts_its_seconds(self):
        with tempfile.TemporaryDirectory(prefix='cairn-run-') as base:
            cluster = RealCluster(base, seed=1)
            cluster.node('a')
            start = time.monotonic()
            held = cluster.run(0.3, until=lambda: False)
            cluster.close()
            self.assertFalse(held)
            self.assertGreaterEqual(time.monotonic() - start, 0.3)


if __name__ == '__main__':
    unittest.main()
