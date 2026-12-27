"""The simulated network: RPC with latency, timeouts, remote errors, JSON payloads, drops and partitions.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from cairn.rt.api import RpcError, RpcTimeout
from cairn.rt.sim import World


class NetTest(unittest.TestCase):
    def setUp(self):
        self.world = World(seed=3)
        self.a = self.world.node('a')
        self.b = self.world.node('b')
        self.log = []

    def call(self, payload, timeout=10.0, method='double', target='b'):
        async def caller():
            try:
                self.log.append(('ok', await self.a.rpc(target, method, payload, timeout), self.a.monotonic()))
            except (RpcError, RpcTimeout, TypeError) as e:
                self.log.append((type(e).__name__, str(e), self.a.monotonic()))
        self.a.spawn(caller(), 'caller')

    def serve_double(self, delay=0.0):
        async def double(caller, payload):
            if delay:
                await self.b.sleep(delay)
            return {'x': payload['x'] * 2, 'from': caller}
        self.b.serve('double', double)

    def test_rpc_round_trip_takes_two_latencies(self):
        self.world.net.latency(lambda rng, src, dst: 0.01)
        self.serve_double()
        self.call({'x': 1})
        self.world.run()
        # two latencies, plus each message's serialization at the default 10 Gb/s interface
        wire = self.world.net.wire_size({'x': 1}) + self.world.net.wire_size({'x': 2, 'from': 'a'})
        self.assertEqual(self.log[0][:2], ('ok', {'x': 2, 'from': 'a'}))
        self.assertAlmostEqual(self.log[0][2], 0.02 + wire / 1.25e9, places=12)

    def test_payload_must_be_json(self):
        self.serve_double()
        self.call({'x': {1, 2}})
        self.world.run()
        self.assertEqual(self.log[0][0], 'TypeError')
        self.assertEqual(self.log[0][2], 0.0)

    def test_json_round_trip_applied(self):
        seen = []

        async def echo(caller, payload):
            seen.append(payload)
            return {'t': (1, 2)}
        self.b.serve('echo', echo)
        self.call({'t': (3, 4)}, method='echo')
        self.world.run()
        self.assertEqual(seen, [{'t': [3, 4]}])
        self.assertEqual(self.log[0][1], {'t': [1, 2]})

    def test_timeout_and_late_reply_discarded(self):
        self.serve_double(delay=5.0)
        self.call({'x': 1}, timeout=1.0)
        self.world.run()
        self.assertEqual(len(self.log), 1)
        self.assertEqual(self.log[0][0], 'RpcTimeout')
        self.assertEqual(self.log[0][2], 1.0)
        self.assertEqual(self.world.errors, [])

    def test_remote_exception_becomes_rpc_error(self):
        async def bad(caller, payload):
            raise KeyError('k')
        self.b.serve('bad', bad)
        self.call({}, method='bad')
        self.world.run()
        self.assertEqual(self.log[0][0], 'RpcError')
        self.assertIn('KeyError', self.log[0][1])
        self.assertEqual(self.world.errors, [])

    def test_unknown_method_is_rpc_error(self):
        self.call({}, method='nope')
        self.world.run()
        self.assertEqual(self.log[0][0], 'RpcError')
        self.assertIn('nope', self.log[0][1])

    def test_unknown_node_times_out(self):
        self.call({}, target='ghost', timeout=2.0)
        self.world.run()
        self.assertEqual(self.log[0][0], 'RpcTimeout')

    def test_partition_drops_both_directions_until_heal(self):
        self.serve_double()
        self.world.net.partition([{'a'}, {'b'}])
        self.call({'x': 1}, timeout=1.0)
        self.world.run()
        self.world.net.heal()
        self.call({'x': 2}, timeout=1.0)
        self.world.run()
        self.assertEqual([entry[0] for entry in self.log], ['RpcTimeout', 'ok'])

    def test_partition_after_request_loses_reply(self):
        self.world.net.latency(lambda rng, src, dst: 0.5)
        self.serve_double(delay=1.0)
        self.call({'x': 1}, timeout=5.0)

        async def cut():
            await self.a.sleep(1.0)
            self.world.net.partition([{'a'}, {'b'}])
        self.a.spawn(cut(), 'cut')
        self.world.run()
        self.assertEqual(self.log[0][0], 'RpcTimeout')

    def test_nodes_outside_any_group_are_cut_off(self):
        self.serve_double()
        self.world.node('c')
        self.world.net.partition([{'a', 'c'}])
        self.call({'x': 1}, timeout=1.0)
        self.world.run()
        self.assertEqual(self.log[0][0], 'RpcTimeout')

    def test_drop_is_seeded(self):
        def pattern():
            world = World(seed=3)
            a, b = world.node('a'), world.node('b')

            async def double(caller, payload):
                return payload
            b.serve('double', double)
            world.net.drop_rate(0.5)
            out = []

            async def caller():
                for i in range(20):
                    try:
                        await a.rpc('b', 'double', {'i': i}, 1.0)
                        out.append(1)
                    except RpcTimeout:
                        out.append(0)
            a.spawn(caller(), 'caller')
            world.run()
            return out
        first, second = pattern(), pattern()
        self.assertEqual(first, second)
        self.assertIn(0, first)
        self.assertIn(1, first)


if __name__ == '__main__':
    unittest.main()
