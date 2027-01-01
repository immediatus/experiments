"""Ground truth, spans and metrics: every RPC recorded, trace context carried across calls, and one hash
that changes when anything about a run changes.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World


def two_node_run(seed, jitter=True, world=None):
    world = world if world is not None else World(seed=seed)
    if jitter:
        world.net.latency(lambda rng, src, dst: rng.uniform(0.001, 0.01))
    a, b = world.node('a'), world.node('b')

    async def handler(caller, payload):
        with b.span('work', item=payload['i']):
            await b.sleep(0.005)
        b.metric('handled', 1, method='h')
        return payload

    b.serve('h', handler)

    async def client():
        with a.span('batch'):
            for i in range(3):
                await a.rpc('b', 'h', {'i': i}, 1.0)
    a.spawn(client(), 'client')
    world.run()
    return world


class RecordTest(unittest.TestCase):
    def test_every_rpc_recorded_with_time(self):
        world = two_node_run(1, jitter=False)
        calls = world.recorder.calls
        self.assertEqual([c[1:] for c in calls], [('a', 'b', 'h')] * 3)
        self.assertEqual(calls[0][0], 0.0)

    def test_rpc_creates_client_and_server_spans_under_caller(self):
        world = two_node_run(1, jitter=False)
        spans = world.recorder.spans
        batch = next(s for s in spans if s['name'] == 'batch')
        clients = [s for s in spans if s['kind'] == 'client']
        servers = [s for s in spans if s['kind'] == 'server']
        works = [s for s in spans if s['name'] == 'work']
        self.assertEqual(len(clients), 3)
        self.assertEqual(len(servers), 3)
        for c, srv, w in zip(clients, servers, works):
            self.assertEqual(c['parent'], batch['span'])
            self.assertEqual(srv['parent'], c['span'])
            self.assertEqual(w['parent'], srv['span'])
            self.assertEqual({c['trace'], srv['trace'], w['trace']}, {batch['trace']})
            self.assertEqual(c['attrs'], {'peer': 'b', 'method': 'h'})
            self.assertEqual(srv['node'], 'b')
            self.assertLessEqual(c['start'], srv['start'])
            self.assertLessEqual(srv['end'], c['end'])

    def test_payload_carries_no_trace_field(self):
        world = World(seed=1)
        a, b = world.node('a'), world.node('b')
        seen = []

        async def handler(caller, payload):
            seen.append(payload)
            return {}
        b.serve('h', handler)

        async def client():
            with a.span('root'):
                await a.rpc('b', 'h', {'k': 1}, 1.0)
        a.spawn(client(), 'c')
        world.run()
        self.assertEqual(seen, [{'k': 1}])

    def test_metrics_logged_with_time_node_and_labels(self):
        world = two_node_run(1, jitter=False)
        self.assertEqual(len(world.recorder.metrics), 3)
        t, node, name, labels, value = world.recorder.metrics[0]
        self.assertEqual((node, name, labels, value), ('b', 'handled', {'method': 'h'}, 1))

    def test_trace_hash_equal_for_equal_runs(self):
        self.assertEqual(two_node_run(7).trace_hash(), two_node_run(7).trace_hash())

    def test_trace_hash_differs_when_seed_differs(self):
        self.assertNotEqual(two_node_run(7).trace_hash(), two_node_run(8).trace_hash())

    def test_runtime_has_no_recorder_attribute(self):
        rt = World(seed=1).node('a')
        self.assertFalse(hasattr(rt, 'recorder'))
        self.assertFalse(any('record' in name.lower() for name in vars(rt)))




class KeyLogTest(unittest.TestCase):
    """Beside each call, the key its payload names, so a medium can be a key on a server; never in the digest."""

    def run_keys(self, payloads):
        world = World(seed=1)
        a, b = world.node('a'), world.node('b')

        async def handler(caller, payload):
            return 1
        b.serve('kv_get', handler)

        async def client():
            for p in payloads:
                await a.rpc('b', 'kv_get', p, 1.0)
        a.spawn(client(), 'client')
        world.run()
        return world

    def test_a_call_with_a_key_is_logged_with_it(self):
        w = self.run_keys([{'key': 'collectors/ring', 'index': 0}])
        self.assertEqual([k[1:] for k in w.recorder.keys], [('a', 'b', 'kv_get', 'collectors/ring')])
        self.assertEqual(w.recorder.keys[0][0], w.recorder.calls[0][0])

    def test_a_call_without_a_key_logs_nothing(self):
        w = self.run_keys([{'index': 0}, 'plain'])
        self.assertEqual(w.recorder.keys, [])

    def test_the_key_log_is_not_in_the_digest(self):
        w = self.run_keys([{'key': 'k'}])
        before = w.recorder.digest([], 1.0, 1)
        w.recorder.keys.append((9.0, 'x', 'y', 'z', 'w'))
        self.assertEqual(w.recorder.digest([], 1.0, 1), before)


class DetailOffTest(unittest.TestCase):
    """A warm-up that only needs who touched what can drop spans, metrics and keys without changing the run."""

    def test_with_detail_off_the_run_is_the_same_and_keeps_only_calls_and_touches(self):
        full = two_node_run(7)
        world = World(seed=7)
        world.recorder.detail = False
        lean = two_node_run(7, world=world)
        self.assertEqual(lean.recorder.calls, full.recorder.calls)
        self.assertEqual(lean.recorder.touches, full.recorder.touches)
        self.assertEqual((lean.now(), lean._events), (full.now(), full._events))
        self.assertEqual((lean.recorder.spans, lean.recorder.metrics, lean.recorder.keys), ([], [], []))
        self.assertTrue(full.recorder.spans and full.recorder.metrics)

    def test_since_keeps_exactly_the_spans_and_metrics_a_reader_filtering_on_wall_time_keeps(self):
        full = two_node_run(7)
        cut = sorted(sp['start'] for sp in full.recorder.spans)[2]
        world = World(seed=7)
        world.recorder.since = cut
        late = two_node_run(7, world=world)
        self.assertEqual(late.recorder.spans, [sp for sp in full.recorder.spans if sp['start'] >= cut])
        self.assertEqual(late.recorder.metrics, [m for m in full.recorder.metrics if m[0] >= cut])
        self.assertEqual(late.recorder.calls, full.recorder.calls)
        self.assertEqual((late.now(), late._events), (full.now(), full._events))
        self.assertTrue(0 < len(late.recorder.spans) < len(full.recorder.spans))


if __name__ == '__main__':
    unittest.main()
