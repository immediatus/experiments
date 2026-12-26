"""The query-frontend (Mimir 3.2.7 `pkg/frontend`): split by day, results cache, retries, scheduler workers.

The frontend and the fake querier run on clocks fixed at a 2023 epoch, so day boundaries are real UTC
midnights. The fake querier answers a split with one series sampled every 15 s, up to its own clock.

Run: python3 -m unittest discover -s tests -p test_frontend.py
"""
import unittest

import model_path  # noqa: F401
from tally.components.frontend import Frontend
from tally.components.scheduler import Scheduler
from tally.media.cache import CacheServer
from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable
from tally.rt.sim import World
from tally.series import http_status

EPOCH = 1_700_000_000.0  # 2023-11-14 22:13:20 UTC
DAY, HOUR, MIN = 86_400_000, 3_600_000, 60_000
SCRAPE = 15_000
LABELS = {'__name__': 'up'}


def samples(start, end):
    first = -(-start // SCRAPE) * SCRAPE
    return list(range(first, end + 1, SCRAPE))


class Env:
    def __init__(self, schedulers=('qs1',), streams=8, cache=True, sched_params=None, **params):
        self.w = World(seed=1)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        for n in ('qf1', 'q1', 'client'):
            self.w.set_clock(n, EPOCH, 0.0)
        self.s = {n: Scheduler(self.w.node(n), **(sched_params or {})) for n in schedulers}
        if cache:
            CacheServer(self.w.node('rc1'), memory=64 * 1024 * 1024)
        self.f = Frontend(self.w.node('qf1'), list(schedulers), results_cache=['rc1'] if cache else None, **params)
        self.jobs = []        # (start, end) of every job a querier ran
        self.running = 0
        self.peak = 0
        self.fail = []        # codes to answer with, one per job, before answering normally
        self.hold = 0.0       # seconds a job takes
        self.q = self.w.node('q1')
        self.q.serve('process', self._process)
        for n in schedulers:
            for k in range(streams):
                self.q.spawn(self._stream(n, k), 'fake-querier.stream')
        self.c = self.w.node('client')
        self.answers = {}
        self.w.run(until=1.0)

    async def _stream(self, scheduler, k):
        while True:
            try:
                await self.q.rpc(scheduler, 'querier_loop', {'querier': 'q1', 'stream': 'q1/%s/%d' % (scheduler, k)}, 10 ** 9)
            except (RpcError, RpcTimeout, RpcUnavailable):
                await self.q.sleep(0.25)

    async def _process(self, caller, p):
        job = p['job']
        req = job['request']
        self.jobs.append((req['start'], req['end']))
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            if self.hold:
                await self.q.sleep(self.hold)
        finally:
            self.running -= 1
        now_ms = int(self.q.wall() * 1000)
        if self.fail:
            out = {'query_id': job['query_id'], 'code': self.fail.pop(0), 'error': 'injected'}
        else:
            ts = samples(req['start'], min(req['end'], now_ms))
            out = {'query_id': job['query_id'], 'code': 200, 'result': {'series': [[LABELS, 1, ts]] if ts else []}}
        await self.q.rpc(job['frontend'], 'query_result', out, 5.0)
        return {}

    def now_ms(self):
        return int(self.c.wall() * 1000)

    def query(self, name, start, end, at=None, timeout=300.0, tenant='t1'):
        async def go():
            if at is not None:
                await self.c.sleep(max(0.0, at - self.c.monotonic()))
            req = {'tenant': tenant, 'matchers': {}, 'start': start, 'end': end}
            try:
                self.answers[name] = await self.c.rpc('qf1', 'query', req, timeout)
            except RpcError as e:
                self.answers[name] = http_status(e) or str(e)
            except (RpcTimeout, RpcUnavailable) as e:
                self.answers[name] = type(e).__name__
        self.c.spawn(go(), 'client.query')

    def run(self, until):
        self.w.run(until=until)


def midnight(ms):
    return ms // DAY * DAY


class FrontendTest(unittest.TestCase):
    def test_a_three_day_query_becomes_three_day_aligned_splits(self):
        e = Env()
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d + 3 * HOUR, d + 3 * DAY - 1)
        e.run(10.0)
        self.assertEqual(sorted(e.jobs), [(d + 3 * HOUR, d + DAY - 1), (d + DAY, d + 2 * DAY - 1),
                                          (d + 2 * DAY, d + 3 * DAY - 1)])
        self.assertEqual(e.answers['a']['series'], [[LABELS, 1, samples(d + 3 * HOUR, d + 3 * DAY - 1)]])
        self.assertEqual(e.f.stats['splits'], 3)

    def test_a_query_ending_on_a_midnight_keeps_its_last_millisecond_in_the_last_split(self):
        e = Env()
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d, d + DAY)
        e.run(10.0)
        self.assertEqual(e.jobs, [(d, d + DAY)])

    def test_at_most_fourteen_splits_of_one_query_are_in_flight(self):
        e = Env(streams=32)
        e.hold = 5.0
        d = midnight(e.now_ms()) - 30 * DAY
        e.query('a', d, d + 20 * DAY - 1)
        e.run(60.0)
        self.assertEqual(e.peak, 14)
        self.assertEqual(len(e.jobs), 20)
        self.assertEqual(len(e.answers['a']['series'][0][2]), 20 * DAY // SCRAPE)

    def test_a_repeated_query_is_answered_from_the_cache_without_reaching_a_querier(self):
        e = Env()
        d = midnight(e.now_ms()) - 3 * DAY
        e.query('a', d, d + 2 * DAY - 1)
        e.query('b', d, d + 2 * DAY - 1, at=5.0)
        e.run(10.0)
        self.assertEqual(len(e.jobs), 2)
        self.assertEqual(e.answers['a'], e.answers['b'])
        self.assertEqual((e.f.stats['cache_hits'], e.f.stats['cache_misses']), (2, 2))

    def test_the_last_ten_minutes_are_never_cached(self):
        e = Env()
        t1 = e.now_ms()
        e.query('a', t1 - 2 * HOUR, t1)
        e.run(5.0)
        t2 = e.now_ms()
        e.query('b', t2 - 2 * HOUR + 4000, t2)
        e.run(10.0)
        first = sorted(j for j in e.jobs if j[1] == t1)
        second = [j for j in e.jobs if j[1] == t2]
        self.assertEqual(len(first), 1 if midnight(t1) <= t1 - 2 * HOUR else 2)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0][1], t2)
        self.assertAlmostEqual(second[0][0], t1 - 10 * MIN, delta=50)  # cut when the answer was stored
        self.assertEqual(e.answers['b']['series'][0][2], samples(t2 - 2 * HOUR + 4000, t2))

    def test_a_split_that_starts_inside_the_freshness_window_is_not_looked_up(self):
        e = Env()
        t1 = e.now_ms()
        e.query('a', t1 - 5 * MIN, t1)
        e.query('b', t1 - 5 * MIN, t1, at=3.0)
        e.run(10.0)
        self.assertEqual(len(e.jobs), 2)
        self.assertEqual(e.f.stats['cache_misses'] + e.f.stats['cache_hits'], 0)

    def test_a_partial_cache_hit_fetches_only_the_missing_extent(self):
        e = Env()
        d = midnight(e.now_ms()) - 3 * DAY
        e.query('a', d + 2 * HOUR, d + 4 * HOUR)
        e.query('b', d + 1 * HOUR, d + 6 * HOUR, at=5.0)
        e.run(10.0)
        self.assertEqual(sorted(e.jobs[1:]), [(d + 1 * HOUR, d + 2 * HOUR), (d + 4 * HOUR, d + 6 * HOUR)])
        self.assertEqual(e.answers['b']['series'], [[LABELS, 1, samples(d + HOUR, d + 6 * HOUR)]])

    def test_an_extent_shorter_than_five_minutes_is_not_used_for_a_longer_split(self):
        e = Env()
        d = midnight(e.now_ms()) - 3 * DAY
        e.query('a', d + HOUR, d + HOUR + 4 * MIN)
        e.query('b', d, d + 2 * HOUR, at=5.0)
        e.run(10.0)
        self.assertEqual(e.jobs[1:], [(d, d + 2 * HOUR)])

    def test_an_extent_older_than_the_ttl_is_refetched_even_in_a_rewritten_entry(self):
        e = Env(results_cache_ttl=3.0)
        d = midnight(e.now_ms()) - 3 * DAY
        e.query('a', d + 2 * HOUR, d + 4 * HOUR)
        e.query('b', d + 2 * HOUR, d + 5 * HOUR, at=3.0)   # entry rewritten: one merged extent, oldest query time
        e.query('c', d + 2 * HOUR, d + 5 * HOUR, at=4.5)   # the entry lives, its extent is past the TTL
        e.run(10.0)
        self.assertEqual(e.jobs, [(d + 2 * HOUR, d + 4 * HOUR), (d + 4 * HOUR, d + 5 * HOUR),
                                  (d + 2 * HOUR, d + 5 * HOUR)])
        self.assertEqual(e.f.stats['cache_hits'], 2)

    def test_a_query_across_the_thirteen_hour_boundary_returns_every_sample_once(self):
        e = Env()
        t = e.now_ms()
        e.query('a', t - 30 * HOUR, t)
        e.run(10.0)
        got = e.answers['a']['series'][0][2]
        self.assertEqual(got, samples(t - 30 * HOUR, t))
        self.assertEqual(len(got), len(set(got)))

    def test_a_5xx_is_retried_up_to_five_attempts(self):
        for failures, answer in ((4, 'ok'), (5, 500)):
            e = Env()
            e.fail = [500] * failures
            d = midnight(e.now_ms()) - 3 * DAY
            e.query('a', d, d + HOUR)
            e.run(10.0)
            self.assertEqual(len(e.jobs), 5, failures)
            self.assertEqual('ok' if isinstance(e.answers['a'], dict) else e.answers['a'], answer, failures)
            self.assertEqual(e.f.stats['retries'], 4, failures)
            observed = [m[4] for m in e.w.recorder.metrics if m[2] == 'cortex_query_frontend_retries']
            self.assertEqual(observed, [failures], failures)  # the ending attempt, or the limit when exhausted

    def test_a_malformed_answer_fails_the_query_at_once(self):
        e = Env()
        d = midnight(e.now_ms()) - 3 * DAY

        async def malformed(caller, p):
            e.jobs.append(p['job']['request']['start'])
            await e.q.rpc(p['job']['frontend'], 'query_result', {'query_id': p['job']['query_id'], 'code': 200}, 5.0)
            return {}
        e.q.serve('process', malformed)
        e.query('a', d, d + HOUR, timeout=100.0)
        e.run(5.0)
        self.assertEqual(e.answers.get('a'), 500)

    def test_a_4xx_from_a_querier_is_not_retried(self):
        e = Env()
        e.fail = [422]
        d = midnight(e.now_ms()) - 3 * DAY
        e.query('a', d, d + HOUR)
        e.run(10.0)
        self.assertEqual((len(e.jobs), e.answers['a']), (1, 422))

    def test_a_429_from_the_scheduler_is_not_retried(self):
        e = Env(streams=0, sched_params={'max_outstanding_requests_per_tenant': 1})
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d, d + 2 * DAY - 1)
        e.run(10.0)
        self.assertEqual(e.answers['a'], 429)
        self.assertEqual(e.s['qs1'].stats['rejected'], 1)
        self.assertEqual(e.f.stats['rejected'], 1)
        self.assertEqual(e.s['qs1'].pending, {})  # the other split is cancelled with the query

    def test_requests_are_annotated_with_the_query_component_their_range_needs(self):
        e = Env(streams=0)
        t = e.now_ms()
        e.query('recent', t - HOUR, t)
        e.query('old', t - 40 * HOUR, t - 38 * HOUR)
        e.query('both', t - 12 * HOUR - 30 * MIN, t - 12 * HOUR - 10 * MIN)
        e.run(5.0)
        got = {r.request['start']: r.component for r in e.s['qs1'].pending.values()}
        self.assertEqual(got, {t - HOUR: 'ingester', t - 40 * HOUR: 'store-gateway',
                               t - 12 * HOUR - 30 * MIN: 'ingester-and-store-gateway'})

    def test_a_cache_outage_degrades_to_uncached_queries(self):
        e = Env()
        e.w.crash('rc1')
        d = midnight(e.now_ms()) - 3 * DAY
        e.query('a', d, d + 2 * DAY - 1, at=2.0)
        e.query('b', d, d + 2 * DAY - 1, at=5.0)
        e.run(10.0)
        self.assertEqual(len(e.jobs), 4)
        self.assertEqual(e.answers['a'], e.answers['b'])
        self.assertEqual(len(e.answers['a']['series'][0][2]), 2 * DAY // SCRAPE)

    def test_a_caller_that_gives_up_cancels_its_queued_splits(self):
        e = Env(streams=0)
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d, d + 3 * DAY - 1, timeout=2.0)
        e.run(2.9)
        self.assertEqual(len(e.s['qs1'].pending), 3)
        e.run(3.5)
        self.assertEqual(e.s['qs1'].queued(), 3)  # cancelled items stay queued until a worker skips them
        self.assertEqual(e.s['qs1'].pending, {})
        self.assertEqual(e.answers['a'], 'RpcTimeout')

    def test_idle_workers_take_requests_in_the_order_they_became_idle(self):
        e = Env(schedulers=('qs1', 'qs2'))
        d = midnight(e.now_ms()) - 15 * DAY
        for k in range(10):  # one at a time: each worker is used once before any is used twice
            e.query(k, d + k * HOUR, d + k * HOUR + MIN, at=2.0 + k)
        e.run(13.0)
        self.assertEqual([e.s[n].stats['enqueued'] for n in ('qs1', 'qs2')], [5, 5])

    def test_an_enqueue_on_a_lost_scheduler_host_fails_over_after_the_keepalive_window(self):
        e = Env(schedulers=('qs1', 'qs2'))
        e.w.crash('qs1', host=True)
        d = midnight(e.now_ms()) - 15 * DAY
        e.query('a', d, d + 10 * DAY - 1, at=2.0)
        e.run(31.0)
        self.assertNotIn('a', e.answers)  # splits handed to qs1's workers wait out 20 s + 10 s
        e.run(33.0)
        self.assertEqual(len(e.answers['a']['series'][0][2]), 10 * DAY // SCRAPE)
        self.assertGreater(e.f.stats['enqueue_failures'], 0)
        self.assertEqual(e.f.stats['retries'], 0)  # absorbed by the enqueue attempts, below the retry middleware

    def test_a_crashed_scheduler_is_avoided_after_its_loops_fail(self):
        e = Env(schedulers=('qs1', 'qs2'))
        e.w.crash('qs1')
        d = midnight(e.now_ms()) - 15 * DAY
        e.query('a', d, d + 10 * DAY - 1, at=2.0)
        e.run(10.0)
        self.assertEqual(len(e.answers['a']['series'][0][2]), 10 * DAY // SCRAPE)
        self.assertEqual(e.s['qs2'].stats['enqueued'], 10)

    def test_a_lost_scheduler_host_is_dropped_by_the_keepalive(self):
        e = Env(schedulers=('qs1', 'qs2'))
        e.w.crash('qs1', host=True)
        d = midnight(e.now_ms()) - 15 * DAY
        e.query('a', d, d + 10 * DAY - 1, at=40.0)
        e.run(41.0)
        self.assertEqual(len(e.answers['a']['series'][0][2]), 10 * DAY // SCRAPE)

    def test_a_scheduler_host_lost_after_enqueue_leaves_the_query_to_its_callers_timeout(self):
        e = Env(streams=0)
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d, d + HOUR, timeout=100.0)
        e.run(2.0)
        e.w.crash('qs1', host=True)
        e.run(99.0)
        self.assertNotIn('a', e.answers)
        e.run(102.0)
        self.assertEqual(e.answers['a'], 'RpcTimeout')


    def test_an_answer_ready_after_the_write_timeout_reaches_its_caller_as_a_closed_connection(self):
        """Source: -server.http-write-timeout is 2m in Mimir; under HTTP/1.1 it is a socket write deadline
        set when the request is read, so the handler runs on and its late write fails."""
        e = Env()
        e.hold = 130.0
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d, d + HOUR, timeout=300.0)
        e.run(125.0)
        self.assertNotIn('a', e.answers)
        self.assertEqual(len(e.jobs), 1)
        e.run(135.0)
        self.assertEqual(e.answers['a'], 'RpcUnavailable')

    def test_a_late_error_answer_also_reaches_its_caller_as_a_closed_connection(self):
        e = Env()
        e.hold = 130.0
        e.fail = [422]
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d, d + HOUR, timeout=300.0)
        e.run(135.0)
        self.assertEqual(e.answers['a'], 'RpcUnavailable')

    def test_an_answer_ready_within_the_write_timeout_is_written(self):
        e = Env()
        e.hold = 100.0
        d = midnight(e.now_ms()) - 5 * DAY
        e.query('a', d, d + HOUR, timeout=300.0)
        e.run(110.0)
        self.assertIsInstance(e.answers['a'], dict)


if __name__ == '__main__':
    unittest.main()
