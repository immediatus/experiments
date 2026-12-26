"""Behaviour both runtimes must share, written once against a small adapter.

A component that passes in simulation must behave the same in real mode, or real mode's artifacts would
describe a different system from the one the numbers come from. Each adapter provides:

    env.node(name, zone='z0') -> runtime
    env.go(rt, coro)            run a coroutine as a task of that node
    env.run(seconds)            let the system run for that long (virtual or real)
    env.crash(name); env.restart(name, main)
    env.spans(); env.calls()    the exported spans, and the ground-truth calls
    env.end()                   end the run; return (and clear) the failures no task retrieved

Durations are real seconds in real mode, so they are kept short.
"""
from __future__ import annotations

from tally.rt.api import Cancelled, CloseConnection, DiskError, RpcError, RpcTimeout, RpcUnavailable


class Conformance:
    def make_env(self):
        raise NotImplementedError

    def setUp(self):
        self.env = self.make_env()
        self.a = self.env.node('a')
        self.b = self.env.node('b')
        self.log = []

    def tearDown(self):
        self.env.close()

    def serve_basic(self):
        async def double(caller, payload):
            return {'x': payload['x'] * 2, 'from': caller}

        async def bad(caller, payload):
            raise KeyError('k')

        async def slow(caller, payload):
            await self.b.sleep(1.0)
            return {}

        async def echo(caller, payload):
            return payload
        for name, fn in (('double', double), ('bad', bad), ('slow', slow), ('echo', echo)):
            self.b.serve(name, fn)

    def call(self, method, payload, timeout=0.5, target='b'):
        async def caller():
            try:
                self.log.append(('ok', await self.a.rpc(target, method, payload, timeout)))
            except (RpcError, RpcTimeout, RpcUnavailable) as e:
                self.log.append((type(e).__name__, str(e)))
        self.env.go(self.a, caller())

    def test_rpc_round_trip(self):
        self.serve_basic()
        self.call('double', {'x': 4})
        self.env.run(0.3)
        self.assertEqual(self.log, [('ok', {'x': 8, 'from': 'a'})])

    def test_remote_error(self):
        self.serve_basic()
        self.call('bad', {})
        self.env.run(0.3)
        self.assertEqual(self.log[0][0], 'RpcError')
        self.assertIn('KeyError', self.log[0][1])

    def test_a_served_handler_can_be_wrapped_through_handler(self):
        self.serve_basic()
        inner = self.b.handler('double')
        seen = []

        async def watched(caller, payload):
            seen.append(payload['x'])
            return await inner(caller, payload)
        self.b.serve('double', watched)
        self.call('double', {'x': 4})
        self.env.run(0.3)
        self.assertEqual((seen, self.log), ([4], [('ok', {'x': 8, 'from': 'a'})]))

    def test_unknown_method(self):
        self.serve_basic()
        self.call('nope', {})
        self.env.run(0.3)
        self.assertEqual(self.log[0][0], 'RpcError')

    def test_a_handler_that_closes_the_connection_leaves_its_caller_unavailable(self):
        async def close(caller, payload):
            raise CloseConnection()
        self.b.serve('close', close)
        self.call('close', {})
        self.env.run(0.3)
        self.assertEqual(self.log[0][0], 'RpcUnavailable')

    def test_a_pooled_call_round_trip(self):
        self.serve_basic()
        pool = self.a.http_pool(idle_timeout=120.0)

        async def caller():
            for x in (1, 2):
                self.log.append(await pool.rpc(lambda: 'b', 'double', {'x': x}, 0.5))
        self.env.go(self.a, caller())
        self.env.run(0.3)
        self.assertEqual(self.log, [{'x': 2, 'from': 'a'}, {'x': 4, 'from': 'a'}])

    def test_a_pooled_call_to_a_crashed_process_is_unavailable(self):
        self.serve_basic()
        self.env.crash('b')
        pool = self.a.http_pool(idle_timeout=120.0)

        async def caller():
            try:
                await pool.rpc(lambda: 'b', 'double', {'x': 1}, 0.5)
            except (RpcTimeout, RpcUnavailable) as e:
                self.log.append(type(e).__name__)
        self.env.go(self.a, caller())
        self.env.run(0.3)
        self.assertEqual(self.log, ['RpcUnavailable'])

    def test_timeout(self):
        self.serve_basic()
        self.call('slow', {}, timeout=0.2)
        self.env.run(0.5)
        self.assertEqual(self.log, [('RpcTimeout', self.log[0][1])])

    def test_json_round_trip(self):
        self.serve_basic()
        self.call('echo', {'t': (1, 2), 'n': None})
        self.env.run(0.3)
        self.assertEqual(self.log, [('ok', {'t': [1, 2], 'n': None})])

    def test_non_json_payload_rejected_at_caller(self):
        async def caller():
            try:
                await self.a.rpc('b', 'echo', {'s': {1}}, 0.5)
            except TypeError:
                self.log.append('TypeError')
        self.env.go(self.a, caller())
        self.env.run(0.1)
        self.assertEqual(self.log, ['TypeError'])

    def test_spawn_cancel_and_await(self):
        async def sleeper():
            try:
                await self.a.sleep(5)
            except Cancelled:
                self.log.append('cancelled')
                raise

        async def child():
            await self.a.sleep(0.05)
            return 7

        async def parent():
            handle = self.a.spawn(sleeper(), 'sleeper')
            self.log.append(await self.a.spawn(child(), 'child'))
            handle.cancel()
            await self.a.sleep(0.05)
            self.log.append(handle.done())
        self.env.go(self.a, parent())
        self.env.run(0.3)
        self.assertEqual(self.log, [7, 'cancelled', True])

    def test_a_process_crash_keeps_what_the_process_wrote(self):
        async def write():
            await self.a.disk.write('f', b'unsynced')
        self.env.go(self.a, write())
        self.env.run(0.1)
        self.env.crash('a')

        async def main(rt):
            self.log.append(await rt.disk.read('f'))
        self.env.restart('a', main)
        self.env.run(0.1)
        self.assertEqual(self.log, [b'unsynced'])

    def test_disk_durability_and_crash(self):
        async def write():
            await self.a.disk.write('kept', b'1')
            await self.a.disk.fsync('kept')
            await self.a.disk.write('lost', b'2')
            await self.a.disk.fsync_dir()
            await self.a.disk.write('lost', b'3')
            await self.a.disk.write('nameless', b'4')
        self.env.go(self.a, write())
        self.env.run(0.1)
        self.env.crash('a', host=True)

        async def main(rt):
            out = {}
            for path in ('kept', 'lost', 'nameless'):
                try:
                    out[path] = await rt.disk.read(path)
                except DiskError:
                    out[path] = None
            self.log.append(out)
            self.log.append(await rt.disk.list(''))
        self.env.restart('a', main)
        self.env.run(0.1)
        # 'lost' had a durable name and unsynced contents: a crash may leave none, part or all of them
        out, names = self.log
        self.assertEqual((out['kept'], out['nameless'], names), (b'1', None, ['kept', 'lost']))
        self.assertIn(out['lost'], (b'', b'3'))

    def test_rpc_to_crashed_process_is_unavailable(self):
        self.serve_basic()
        self.env.crash('b')
        self.call('double', {'x': 1}, timeout=0.2)
        self.env.run(0.4)
        self.assertEqual(self.log[0][0], 'RpcUnavailable')

    def test_a_handler_learns_that_its_callers_process_died(self):
        # a process's kernel resets its connections when it dies: the server side of a held call sees it too
        async def hold(caller, payload):
            gone = self.b.caller_gone()
            self.log.append(('holding', gone.is_set()))
            await gone.wait()
            self.log.append(('gone', caller))
            return {}
        self.b.serve('hold', hold)
        self.call('hold', {}, timeout=10.0)
        self.env.run(0.2)
        self.env.crash('a')
        self.env.run(0.3)
        self.assertEqual(self.log, [('holding', False), ('gone', 'a')])

    def test_a_caller_that_times_out_is_gone_for_the_handler(self):
        # a client deadline or cancellation resets its stream (gRPC RST_STREAM); the server's context ends
        async def hold(caller, payload):
            await self.b.caller_gone().wait()
            self.log.append(('gone', caller))
            return {}
        self.b.serve('hold', hold)
        self.call('hold', {}, timeout=0.2)
        self.env.run(0.5)
        self.assertEqual([e[0] for e in self.log], ['RpcTimeout', 'gone'])

    def test_a_caller_that_gets_its_reply_is_not_gone(self):
        seen = []

        async def quick(caller, payload):
            gone = self.b.caller_gone()

            async def watch():
                await self.b.sleep(0.2)
                seen.append(gone.is_set())
            self.b.spawn(watch(), 'watch')
            return {}
        self.b.serve('quick', quick)
        self.call('quick', {})
        self.env.run(0.4)
        self.assertEqual((self.log[0][0], seen), ('ok', [False]))

    def test_caller_gone_outside_a_handler_is_an_error(self):
        with self.assertRaises(RuntimeError):
            self.b.caller_gone()

    def test_span_parent_propagates_and_calls_recorded(self):
        async def handler(caller, payload):
            with self.b.span('work'):
                await self.b.sleep(0.01)
            return {}
        self.b.serve('h', handler)

        async def client():
            with self.a.span('root'):
                await self.a.rpc('b', 'h', {}, 0.5)
        self.env.go(self.a, client())
        self.env.run(0.3)
        spans = {s['name'] + ':' + s['kind']: s for s in self.env.spans()}
        self.assertEqual(spans['h:client']['parent'], spans['root:internal']['span'])
        self.assertEqual(spans['h:server']['parent'], spans['h:client']['span'])
        self.assertEqual(spans['work:internal']['parent'], spans['h:server']['span'])
        self.assertEqual(len({s['trace'] for s in spans.values()}), 1)
        self.assertEqual([tuple(c[1:]) for c in self.env.calls()], [('a', 'b', 'h')])

    def test_rng_stream_identical_across_runtimes(self):
        # seed 1, node a, stream net: the sha256 derivation pinned, so both runtimes draw the same numbers
        self.assertEqual(self.a.rng('net').random(), 0.051281103036521)

    def test_large_payload_round_trip(self):
        self.serve_basic()
        big = 'x' * 300_000
        self.call('echo', {'s': big})
        self.env.run(0.5)
        self.assertEqual(self.log, [('ok', {'s': big})])

    def test_unretrieved_failure_of_spawned_task_reported(self):
        async def child():
            raise ValueError('nobody awaits me')

        async def parent():
            self.a.spawn(child(), 'child')
            await self.a.sleep(0.01)
        self.env.go(self.a, parent())
        self.env.run(0.1)
        self.assertEqual([type(e).__name__ for _, e in self.env.end()], ['ValueError'])

    def test_disk_read_range(self):
        async def run():
            await self.a.disk.write('f', b'0123456789')
            self.log.append(await self.a.disk.read('f', 2, 3))
            self.log.append(await self.a.disk.read('f', 8))
        self.env.go(self.a, run())
        self.env.run(0.1)
        self.assertEqual(self.log, [b'234', b'89'])

    def test_compute_completes_and_rejects_negative_work(self):
        async def run():
            await self.a.compute(0.001)
            self.log.append('done')
            try:
                await self.a.compute(-1)
            except ValueError:
                self.log.append('ValueError')
        self.env.go(self.a, run())
        self.env.run(0.1)
        self.assertEqual(self.log, ['done', 'ValueError'])

    def test_datagram_delivered_to_its_handler(self):
        got = []

        async def ping(caller, payload):
            got.append((caller, payload))
        self.b.on('ping', ping)

        async def send():
            self.a.send('b', 'ping', {'n': [1, 2]})
        self.env.go(self.a, send())
        self.env.run(0.2)
        self.assertEqual(got, [('a', {'n': [1, 2]})])

    def test_oversized_datagram_refused_at_sender(self):
        async def send():
            try:
                self.a.send('b', 'ping', {'v': 'x' * 70_000})
            except ValueError:
                self.log.append('ValueError')
        self.env.go(self.a, send())
        self.env.run(0.1)
        self.assertEqual(self.log, ['ValueError'])

    def test_datagram_to_crashed_process_vanishes(self):
        got = []

        async def ping(caller, payload):
            got.append(payload)
        self.b.on('ping', ping)
        self.env.crash('b')

        async def send():
            self.a.send('b', 'ping', {})
        self.env.go(self.a, send())
        self.env.run(0.2)
        self.assertEqual(got, [])

    def test_memory_accounting_accepts_sizes_and_rejects_negatives(self):
        async def run():
            self.a.retain(1000)
            await self.a.compute(0.001, alloc=500)
            self.a.release(1000)
            for bad in (lambda: self.a.retain(-1), lambda: self.a.release(-1)):
                try:
                    bad()
                except ValueError:
                    self.log.append('ValueError')
            try:
                await self.a.compute(0.0, alloc=-1)
            except ValueError:
                self.log.append('ValueError')
            self.log.append('done')
        self.env.go(self.a, run())
        self.env.run(0.1)
        self.assertEqual(self.log, ['ValueError'] * 3 + ['done'])

    def test_clocks_measure_a_sleep(self):
        async def run():
            m0, w0 = self.a.monotonic(), self.a.wall()
            await self.a.sleep(0.05)
            m1, w1 = self.a.monotonic(), self.a.wall()
            self.log.append((m1 - m0 >= 0.05 - 1e-9, 0.0 < w1 - w0 < 1.0, m1 >= m0))
        self.env.go(self.a, run())
        self.env.run(0.2)
        self.assertEqual(self.log, [(True, True, True)])

    def test_event_wakes_every_waiter_once_set(self):
        ev = self.a.event()

        async def waiter(tag):
            await ev.wait()
            self.log.append(tag)

        async def setter():
            await self.a.sleep(0.05)
            self.log.append(('before', ev.is_set()))
            ev.set()
            await ev.wait()  # already set: returns at once
            self.log.append('again')
        self.env.go(self.a, waiter('w1'))
        self.env.go(self.a, waiter('w2'))
        self.env.go(self.a, setter())
        self.env.run(0.2)
        self.assertEqual(self.log[0], ('before', False))
        self.assertEqual(sorted(self.log[1:]), ['again', 'w1', 'w2'])

    def test_event_clear_makes_waiters_wait_again(self):
        ev = self.a.event()
        ev.set()
        ev.clear()

        async def waiter():
            await ev.wait()
            self.log.append('woke')

        async def setter():
            await self.a.sleep(0.05)
            self.log.append('set')
            ev.set()
        self.env.go(self.a, waiter())
        self.env.go(self.a, setter())
        self.env.run(0.2)
        self.assertEqual(self.log, ['set', 'woke'])

    def test_cancelled_waiter_leaves_the_event(self):
        ev = self.a.event()

        async def waiter():
            try:
                await ev.wait()
                self.log.append('woke')
            except Cancelled:
                self.log.append('cancelled')
                raise

        async def main():
            handle = self.a.spawn(waiter(), 'waiter')
            await self.a.sleep(0.05)
            handle.cancel()
            await self.a.sleep(0.05)
            ev.set()
            await self.a.sleep(0.05)
            self.log.append(handle.done())
        self.env.go(self.a, main())
        self.env.run(0.3)
        self.assertEqual(self.log, ['cancelled', True])

    def test_push_delivers_one_way_on_a_new_connection(self):
        async def note(caller, payload):
            self.log.append(('got', caller, payload['x']))
            return {'ignored': True}
        self.b.serve('note', note)

        async def sender():
            self.log.append(('pushed', await self.a.push('b', 'note', {'x': 1}, 0.5)))
        self.env.go(self.a, sender())
        self.env.run(0.3)
        self.assertEqual(sorted(self.log), [('got', 'a', 1), ('pushed', None)])

    def test_push_to_a_crashed_process_is_refused(self):
        self.b.serve('note', lambda caller, payload: None)
        self.env.crash('b')

        async def sender():
            try:
                await self.a.push('b', 'note', {}, 0.5)
                self.log.append('pushed')
            except (RpcTimeout, RpcUnavailable) as e:
                self.log.append(type(e).__name__)
        self.env.go(self.a, sender())
        self.env.run(0.3)
        self.assertEqual(self.log, ['RpcUnavailable'])

    def test_push_opens_a_client_span_that_parents_the_handler(self):
        async def note(caller, payload):
            return None
        self.b.serve('note', note)

        async def sender():
            await self.a.push('b', 'note', {}, 0.5)
        self.env.go(self.a, sender())
        self.env.run(0.3)
        spans = [s for s in self.env.spans() if s['name'] == 'note']
        client = [s for s in spans if s['kind'] == 'client']
        server = [s for s in spans if s['kind'] == 'server']
        self.assertEqual(len(client), 1)
        self.assertEqual(len(server), 1)
        self.assertEqual(server[0]['parent'], client[0]['span'])

    def test_rpc_on_a_new_connection_round_trip(self):
        self.serve_basic()

        async def caller():
            self.log.append(await self.a.rpc('b', 'double', {'x': 3}, 0.5, connect_timeout=0.3))
        self.env.go(self.a, caller())
        self.env.run(0.3)
        self.assertEqual(self.log, [{'x': 6, 'from': 'a'}])
