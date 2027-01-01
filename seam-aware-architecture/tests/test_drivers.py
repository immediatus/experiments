"""Drivers and condition monitors (modes design, Sections 1 and 3).

A driver moves one element of a medium's inside the way production does, as a seeded draw from its own
stream. At level 0 it draws nothing and the run is unchanged. A condition monitor evaluates an interface
condition from the simulator's true state and records when its margin goes to zero or below.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from cairn.rt.api import RpcTimeout
from cairn.rt.sim import World

KINDS = {'state', 'time-scale', 'signal', 'order', 'assumption'}


def busy_world(seed=3, watch=False, **levels):
    """Two nodes exchanging calls for a while; returns the world after the run."""
    w = World(seed=seed)
    if watch:
        w.monitor('m', kind='state', medium='x', period=0.1, margin=lambda: 1.0)
    for name, level in levels.items():
        w.drivers.set(name, level)
    w.net.latency(lambda rng, src, dst: rng.uniform(0.001, 0.005))
    a, b = w.node('a'), w.node('b')
    seen = []

    async def h(caller, payload):
        seen.append(payload['i'])
        return {'t': b.wall()}
    b.serve('h', h)
    replies = []

    async def client():
        for i in range(300):
            try:
                replies.append((await a.rpc('b', 'h', {'i': i}, 1.0))['t'])
            except RpcTimeout:
                replies.append(None)
            await a.sleep(0.5)
    a.spawn(client(), 'client')
    w.run()
    w.seen, w.replies = seen, replies
    return w


class Registry(unittest.TestCase):
    def test_kernel_drivers_are_catalogued(self):
        cat = {d.name: d for d in World(seed=1).drivers.catalog()}
        self.assertTrue({'clock', 'ntp.loss', 'host.stall', 'loss'} <= set(cat))
        for d in cat.values():
            self.assertTrue(d.kinds and set(d.kinds) <= KINDS, d)
            self.assertEqual(sorted(d.levels), [0, 1, 2, 3])
            self.assertTrue(d.medium and d.stream and d.source)

    def test_steal_never_takes_a_whole_host(self):
        # the CPU divides a job's remaining work by its rate, which is above 0 while the host keeps some cores
        cat = {d.name: d for d in World(seed=1).drivers.catalog()}
        for level, params in cat['cpu.steal'].levels.items():
            if params is not None:
                self.assertLess(params['share'], 1.0, level)

    def test_unknown_driver_or_level_is_refused(self):
        w = World(seed=1)
        with self.assertRaises(KeyError):
            w.drivers.set('nope', 1)
        with self.assertRaises(ValueError):
            w.drivers.set('clock', 4)

    def test_level_zero_changes_nothing(self):
        plain = busy_world()
        zero = busy_world(clock=0, loss=0, **{'host.stall': 0})
        self.assertEqual(plain.trace_hash(), zero.trace_hash())
        self.assertEqual(zero.drivers.streams_used(), [])

    def test_each_driver_replays_exactly(self):
        for name in ('clock', 'host.stall', 'loss'):
            self.assertEqual(busy_world(**{name: 3}).trace_hash(), busy_world(**{name: 3}).trace_hash(), name)
        # a host stalls about once an hour at level 3, so a 150 s run rarely sees one: its effect is
        # pinned over four hours in HostStall
        for name in ('clock', 'loss'):
            self.assertNotEqual(busy_world(**{name: 3}).trace_hash(), busy_world().trace_hash(), name)


class HostStall(unittest.TestCase):
    def test_a_stalled_host_makes_no_progress(self):
        # a VM freeze or live-migration blackout: exogenous, unlike garbage collection (see the memory model)
        w = World(seed=2)
        w.drivers.set('host.stall', 3)
        a = w.node('a')
        ticks = []

        async def tick():
            for _ in range(4 * 3600):
                ticks.append(w.now())
                await a.sleep(1.0)
        a.spawn(tick(), 'tick')
        w.run()
        stalls = w.stalls('a')
        self.assertTrue(stalls)
        for start, end in stalls:
            self.assertFalse(any(start < t < end for t in ticks), (start, end))
        gaps = [y - x for x, y in zip(ticks, ticks[1:])]
        self.assertGreater(max(gaps), 1.5)

    def test_a_run_with_stalls_still_goes_quiet(self):
        w = busy_world(**{'host.stall': 3})
        self.assertEqual(len(w.replies), 300)


class Loss(unittest.TestCase):
    def test_loss_on_the_stream_costs_time_not_calls(self):
        # TCP retransmits: at p = 0.05 every call still completes, and some wait a retransmission timeout
        w = busy_world(loss=3)
        self.assertTrue(all(r is not None for r in w.replies))
        self.assertGreater(len(w.seen), 0)
        slow = [s for s in w.recorder.spans if s['kind'] == 'client' and s['end'] - s['start'] >= 0.2]
        self.assertTrue(slow)


class Monitors(unittest.TestCase):
    def test_margins_sampled_and_cracks_opened_and_closed(self):
        w = World(seed=1)
        a = w.node('a')
        depth = {'q': 0}

        async def fill():
            for _ in range(10):
                depth['q'] += 1
                await a.sleep(1)
            for _ in range(10):
                depth['q'] -= 1
                await a.sleep(1)
        a.spawn(fill(), 'fill')
        w.monitor('queue-margin', kind='state', medium='queue', period=0.5, margin=lambda: 6 - depth['q'])
        w.run()
        self.assertTrue(w.conditions)
        self.assertTrue(all(name == 'queue-margin' for _, name, _ in w.conditions))
        cracks = w.cracks()
        self.assertEqual(len(cracks), 1)
        c = cracks[0]
        self.assertEqual((c.name, c.kind, c.medium), ('queue-margin', 'state', 'queue'))
        # a sample at time t sees every event at t: depth reaches 6 at t=5 and falls back to 5 at t=14
        self.assertEqual((c.start, c.end), (5.0, 14.0))

    def test_monitors_do_not_change_the_run(self):
        plain, watched = busy_world(), busy_world(watch=True)
        self.assertEqual(plain.trace_hash(), watched.trace_hash())
        self.assertGreater(len(watched.conditions), 1000)

    def test_contract_monitors_are_kept_apart(self):
        w = World(seed=1)
        w.monitor('reply-within-timeout', kind='contract', medium='component:a', period=1, margin=lambda: -1)
        w.node('a')
        w.run(until=3)
        w.end()
        self.assertEqual([c.kind for c in w.cracks()], ['contract'])


if __name__ == '__main__':
    unittest.main()
