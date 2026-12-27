"""The querier as a worker of query-schedulers (Mimir 3.2.7 `pkg/querier/worker`).

A querier given schedulers holds `-querier.max-concurrent` (8) worker streams, divided over the
schedulers with at least 4 each; each stream runs one request at a time, sends the result to the
frontend that asked, then acknowledges it to the scheduler. A Canceled end of the stream aborts the
request; any other end lets it finish. Streams reconnect with backoff (250 ms to 2 s), and a keepalive
ping (20 s, 10 s timeout) finds a scheduler whose host is gone.

Run: python3 -m unittest discover -s tests -p test_querier_worker.py
"""
import unittest

import model_path  # noqa: F401
from cairn.components.querier import Querier
from cairn.components.scheduler import Scheduler
from cairn.media.bucket import BucketServer
from cairn.media.kv import ConsensusServer
from cairn.rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import World
from cairn.series import HttpError

H = 3600 * 1000
OLD = {'tenant': 't1', 'matchers': {}, 'start': -48 * H, 'end': -46 * H}  # the store path only


class Env:
    def __init__(self, schedulers=('qs1',), **qparams):
        self.w = World(seed=1)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        BucketServer(self.w.node('s3'))
        self.w.run(until=12.0)
        self.s = {n: Scheduler(self.w.node(n)) for n in schedulers}
        self.fe = self.w.node('qf1')
        self.results = []  # (time, query_id, payload)
        self.status = {}

        async def query_result(caller, p):
            self.results.append((self.w.now(), p['query_id'], p))
            return {}
        self.fe.serve('query_result', query_result)
        for n in schedulers:
            async def loop(n=n):
                try:
                    await self.fe.rpc(n, 'frontend_loop', {'frontend': 'qf1'}, 10 ** 6)
                except (RpcError, RpcTimeout, RpcUnavailable):
                    pass
            self.fe.spawn(loop(), 'frontend-loop')
        self.q = Querier(self.w.node('q1'), 'consul', 's3', store_gateways=True, schedulers=list(schedulers), **qparams)
        self.w.run(until=13.0)

    def enqueue(self, at, query_id, scheduler='qs1', request=None):
        async def go():
            await self.fe.sleep(max(0.0, at - self.fe.monotonic()))
            out = await self.fe.rpc(scheduler, 'enqueue', {'frontend': 'qf1', 'query_id': query_id, 'tenant': 't1',
                                                           'component': 'store-gateway', 'request': request or OLD}, 5.0)
            self.status[query_id] = out['status']
        self.fe.spawn(go(), 'enqueue')

    def cancel(self, at, query_id, scheduler='qs1'):
        async def go():
            await self.fe.sleep(max(0.0, at - self.fe.monotonic()))
            await self.fe.rpc(scheduler, 'cancel', {'frontend': 'qf1', 'query_id': query_id}, 5.0)
        self.fe.spawn(go(), 'cancel')

    def slow_queries(self, seconds):
        """Replace the querier's query with one that takes `seconds` and records its concurrency."""
        self.running, self.peak, self.aborted = 0, 0, []
        rt = self.q.rt

        async def slow(caller, req):
            self.running += 1
            self.peak = max(self.peak, self.running)
            try:
                await rt.sleep(seconds)
            except Cancelled:
                self.aborted.append(self.w.now())
                raise
            finally:
                self.running -= 1
            return {'series': []}
        self.q.query = slow

    def workers(self, scheduler):
        c = self.s[scheduler].consumers.get('q1')
        return sum(c['slots']) if c else 0

    def run(self, until):
        self.w.run(until=until)


class QuerierWorkerTest(unittest.TestCase):
    def test_eight_workers_spread_over_two_schedulers(self):
        e = Env(('qs1', 'qs2'))
        self.assertEqual((e.workers('qs1'), e.workers('qs2')), (4, 4))

    def test_three_schedulers_raise_the_workers_to_four_each(self):
        e = Env(('qs1', 'qs2', 'qs3'))
        self.assertEqual([e.workers(n) for n in ('qs1', 'qs2', 'qs3')], [4, 4, 4])

    def test_a_dequeued_request_is_answered_to_its_frontend(self):
        e = Env()
        e.enqueue(20.0, 'a0')
        e.run(30.0)
        self.assertEqual([(qid, p['code'], p['result']) for _, qid, p in e.results], [('a0', 200, {'series': []})])

    def test_a_query_error_reaches_the_frontend_with_its_status(self):
        e = Env()

        async def limited(caller, req):
            raise HttpError(422, 'the query exceeded the maximum number of series')
        e.q.query = limited
        e.enqueue(20.0, 'a0')
        e.run(30.0)
        self.assertEqual([(p['code'], p['error']) for _, _, p in e.results],
                         [(422, '422 the query exceeded the maximum number of series')])

    def test_an_unexpected_failure_reaches_the_frontend_as_500(self):
        e = Env()
        e.enqueue(20.0, 'a0', request={'tenant': 't1', 'matchers': {}, 'start': 0, 'end': 'x'})
        e.run(30.0)
        self.assertEqual([p['code'] for _, _, p in e.results], [500])

    def test_the_result_is_retried_to_the_frontend_five_times(self):
        for failures, delivered in ((5, 1), (6, 0)):
            e = Env()
            calls = []

            async def flaky(caller, p):
                calls.append(e.w.now())
                if len(calls) <= failures:
                    raise RuntimeError('frontend busy')
                e.results.append((e.w.now(), p['query_id'], p))
                return {}
            e.fe.serve('query_result', flaky)
            e.enqueue(20.0, 'a0')
            e.run(30.0)
            self.assertEqual(len(e.results), delivered, failures)
            self.assertEqual(len(calls), min(failures + 1, 6), failures)

    def test_a_querier_runs_at_most_max_concurrent_requests_at_once(self):
        e = Env(('qs1', 'qs2'))
        e.slow_queries(10.0)
        for k in range(20):
            e.enqueue(20.0, 'a%d' % k, 'qs1' if k % 2 else 'qs2')
        e.run(100.0)
        self.assertEqual(e.peak, 8)
        self.assertEqual(len(e.results), 20)

    def test_a_cancel_from_the_scheduler_aborts_the_inflight_query_and_the_stream_reconnects(self):
        e = Env()
        e.slow_queries(60.0)
        e.enqueue(20.0, 'a0')
        e.cancel(25.0, 'a0')
        e.run(30.0)
        self.assertEqual(len(e.aborted), 1)
        self.assertLess(e.aborted[0], 25.0 + 0.01)
        self.assertEqual(e.workers('qs1'), 8)  # the cancelled stream is back
        self.assertEqual([qid for _, qid, _ in e.results], ['a0'])  # the frontend is still told

    def test_a_scheduler_crash_lets_the_inflight_query_finish_and_workers_reconnect_after_restart(self):
        e = Env()
        e.slow_queries(10.0)
        e.enqueue(20.0, 'a0')
        e.run(21.0)
        e.w.crash('qs1')

        async def main(rt):
            e.s['qs1'] = Scheduler(rt)
        e.w.restart('qs1', main)
        e.run(23.0)
        self.assertEqual(e.workers('qs1'), 7)  # the busy worker reconnects once its query is done
        e.run(35.0)
        self.assertEqual([qid for _, qid, _ in e.results], ['a0'])
        self.assertEqual(e.aborted, [])
        self.assertEqual(e.workers('qs1'), 8)

    def test_a_lost_scheduler_host_is_found_by_the_keepalive_ping(self):
        e = Env(('qs1', 'qs2'))
        e.run(100.0)
        e.w.crash('qs1', host=True)
        before = e.q.stats['scheduler_reconnects']
        e.run(100.0 + 9.0)
        self.assertEqual(e.q.stats['scheduler_reconnects'], before)
        e.run(100.0 + 31.0)
        self.assertGreater(e.q.stats['scheduler_reconnects'], before)

    def test_a_stopping_querier_tells_the_schedulers_and_takes_no_new_work(self):
        e = Env(('qs1', 'qs2'))
        e.q.rt.spawn(e.q.stop(), 'stop')
        e.run(14.0)
        e.enqueue(20.0, 'a0', 'qs1')
        e.run(30.0)
        self.assertEqual(e.results, [])
        self.assertEqual((e.workers('qs1'), e.workers('qs2')), (0, 0))


if __name__ == '__main__':
    unittest.main()
