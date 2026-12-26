"""The query-scheduler (Mimir 3.2.7 `pkg/scheduler`, `pkg/queue`): one queue, per-tenant sub-queues under a
query-component level, workers that pull, and the forwarding of each request to a querier worker.

A fake frontend and fake queriers drive the real scheduler over RPC: the frontend holds its loop open and
enqueues; each querier worker holds `querier_loop` open and serves `process` for the jobs it is given.

Run: python3 -m unittest discover -s tests -p test_scheduler.py
"""
import unittest

import model_path  # noqa: F401
from fixed_limits import FixedLimits
from tally.components.scheduler import Request, Scheduler
from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable
from tally.rt.sim import World

LAT = 0.001


class Env:
    def __init__(self, **params):
        self.w = World(seed=1)
        self.w.net.latency(lambda rng, src, dst: LAT)
        self.s = Scheduler(self.w.node('qs1'), **params)
        self.fe = self.w.node('qf1')
        self.results = []  # (time, query_id, payload)
        self.processed = []  # (time, querier, worker, tenant, query_id)
        self.hold = {}  # querier -> True before it starts, then its event that releases its jobs
        self.loops = {}  # (querier, worker) -> outcome of its querier_loop call
        self.status = {}  # query_id -> enqueue status

        async def query_result(caller, p):
            self.results.append((self.w.now(), p['query_id'], p))
            return {}
        self.fe.serve('query_result', query_result)

        async def frontend_loop():
            try:
                await self.fe.rpc('qs1', 'frontend_loop', {'frontend': 'qf1'}, 10 ** 6)
            except (RpcError, RpcTimeout, RpcUnavailable):
                pass
        self.fe.spawn(frontend_loop(), 'frontend-loop')

    def querier(self, name, workers):
        rt = self.w.node(name)
        if self.hold.get(name) is True:
            self.hold[name] = rt.event()  # an event belongs to one node: the querier's own

        async def process(caller, p):
            job = p['job']
            self.processed.append((self.w.now(), name, p['worker'], job['tenant'], job['query_id']))
            if name in self.hold:
                await self.hold[name].wait()
            return {}
        rt.serve('process', process)
        for i in range(workers):
            async def loop(i=i):
                try:
                    out = await rt.rpc('qs1', 'querier_loop', {'querier': name}, 10 ** 6)
                    self.loops[(name, i)] = ('ok', out)
                except (RpcError, RpcTimeout, RpcUnavailable) as e:
                    self.loops[(name, i)] = (type(e).__name__, str(e))
            rt.spawn(loop(), 'worker')
        return rt

    def enqueue(self, at, query_id, tenant, component='store-gateway'):
        async def go():
            await self.fe.sleep(max(0.0, at - self.fe.monotonic()))
            out = await self.fe.rpc('qs1', 'enqueue', {'frontend': 'qf1', 'query_id': query_id, 'tenant': tenant,
                                                       'component': component, 'request': {'q': query_id}}, 5.0)
            self.status[query_id] = out['status']
        self.fe.spawn(go(), 'enqueue')

    def cancel(self, at, query_id):
        async def go():
            await self.fe.sleep(max(0.0, at - self.fe.monotonic()))
            await self.fe.rpc('qs1', 'cancel', {'frontend': 'qf1', 'query_id': query_id}, 5.0)
        self.fe.spawn(go(), 'cancel')

    def run(self, until):
        self.w.run(until=until)

    def order(self):
        return [q for _, _, _, _, q in self.processed]


class SchedulerTest(unittest.TestCase):
    def test_workers_take_tenants_in_rotation_not_in_arrival_order(self):
        e = Env()
        for k in range(20):
            e.enqueue(1.0 + k * 0.01, 'a%d' % k, 'A')
        e.enqueue(1.5, 'b0', 'B')
        e.enqueue(1.6, 'c0', 'C')
        e.run(2.0)
        e.querier('q1', 1)
        e.run(3.0)
        self.assertEqual(e.order()[:5], ['a0', 'b0', 'c0', 'a1', 'a2'])
        self.assertEqual(len(e.processed), 22)

    def test_the_hundred_and_first_outstanding_request_of_a_tenant_is_rejected_and_others_are_not(self):
        e = Env()
        for k in range(101):
            e.enqueue(1.0, 'a%d' % k, 'A')
        e.enqueue(2.0, 'b0', 'B')
        e.run(3.0)
        statuses = [e.status['a%d' % k] for k in range(101)]
        self.assertEqual(statuses.count('OK'), 100)
        self.assertEqual(statuses.count('TOO_MANY_REQUESTS_PER_TENANT'), 1)
        self.assertEqual(e.status['b0'], 'OK')
        discarded = [m for m in e.w.recorder.metrics if m[2] == 'cortex_query_scheduler_discarded_requests_total']
        self.assertEqual([(m[3], m[4]) for m in discarded], [({'user': 'A'}, 1)])

    def test_dispatched_requests_do_not_count_toward_the_outstanding_limit(self):
        e = Env()
        e.hold['q1'] = True  # jobs stay in the querier
        e.querier('q1', 4)
        for k in range(104):
            e.enqueue(1.0, 'a%d' % k, 'A')
        e.run(3.0)
        self.assertEqual(len(e.processed), 4)
        self.assertEqual(sum(1 for s in e.status.values() if s == 'OK'), 104)

    def test_a_waiting_worker_is_answered_as_soon_as_an_item_arrives(self):
        e = Env()
        e.querier('q1', 1)
        e.enqueue(5.0, 'a0', 'A')
        e.run(6.0)
        self.assertEqual(len(e.processed), 1)
        self.assertAlmostEqual(e.processed[0][0], 5.0 + 2 * LAT, places=6)

    def test_a_cancelled_request_is_skipped_and_its_tenant_keeps_the_turn(self):
        e = Env()
        e.enqueue(1.0, 'a0', 'A')
        e.enqueue(1.1, 'a1', 'A')
        e.enqueue(1.2, 'b0', 'B')
        e.cancel(1.5, 'a0')
        e.run(2.0)
        e.querier('q1', 1)
        e.run(3.0)
        self.assertEqual(e.order(), ['a1', 'b0'])
        cancelled = [m for m in e.w.recorder.metrics if m[2] == 'cortex_query_scheduler_cancelled_requests_total']
        self.assertEqual(cancelled, [])  # a request cancelled while queued is dropped, not counted

    def test_worker_ids_prefer_their_query_component_and_fall_back_when_it_empties(self):
        e = Env()
        for k, comp in enumerate(('ingester', 'ingester', 'store-gateway', 'store-gateway')):
            e.enqueue(1.0 + k * 0.01, '%s%d' % (comp[0], k), 'A', comp)
        e.run(2.0)
        e.hold['q1'] = True
        e.querier('q1', 2)
        e.run(3.0)
        first = {w: q for _, _, w, _, q in e.processed}
        self.assertEqual(first, {0: 'i0', 1: 's2'})  # worker 0 -> nodeOrder[0], worker 1 -> nodeOrder[1]
        e.hold['q1'].set()
        e.run(4.0)
        by_worker = {}
        for _, _, w, _, q in e.processed:
            by_worker.setdefault(w, []).append(q)
        self.assertEqual(by_worker, {0: ['i0', 'i1'], 1: ['s2', 's3']})
        e.enqueue(5.0, 's4', 'A', 'store-gateway')
        e.enqueue(5.0, 's5', 'A', 'store-gateway')
        e.run(6.0)
        self.assertEqual(sorted(q for _, _, _, _, q in e.processed[4:]), ['s4', 's5'])  # no ingester queue left

    def test_a_crashed_queriers_idle_workers_are_unregistered_before_any_dispatch(self):
        e = Env()
        q1 = e.querier('q1', 4)
        e.querier('q2', 4)
        e.run(1.0)
        e.w.crash('q1')
        e.run(1.1)
        for k in range(8):
            e.enqueue(2.0, 'a%d' % k, 'A')
        e.run(3.0)
        self.assertEqual({who for _, who, _, _, _ in e.processed}, {'q2'})
        self.assertEqual(e.results, [])
        self.assertFalse(q1.alive)

    def test_a_querier_process_crash_mid_request_fails_it_back_to_the_frontend(self):
        e = Env()
        e.hold['q1'] = True
        e.querier('q1', 1)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        e.w.crash('q1')
        e.run(2.1)
        self.assertEqual(len(e.results), 1)
        t, qid, payload = e.results[0]
        self.assertEqual(qid, 'a0')
        self.assertEqual(payload['code'], 500)
        self.assertIn('querier disconnected ungracefully', payload['error'])
        self.assertLess(t, 2.0 + 5 * LAT)

    def test_a_lost_querier_host_holds_its_request_until_the_server_keepalive(self):
        e = Env()
        e.hold['q1'] = True
        e.querier('q1', 1)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        e.w.crash('q1', host=True)
        e.run(7000.0)
        self.assertEqual(e.results, [])  # nothing tells the scheduler for two hours
        e.run(7300.0)
        self.assertEqual([(qid, p['code']) for _, qid, p in e.results], [('a0', 500)])
        self.assertGreaterEqual(e.results[0][0], 1.0 + 7200 + 20)

    def test_a_frontend_cancel_during_processing_ends_the_workers_stream_with_canceled(self):
        e = Env()
        e.hold['q1'] = True
        e.querier('q1', 1)
        e.enqueue(1.0, 'a0', 'A')
        e.cancel(2.0, 'a0')
        e.run(3.0)
        self.assertEqual(e.loops[('q1', 0)][0], 'RpcError')
        self.assertIn('Canceled', e.loops[('q1', 0)][1])
        cancelled = [m for m in e.w.recorder.metrics if m[2] == 'cortex_query_scheduler_cancelled_requests_total']
        self.assertEqual(len(cancelled), 1)

    def test_a_frontend_that_disconnects_cancels_its_queued_requests(self):
        e = Env()
        e.enqueue(1.0, 'a0', 'A')
        e.enqueue(1.0, 'a1', 'A')
        e.run(2.0)
        e.w.crash('qf1')
        e.run(2.1)
        e.querier('q1', 1)
        e.run(3.0)
        self.assertEqual(e.processed, [])

    def test_a_shutting_down_querier_gets_no_new_work(self):
        e = Env()
        q1 = e.querier('q1', 2)
        e.querier('q2', 2)
        e.run(1.0)

        async def notify():
            await q1.rpc('qs1', 'querier_shutdown', {'querier': 'q1'}, 5.0)
        q1.spawn(notify(), 'notify')
        e.run(1.1)
        for k in range(4):
            e.enqueue(2.0, 'a%d' % k, 'A')
        e.run(3.0)
        self.assertEqual({who for _, who, _, _, _ in e.processed}, {'q2'})
        self.assertEqual({k: v[0] for k, v in e.loops.items() if k[0] == 'q1'}, {('q1', 0): 'RpcError', ('q1', 1): 'RpcError'})

    def test_a_scheduler_crash_loses_its_queue_and_resets_its_workers(self):
        e = Env()
        e.hold['q1'] = True
        e.querier('q1', 1)
        e.enqueue(1.0, 'a0', 'A')
        e.enqueue(1.0, 'a1', 'A')
        e.run(2.0)

        async def main(rt):
            e.s = Scheduler(rt)
        e.w.crash('qs1')
        e.run(2.1)
        self.assertEqual(e.loops[('q1', 0)][0], 'RpcUnavailable')
        e.w.restart('qs1', main)
        e.run(2.2)
        self.assertEqual(e.s.queued(), 0)



class TreeTest(unittest.TestCase):
    """The queue's bookkeeping, as Mimir's own tree tests pin it (`pkg/queue/tree`)."""

    def setUp(self):
        self.s = Scheduler(World(seed=1).node('qs1'))

    def put(self, tenant, component='store-gateway', qid='x'):
        self.s._enqueue_back(Request('qf1', qid, tenant, component, {}, 0.0))

    def take(self, worker, last):
        req, index = self.s._dequeue(worker, last)
        return req.tenant, req.component, index

    def test_a_new_component_is_inserted_where_the_last_dequeue_looked(self):
        self.put('A', 'ingester')
        self.put('A', 'store-gateway')
        self.put('A', 'store-gateway')
        self.assertEqual(self.take(1, -1)[1], 'store-gateway')  # worker 1 looked at index 1
        self.put('A', 'ingester-and-store-gateway')
        self.assertEqual(self.s.order, ['ingester', 'ingester-and-store-gateway', 'store-gateway'])
        self.assertEqual(self.take(1, -1)[1], 'ingester-and-store-gateway')

    def test_a_new_tenant_takes_the_first_free_slot_and_trailing_free_slots_are_trimmed(self):
        for t in ('A', 'A', 'B', 'C'):
            self.put(t)
        self.assertEqual(self.take(0, -1)[0], 'A')
        self.assertEqual(self.take(0, 0)[0], 'B')
        self.assertEqual(self.s.tenants, ['A', '', 'C'])
        self.put('D')
        self.assertEqual(self.s.tenants, ['A', 'D', 'C'])
        self.assertEqual(self.take(0, 1)[0], 'C')
        self.assertEqual(self.s.tenants, ['A', 'D'])

    def test_a_reconnecting_worker_takes_the_lowest_free_id(self):
        self.assertEqual([self.s._register('q1') for _ in range(3)], [0, 1, 2])
        self.s._unregister('q1', 1)
        self.assertEqual(self.s._register('q1'), 1)
        self.s._unregister('q1', 2)
        self.s._unregister('q1', 1)
        self.assertEqual(self.s.consumers['q1']['slots'], [True])



class TenantQueriersTest(unittest.TestCase):
    """Shuffle sharding of the queriers (pkg/queue/tenant_consumer_shards.go): a tenant with a positive
    max_queriers_per_tenant below the number of queriers is served by that many, drawn from the sorted querier
    names by a generator seeded with the tenant's name."""

    def env(self, queriers=6, a=2, workers=1, **params):
        self.limits = FixedLimits({'max_queriers_per_tenant': 0}, A={'max_queriers_per_tenant': a})
        e = Env(overrides=self.limits, **params)
        for i in range(queriers):
            e.querier('q%d' % i, workers)
        e.run(1.0)
        return e

    def served(self, e, tenant, since=0.0):
        return {q for at, q, _, t, _ in e.processed if t == tenant and at >= since}

    def test_a_tenant_is_served_only_by_its_queriers(self):
        e = self.env()
        for k in range(40):
            e.enqueue(1.0 + k * 0.1, 'a%d' % k, 'A')
            e.enqueue(1.0 + k * 0.1, 'b%d' % k, 'B')
            e.enqueue(10.0 + k * 0.1, 'c%d' % k, 'B')  # alone: beside A, whose two are always the freshest, B gets the rest
        e.run(20.0)
        self.assertEqual(len(e.processed), 120)
        self.assertEqual(len(e.s.queriers('A')), 2)
        self.assertEqual(self.served(e, 'A'), set(e.s.queriers('A')))
        self.assertIsNone(e.s.queriers('B'))
        self.assertEqual(len(self.served(e, 'B')), 6)

    def test_two_schedulers_draw_the_same_queriers(self):
        drawn = []
        for order in (range(6), reversed(range(6))):
            e = Env(overrides=FixedLimits({'max_queriers_per_tenant': 3}))
            for i in order:
                e.querier('q%d' % i, 1)
                e.run(e.w.now() + 1.0)
            for t in 'ABCDEFGH':
                e.enqueue(10.0, t, t)
            e.run(11.0)
            drawn.append({t: e.s.queriers(t) for t in 'ABCDEFGH'})
        self.assertEqual(drawn[0], drawn[1])
        self.assertEqual({len(q) for q in drawn[0].values()}, {3})
        self.assertGreater(len({tuple(q) for q in drawn[0].values()}), 3)

    def test_a_limit_at_or_above_the_number_of_queriers_is_all_of_them(self):
        e = self.env(queriers=2)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        self.assertIsNone(e.s.queriers('A'))

    def test_the_tenants_queriers_are_drawn_again_when_one_disconnects(self):
        e = self.env()
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        first = e.s.queriers('A')
        for q in first:  # both of A's queriers are busy, and its next query waits while four others are idle
            e.hold[q] = e.w.nodes[q].event()
        for k in (1, 2, 3):
            e.enqueue(2.0, 'a%d' % k, 'A')
        e.run(3.0)
        self.assertEqual(e.s.queued('A'), 1)
        e.w.crash(first[0])
        e.run(4.0)
        now = e.s.queriers('A')
        self.assertEqual(len(now), 2)
        self.assertNotIn(first[0], now)
        self.assertTrue(set(now) - set(first))
        self.assertEqual(e.s.queued('A'), 0)  # the new draw hands it out at once
        self.assertEqual(self.served(e, 'A', since=3.0) - set(now), set())

    def test_forget_delay_keeps_a_crashed_querier_in_the_shard(self):
        e = self.env(querier_forget_delay=30.0)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        first = e.s.queriers('A')
        e.w.crash(first[0])
        e.enqueue(10.0, 'a1', 'A')
        e.run(11.0)
        self.assertEqual(e.s.queriers('A'), first)
        self.assertEqual(self.served(e, 'A', since=9.0), {first[1]})  # the tenant runs on one querier meanwhile
        e.run(39.0)  # forgotten at a check every 5 s, once disconnected for longer than the delay
        e.enqueue(39.0, 'a2', 'A')
        e.run(40.0)
        self.assertNotIn(first[0], e.s.queriers('A'))
        self.assertEqual(len(e.s.queriers('A')), 2)

    def test_a_querier_that_says_it_is_shutting_down_is_forgotten_at_once(self):
        e = self.env(querier_forget_delay=30.0)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        first = e.s.queriers('A')

        async def leave():
            await e.fe.rpc('qs1', 'querier_shutdown', {'querier': first[0]}, 5.0)
        e.fe.spawn(leave(), 'leave')
        e.run(2.5)
        e.w.crash(first[0])
        e.enqueue(3.0, 'a1', 'A')
        e.run(4.0)
        self.assertNotIn(first[0], e.s.queriers('A'))

    def test_waiting_queries_are_handed_out_when_their_lost_queriers_are_forgotten(self):
        e = self.env(querier_forget_delay=30.0)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        for q in e.s.queriers('A'):
            e.w.crash(q)
        e.enqueue(10.0, 'a1', 'A')
        e.run(31.0)
        self.assertEqual(e.s.queued('A'), 1)  # its whole shard is gone and four others are idle
        e.run(37.0 + 5.0)
        self.assertEqual(e.s.queued('A'), 0)
        self.assertEqual([i for *_, i in e.processed], ['a0', 'a1'])

    def test_a_shutdown_notice_from_a_querier_already_gone_ends_its_delay(self):
        e = self.env(querier_forget_delay=30.0)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        first = e.s.queriers('A')
        e.w.crash(first[0])

        async def leave():
            await e.fe.rpc('qs1', 'querier_shutdown', {'querier': first[0]}, 5.0)
        e.run(3.0)
        self.assertIn(first[0], e.s.consumers)
        e.fe.spawn(leave(), 'leave')
        e.run(4.0)
        self.assertNotIn(first[0], e.s.consumers)

    def test_a_querier_that_comes_back_within_the_delay_keeps_its_place(self):
        e = self.env(querier_forget_delay=30.0)
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        first = e.s.queriers('A')
        e.w.crash(first[0])
        e.run(20.0)
        e.s._register(first[0])
        e.run(60.0)
        e.enqueue(60.0, 'a1', 'A')
        e.run(61.0)
        self.assertEqual(e.s.queriers('A'), first)

    def test_a_changed_limit_is_taken_at_the_tenants_next_query(self):
        e = self.env()
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        self.limits.tenants['A']['max_queriers_per_tenant'] = 4
        e.run(5.0)
        self.assertEqual(len(e.s.queriers('A')), 2)
        e.enqueue(5.0, 'a1', 'A')
        e.run(6.0)
        self.assertEqual(len(e.s.queriers('A')), 4)

    def test_a_limit_taken_off_while_nothing_is_queued_leaves_the_old_draw_in_force(self):
        # As the source is written: the tenant's entry is dropped when its queue empties and made again with limit 0,
        # so a new limit of 0 looks unchanged and the querier set of the old limit is not cleared.
        e = self.env()
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        first = e.s.queriers('A')
        self.limits.tenants['A']['max_queriers_per_tenant'] = 0
        for k in range(12):
            e.enqueue(3.0 + k * 0.1, 'x%d' % k, 'A')
        e.run(6.0)
        self.assertEqual(e.s.queriers('A'), first)
        self.assertEqual(self.served(e, 'A', since=2.5), set(first))

    def test_queries_wait_for_queriers_that_are_gone_when_the_old_draw_outlives_them(self):
        e = self.env()
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        self.limits.tenants['A']['max_queriers_per_tenant'] = 0
        for q in e.s.queriers('A'):  # replaced, as a rollout does, while the tenant has nothing queued
            e.w.crash(q)
        e.querier('q8', 1)
        e.enqueue(10.0, 'a1', 'A')
        e.run(100.0)
        self.assertEqual(e.s.queued('A'), 1)  # five idle queriers, and none may take it
        e.querier('q9', 1)  # the next querier to come or go draws again, with limit 0: all
        e.run(101.0)
        self.assertEqual((e.s.queued('A'), e.s.queriers('A')), (0, None))

    def test_a_limit_taken_off_while_queries_wait_is_cleared(self):
        e = self.env()
        e.enqueue(1.0, 'a0', 'A')
        e.run(2.0)
        for q in e.s.queriers('A'):
            e.hold[q] = e.w.nodes[q].event()
        for k in (1, 2, 3):
            e.enqueue(2.0, 'a%d' % k, 'A')
        e.run(3.0)
        self.limits.tenants['A']['max_queriers_per_tenant'] = 0
        e.enqueue(3.0, 'a4', 'A')
        e.run(4.0)
        self.assertIsNone(e.s.queriers('A'))
        self.assertEqual(e.s.queued(), 0)

    def test_a_worker_whose_component_holds_only_other_tenants_queries_takes_nothing(self):
        # the worker's id picks the component; the tree does not go on to the next one when it may serve no tenant there
        e = Env(overrides=FixedLimits({'max_queriers_per_tenant': 0}, A={'max_queriers_per_tenant': 1}))
        for name in ('q0', 'q1'):
            e.s._register(name)
        e.enqueue(1.0, 'a0', 'A', component='ingester')
        e.enqueue(1.1, 'b0', 'B', component='store-gateway')
        e.run(2.0)
        other = ({'q0', 'q1'} - set(e.s.queriers('A'))).pop()
        self.assertIsNone(e.s._dequeue(0, -1, other))
        self.assertEqual(e.s._dequeue(1, -1, other)[0].query_id, 'b0')


if __name__ == '__main__':
    unittest.main()
