"""Two transports and the network interfaces (audit A1, A2, A4).

stream (RPC, as gRPC over TCP): packet loss costs time, not messages. A lost tail segment waits for the
retransmission timeout (rto_min, doubling); a lost earlier segment is recovered by fast retransmit in one
round trip; sustained loss caps a connection's throughput (Mathis and coauthors: MSS / RTT * sqrt(3/2p)).
One connection per caller and callee delivers in order, so a delayed message holds back the ones behind
it. A partition is loss on every attempt: when it heals, retransmission delivers stale requests late.
A process that is down on a live host resets connections at once; a host that is down is silent.

datagram (gossip, as memberlist over UDP): a datagram is lost when any of its fragments is lost; nothing
is retransmitted or ordered.

Each host has a network interface with a bandwidth; a message is serialized at the sender's egress and
the receiver's ingress, pipelined, so concurrent senders queue at a common receiver (incast).

Run: python3 -m unittest discover -s tests
"""
import json
import math
import unittest

import model_path  # noqa: F401
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import Network, World


def fixed(seconds):
    return lambda rng, src, dst: seconds


class Pair:
    """Two hosts, a and b; b serves `put`, which records (time, value)."""

    def __init__(self, seed=1, latency=0.001, handler_delay=0.0, bandwidth=None):
        self.w = World(seed=seed)
        self.w.net.latency(fixed(latency))
        self.w.net.bandwidth(bandwidth)
        self.a, self.b = self.w.node('a'), self.w.node('b')
        self.applied, self.log = [], []

        async def put(caller, payload):
            self.applied.append((self.w.now(), payload.get('v')))
            if handler_delay:
                await self.b.sleep(handler_delay)
            return {}
        self.b.serve('put', put)

    def call(self, timeout, payload=None, at=0.0):
        async def run():
            if at:
                await self.a.sleep(at)
            try:
                await self.a.rpc('b', 'put', payload or {'v': 1}, timeout)
                self.log.append(('ok', self.w.now()))
            except (RpcTimeout, RpcUnavailable, RpcError) as e:
                self.log.append((type(e).__name__, self.w.now()))
        self.a.spawn(run(), 'call')


async def _wrap(p, i):
    await p.a.rpc('b', 'put', {'v': i}, 10.0)


class StreamLoss(unittest.TestCase):
    def test_tail_loss_costs_the_retransmission_timeout(self):
        # p = 0.01 per packet; a one-packet call loses its request or its reply with 1 - 0.99^2
        slow = total = 0
        extra = []
        for seed in range(30):
            p = Pair(seed=seed, latency=0.0005)
            p.w.net.drop_rate(0.01)

            async def client(p=p):
                for _ in range(200):
                    start = p.w.now()
                    await p.a.rpc('b', 'put', {}, 10.0)
                    extra.append(p.w.now() - start)
            p.a.spawn(client(), 'client')
            p.w.run()
            self.assertEqual(p.w.errors, [])
        total = len(extra)
        slow = sum(e >= 0.2 for e in extra)
        share = slow / total
        self.assertTrue(0.014 <= share <= 0.026, share)
        # a delayed call waits rto_min once (0.2 s), or 0.2 + 0.4 after a second loss, plus the round trip
        for e in extra:
            if e >= 0.2:
                self.assertTrue(any(abs(e - (r + 0.001)) < 1e-4 for r in (0.2, 0.6, 0.4, 1.4)), e)

    def test_loss_off_draws_nothing(self):
        p = Pair()
        p.call(1.0)
        p.w.run()
        self.assertNotIn('loss', p.w.drivers.streams_used())

    def test_throughput_under_loss_follows_mathis(self):
        # 10 MB over RTT 2 ms at p = 0.01: about MSS / RTT * sqrt(1.5 / p) = 8.87 MB/s, so about 1.13 s
        rate = 1448 / 0.002 * math.sqrt(1.5 / 0.01)
        times = []
        for seed in range(30):
            p = Pair(seed=seed, latency=0.001, bandwidth=1.25e9)
            p.w.net.drop_rate(0.01)
            p.call(60.0, payload={'v': 'x' * 10_000_000})
            p.w.run()
            times.append(p.applied[0][0])
        times.sort()
        floor = 10_000_000 / rate
        self.assertGreaterEqual(times[0], floor)
        self.assertLess(times[len(times) // 2], floor * 1.02 + 0.2)


class StreamPartitions(unittest.TestCase):
    def test_retransmissions_back_off_until_the_path_heals(self):
        p = Pair(latency=0.001)
        p.w.net.block('a', 'b', 'stream')
        p.call(5.0)
        p.w.run(until=1.0)
        p.w.net.unblock('a', 'b', 'stream')
        p.w.run()
        # attempts at 0, 0.2, 0.6, 1.4: the fourth gets through
        self.assertAlmostEqual(p.applied[0][0], 1.401, places=9)
        self.assertEqual(p.log[0][0], 'ok')

    def test_a_healed_partition_delivers_a_request_its_caller_gave_up_on(self):
        p = Pair(latency=0.001)
        p.w.net.partition([{'a'}, {'b'}])
        p.call(0.5)
        p.w.run(until=1.0)
        p.w.net.heal()
        p.w.run()
        self.assertEqual(p.log, [('RpcTimeout', 0.5)])
        self.assertEqual([round(t, 9) for t, _ in p.applied], [1.401])

    def test_retransmission_gives_up_after_the_retry_limit(self):
        p = Pair(latency=0.001)
        p.w.net.tcp(retries=3)
        p.w.net.block('a', 'b', 'stream')
        p.call(10.0)
        p.w.run()
        # attempts at 0, 0.2, 0.6, 1.4; the connection is declared dead at 1.4 + 1.6
        self.assertEqual([(k, round(t, 9)) for k, t in p.log], [('RpcUnavailable', 3.0)])
        self.assertEqual(p.applied, [])

    def test_one_direction_blocked_loses_the_reply_only(self):
        p = Pair(latency=0.001)
        p.w.net.block('b', 'a')
        p.call(1.0)
        p.w.run()
        self.assertEqual(len(p.applied), 1)
        self.assertEqual(p.log[0][0], 'RpcTimeout')

    def test_a_datagram_partition_leaves_rpc_working(self):
        p = Pair(latency=0.001)
        got = []

        async def ping(caller, payload):
            got.append(payload)
        p.b.on('ping', ping)
        p.w.net.partition([{'a'}, {'b'}], transport='datagram')
        p.a.send('b', 'ping', {'n': 1})
        p.call(1.0)
        p.w.run()
        self.assertEqual((got, p.log[0][0]), ([], 'ok'))


class StreamCrashes(unittest.TestCase):
    def test_a_down_process_resets_at_once(self):
        p = Pair(latency=0.001)
        p.w.crash('b')
        p.call(5.0)
        p.w.run()
        self.assertEqual([(k, round(t, 9)) for k, t in p.log], [('RpcUnavailable', 0.002)])

    def test_a_crash_during_the_call_resets_the_caller(self):
        p = Pair(latency=0.001, handler_delay=10.0)
        p.call(5.0)
        p.w.run(until=0.5)
        p.w.crash('b')
        p.w.run()
        self.assertEqual([(k, round(t, 9)) for k, t in p.log], [('RpcUnavailable', 0.501)])

    def test_a_crash_behind_a_partition_is_a_timeout(self):
        p = Pair(latency=0.001, handler_delay=10.0)
        p.call(5.0)
        p.w.run(until=0.5)
        p.w.net.partition([{'a'}, {'b'}])
        p.w.crash('b')
        p.w.run()
        self.assertEqual(p.log, [('RpcTimeout', 5.0)])

    def test_a_down_host_is_silent(self):
        p = Pair(latency=0.001)
        p.w.crash('b', host=True)
        p.call(5.0)
        p.w.run()
        self.assertEqual(p.log, [('RpcTimeout', 5.0)])

    def test_a_host_going_down_under_a_request_in_flight_stays_silent(self):
        p = Pair(latency=0.5)
        p.call(2.0)
        p.w.run(until=0.1)
        p.w.crash('b', host=True)
        p.w.run()
        self.assertEqual(p.log, [('RpcTimeout', 2.0)])

    def test_abandoned_calls_leave_no_registration(self):
        p = Pair(latency=0.5)
        tasks = [p.a.spawn(_wrap(p, i), 'c') for i in range(5)]
        p.w.run(until=0.1)
        for t in tasks:
            t.cancel()
        p.w.run()
        self.assertEqual(p.w._calls, {})

    def test_a_request_reaching_a_restarted_process_is_reset(self):
        p = Pair(latency=0.5)
        p.call(2.0)
        p.w.run(until=0.1)
        p.w.crash('b')

        async def main(rt):
            async def put(caller, payload):
                p.applied.append(('new', payload['v']))
                return {}
            rt.serve('put', put)
        p.w.restart('b', main)
        p.w.run()
        self.assertEqual(p.applied, [])
        self.assertEqual(p.log[0][0], 'RpcUnavailable')


class StreamOrder(unittest.TestCase):
    def test_one_connection_delivers_in_send_order(self):
        w = World(seed=5)
        w.net.latency(lambda rng, src, dst: rng.lognormvariate(math.log(0.001), 1.0))
        a, b = w.node('a'), w.node('b')
        seen = {}

        async def put(caller, payload):
            seen[payload['i']] = w.now()
            return {}
        b.serve('put', put)

        async def call(i):
            await a.rpc('b', 'put', {'i': i}, 10.0)

        async def sender():
            # one sender, so the send order is the index order (tasks started in one instant run in a
            # seeded order); 0.1 ms apart, well inside the latency spread, so independent latencies
            # would reorder them
            for i in range(50):
                a.spawn(call(i), 'c%d' % i)
                await a.sleep(0.0001)
        a.spawn(sender(), 'sender')
        w.run()
        # bytes arrive in send order; handlers that start in the same instant race, as goroutines do
        arrivals = [seen[i] for i in range(50)]
        self.assertEqual(arrivals, sorted(arrivals))
        # a slow message holds the ones sent after it, so arrivals bunch: fewer instants than messages
        self.assertTrue(3 < len(set(arrivals)) < 50, len(set(arrivals)))

    def test_a_held_message_blocks_the_ones_behind_it(self):
        p = Pair(latency=0.001)
        p.w.net.block('a', 'b', 'stream')
        p.call(5.0, payload={'v': 1})
        p.w.run(until=0.05)
        p.w.net.unblock('a', 'b', 'stream')
        p.call(5.0, payload={'v': 2})
        p.w.run()
        # the second request could arrive at 0.051, but waits behind the first, retransmitted at 0.2
        self.assertEqual(sorted((round(t, 9), v) for t, v in p.applied), [(0.201, 1), (0.201, 2)])


class Interfaces(unittest.TestCase):
    def test_a_megabyte_costs_its_serialization(self):
        p = Pair(latency=0.0, bandwidth=1.25e9)
        p.call(5.0, payload={'v': 'x' * 1_000_000})
        p.w.run()
        size = p.w.net.wire_size({'v': 'x' * 1_000_000})
        self.assertAlmostEqual(p.applied[0][0], size / 1.25e9, places=9)

    def test_concurrent_senders_queue_at_the_receiver(self):
        w = World(seed=1)
        w.net.latency(fixed(0.0))
        w.net.bandwidth(1.25e9)
        r = w.node('r')
        arrivals = []

        async def put(caller, payload):
            arrivals.append(w.now())
            return {}
        r.serve('put', put)
        async def call(s):
            await s.rpc('r', 'put', {'v': 'x' * 1_000_000}, 5.0)
        for i in range(10):
            s = w.node('s%d' % i)
            s.spawn(call(s), 'c')
        w.run()
        unit = w.net.wire_size({'v': 'x' * 1_000_000}) / 1.25e9
        self.assertEqual([round(t / unit, 6) for t in sorted(arrivals)], [float(k) for k in range(1, 11)])


    def test_the_receiver_is_claimed_when_bytes_arrive_not_when_sent(self):
        # a far sender's message, sent first, must not hold the interface against a near one arriving earlier
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.050 if src == 'far' else 0.001)
        w.net.bandwidth(1.25e9)
        r, far, near = w.node('r'), w.node('far'), w.node('near')
        arrivals = {}

        async def put(caller, payload):
            arrivals[caller] = w.now()
            return {}
        r.serve('put', put)

        async def call(s):
            await s.rpc('r', 'put', {'v': 'x' * 1000}, 5.0)
        far.spawn(call(far), 'c')
        w.run(until=0.0001)
        near.spawn(call(near), 'c')
        w.run()
        unit = w.net.wire_size({'v': 'x' * 1000}) / 1.25e9
        self.assertAlmostEqual(arrivals['near'], 0.0001 + 0.001 + unit, places=9)
        self.assertAlmostEqual(arrivals['far'], 0.050 + unit, places=9)


class Datagrams(unittest.TestCase):
    def test_delivered_once_after_the_latency(self):
        p = Pair(latency=0.002)
        got = []

        async def ping(caller, payload):
            got.append((caller, payload, p.w.now()))
        p.b.on('ping', ping)
        p.a.send('b', 'ping', {'n': 1})
        p.w.run()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][:2], ('a', {'n': 1}))
        self.assertAlmostEqual(got[0][2], 0.002, places=6)

    def test_loss_drops_without_retransmission(self):
        lost = sent = 0
        for seed in range(20):
            p = Pair(seed=seed)
            p.w.net.drop_rate(0.05)
            got = []

            async def ping(caller, payload, got=got):
                got.append(payload)
            p.b.on('ping', ping)
            for i in range(200):
                p.a.send('b', 'ping', {'n': i})
            p.w.run()
            sent += 200
            lost += 200 - len(got)
        self.assertTrue(0.035 <= lost / sent <= 0.065, lost / sent)

    def test_oversized_datagram_is_refused_at_the_sender(self):
        p = Pair()
        with self.assertRaises(ValueError):
            p.a.send('b', 'ping', {'v': 'x' * 70_000})

    def test_to_a_down_process_vanishes(self):
        p = Pair()
        got = []

        async def ping(caller, payload):
            got.append(payload)
        p.b.on('ping', ping)
        p.w.crash('b')
        p.a.send('b', 'ping', {})
        p.w.run()
        self.assertEqual((got, p.w.errors), ([], []))


class HttpPool(unittest.TestCase):
    """rt.http_pool: HTTP/1.1 connections as Go's Transport keeps them, one request at a time on each.
    At a fixed 1 ms latency a dialed call takes four latencies (SYN, SYN-ACK, request, reply) and a call on
    a kept connection two."""

    def setup(self, handler_delay=0.0):
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        a, b = w.node('a'), w.node('b')

        async def put(caller, payload):
            if handler_delay:
                await b.sleep(handler_delay)
            return {}
        b.serve('put', put)
        return w, a, b, a.http_pool(idle_timeout=120.0)

    def timed(self, w, a, pool, timeout=1.0, at=None):
        out = []

        async def go():
            if at is not None:
                await a.sleep(max(0.0, at - w.now()))
            t0 = w.now()
            try:
                await pool.rpc(lambda: 'b', 'put', {}, timeout)
                out.append(round(w.now() - t0, 6))
            except (RpcTimeout, RpcUnavailable, RpcError) as e:
                out.append(type(e).__name__)
        a.spawn(go(), 'go')
        return out

    def test_a_pool_reuses_one_connection_for_sequential_calls(self):
        w, a, b, pool = self.setup()
        first = self.timed(w, a, pool)
        w.run(until=1.0)
        second = self.timed(w, a, pool)
        w.run(until=2.0)
        self.assertAlmostEqual(first[0], 0.004, places=4)
        self.assertAlmostEqual(second[0], 0.002, places=4)

    def test_a_pool_redials_after_a_timeout(self):
        w, a, b, pool = self.setup(handler_delay=2.0)
        first = self.timed(w, a, pool, timeout=1.0)
        w.run(until=5.0)
        b.serve('put', lambda caller, payload: _empty())
        second = self.timed(w, a, pool)
        w.run(until=6.0)
        self.assertEqual(first, ['RpcTimeout'])
        self.assertAlmostEqual(second[0], 0.004, places=4)

    def test_an_idle_connection_expires_after_the_idle_timeout(self):
        w, a, b, pool = self.setup()
        self.timed(w, a, pool)
        w.run(until=1.0)
        late = self.timed(w, a, pool, at=130.0)
        w.run(until=131.0)
        self.assertAlmostEqual(late[0], 0.004, places=4)

    def test_a_peer_restarted_on_a_live_host_closes_the_idle_connection(self):
        w, a, b, pool = self.setup()
        self.timed(w, a, pool)
        w.run(until=1.0)
        w.crash('b')

        async def main(rt):
            rt.serve('put', lambda caller, payload: _empty())
        w.restart('b', main)
        w.run(until=2.0)
        again = self.timed(w, a, pool)
        w.run(until=3.0)
        self.assertAlmostEqual(again[0], 0.004, places=4)

    def test_an_idle_connection_to_a_lost_host_looks_alive_until_the_call_times_out(self):
        w, a, b, pool = self.setup()
        self.timed(w, a, pool)
        w.run(until=1.0)
        w.crash('b', host=True)
        out = self.timed(w, a, pool, timeout=1.0)
        w.run(until=3.0)
        self.assertEqual(out, ['RpcTimeout'])


async def _empty():
    return {}




class Connections(unittest.TestCase):
    """rt.push: a one-way message on a new connection, as memberlist's TCP transport sends packets."""

    def setup(self, timeout, cut_until=None):
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        a, b = w.node('a'), w.node('b')
        got, out = [], []

        async def note(caller, payload):
            got.append(w.now())
        b.serve('note', note)
        if cut_until is not None:
            w.net.block('a', 'b')

            async def heal():
                await a.sleep(cut_until)
                w.net.unblock('a', 'b')
            a.spawn(heal(), 'heal')

        async def send():
            try:
                await a.push('b', 'note', {}, timeout)
                out.append(('connected', w.now()))
            except RpcTimeout:
                out.append(('timeout', w.now()))
        a.spawn(send(), 'send')
        w.run()
        return got, out

    def test_a_lost_syn_waits_for_the_one_second_syn_timer(self):
        got, out = self.setup(timeout=1.5, cut_until=0.3)
        self.assertAlmostEqual(out[0][1], 1.002, places=6)  # SYN again at 1 s, then SYN-ACK
        self.assertEqual(out[0][0], 'connected')
        self.assertAlmostEqual(got[0], 1.003, places=6)

    def test_a_dial_timeout_shorter_than_the_syn_timer_drops_the_message(self):
        got, out = self.setup(timeout=0.5, cut_until=0.3)
        self.assertEqual(out, [('timeout', 0.5)])
        self.assertEqual(got, [])

    def test_handshake_loss_fails_about_one_dial_in_five_at_ten_percent_loss(self):
        # SYN and SYN-ACK are each lost with p = 0.1, and either loss outlasts a 500 ms dial timeout:
        # 1 - 0.9^2 = 0.19 of dials fail
        w = World(seed=3)
        w.net.latency(lambda rng, src, dst: 0.001)
        w.net.drop_rate(0.1)
        a, b = w.node('a'), w.node('b')
        b.serve('note', lambda caller, payload: None)
        out = []

        async def send():
            for _ in range(2000):
                try:
                    await a.push('b', 'note', {}, 0.5)
                    out.append(1)
                except RpcTimeout:
                    out.append(0)
        a.spawn(send(), 'send')
        w.run()
        self.assertAlmostEqual(1 - sum(out) / len(out), 0.19, delta=0.03)

    def test_messages_on_separate_connections_do_not_wait_for_each_other(self):
        # the first message's data is lost once and waits 200 ms for retransmission; the second, on its
        # own connection, is not held behind it
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        a, b = w.node('a'), w.node('b')
        got = []

        async def note(caller, payload):
            got.append((payload['n'], w.now()))
        b.serve('note', note)

        async def send():
            await a.push('b', 'note', {'n': 1}, 0.5)
            w.net.block('a', 'b')  # the first message's data meets the cut
            await a.sleep(0.0005)
            w.net.unblock('a', 'b')
            await a.push('b', 'note', {'n': 2}, 0.5)
        a.spawn(send(), 'send')
        w.run()
        self.assertEqual([n for n, _ in sorted(got, key=lambda g: g[1])], [2, 1])

    def test_a_call_on_a_new_connection_sends_nothing_when_the_dial_fails(self):
        # on the shared connection a request sent into a cut is retransmitted and arrives after the
        # heal; a call that dials its own connection, as memberlist's push-pull does, never got one
        for connect_timeout, expect in ((None, 1), (0.5, 0)):
            w = World(seed=1)
            w.net.latency(lambda rng, src, dst: 0.001)
            a, b = w.node('a'), w.node('b')
            got, out = [], []

            async def state(caller, payload):
                got.append(w.now())
                return {}
            b.serve('state', state)
            w.net.block('a', 'b')

            async def call():
                try:
                    await a.rpc('b', 'state', {}, 2.0, connect_timeout=connect_timeout)
                except RpcTimeout:
                    out.append('timeout')
                await a.sleep(10.0)
                w.net.unblock('a', 'b')
            a.spawn(call(), 'call')
            w.run()
            self.assertEqual(out, ['timeout'])
            self.assertEqual(len(got), expect, connect_timeout)

    def test_a_call_on_a_new_connection_pays_the_handshake(self):
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        a, b = w.node('a'), w.node('b')
        out = []

        async def echo(caller, payload):
            return payload
        b.serve('echo', echo)

        async def call():
            out.append(await a.rpc('b', 'echo', {'x': 1}, 2.0, connect_timeout=0.5))
            out.append(w.now())
        a.spawn(call(), 'call')
        w.run()
        self.assertEqual(out[0], {'x': 1})
        self.assertAlmostEqual(out[1], 0.004, places=6)  # SYN, SYN-ACK, request, reply


class WireEncoding(unittest.TestCase):
    """One encoding per message gives both what the receiver holds and the bytes it costs on the wire."""

    PAYLOADS = ({'tenant': 't', 'series': [{'labels': [['a', 'b']], 'n': 8, 't': 1}]}, [1, 2.5, None, True],
                {'k': (1, 2), 'nested': {'x': [{'y': 'é'}]}}, {1: 'int key'}, 'text', 3, float('inf'), [])

    def test_encode_returns_the_json_copy_and_the_wire_size_of_one_message(self):
        for p in self.PAYLOADS:
            body, size = Network.encode(p)
            self.assertEqual(json.dumps(body), json.dumps(json.loads(json.dumps(p))), p)
            self.assertEqual(size, Network.wire_size(p), p)

    def test_encode_rejects_a_payload_json_cannot_carry(self):
        with self.assertRaises(TypeError):
            Network.encode({'s': {1, 2}})


if __name__ == '__main__':
    unittest.main()
