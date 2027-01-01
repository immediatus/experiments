"""v3's metrics under Mimir 3.2.7's names, during a run of the v3 deployment.

Gauges are recorded with their value whenever it changes; counters and observations as increments.

Run: python3 -m unittest discover -s tests -p test_v3_metrics_runs.py
"""
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World
from cairn.versions import v3

RUN = None


def run():
    """One 20-minute run of the small v3 deployment, plus one query too new to cache; shared by the tests."""
    global RUN
    if RUN is None:
        cfg = v3.load()
        for t in cfg['tenants'].values():
            t['active_series'], t['churn_per_h'] = 40, 0.0
        w = World(seed=1)
        nodes = v3.deploy_sim(w, cfg)
        w.run(until=1200)

        async def fresh():
            now = int(w.nodes['writer1'].wall() * 1000)
            await w.nodes['writer1'].rpc('qf1', 'query', {'tenant': 'tenant-0001', 'matchers': {},
                                                          'start': now - 5 * 60 * 1000, 'end': now}, timeout=60.0)
        w.nodes['writer1'].spawn(fresh(), 'fresh')
        w.run(until=1260)
        RUN = (w, nodes)
    return RUN


def series(w, name, node_prefix=''):
    return [m for m in w.recorder.metrics if m[2] == name and m[1].startswith(node_prefix)]


class SchedulerMetricsTest(unittest.TestCase):
    def test_scheduler_gauges_carry_their_values(self):
        w, nodes = run()
        for qs in ('qs1', 'qs2'):
            lengths = [m for m in series(w, 'cortex_query_scheduler_queue_length') if m[1] == qs]
            self.assertTrue(lengths)
            self.assertEqual({m[3]['user'] for m in lengths}, {'tenant-0001', 'tenant-0002'})
            self.assertTrue(all(m[4] >= 0 for m in lengths))
            last = {}
            for m in lengths:
                last[m[3]['user']] = m[4]
            self.assertEqual(last, {'tenant-0001': 0, 'tenant-0002': 0})
            self.assertEqual([m[4] for m in series(w, 'cortex_query_scheduler_connected_querier_clients')
                              if m[1] == qs][-1], 8)  # worker clients: 2 queriers x 4
            self.assertEqual([m[4] for m in series(w, 'cortex_query_scheduler_connected_frontend_clients')
                              if m[1] == qs][-1], 10)  # 2 frontends x 5 workers
            inflight = [m[4] for m in series(w, 'cortex_query_scheduler_inflight_requests') if m[1] == qs]
            self.assertTrue(inflight)
            self.assertEqual(inflight[-1], 0)
            self.assertGreater(max(inflight), 0)
            waits = [m for m in series(w, 'cortex_query_scheduler_queue_duration_seconds') if m[1] == qs]
            self.assertEqual(len(waits), nodes[qs].stats['dequeued'])


class FrontendMetricsTest(unittest.TestCase):
    def test_frontend_counters_match_its_work(self):
        w, nodes = run()
        for qf in ('qf1', 'qf2'):
            st = nodes[qf].stats

            def total(name, **labels):
                return sum(m[4] for m in series(w, name) if m[1] == qf and all(m[3].get(k) == v for k, v in labels.items()))
            self.assertEqual(total('cortex_query_frontend_queries_total', op='query_range'), st['queries'])
            self.assertEqual({m[3]['user'] for m in series(w, 'cortex_query_frontend_queries_total') if m[1] == qf},
                             {'tenant-0001', 'tenant-0002'})
            self.assertEqual(total('cortex_frontend_split_queries_total'), st['splits'])
            self.assertEqual(total('cortex_frontend_query_result_cache_attempted_total'), st['splits'])
            self.assertEqual(total('cortex_frontend_query_result_cache_requests_total', request_type='query_range'),
                             st['cache_hits'] + st['cache_misses'])
            self.assertEqual(total('cortex_frontend_query_result_cache_hits_total', request_type='query_range'),
                             st['cache_hits'])
            retries = [m for m in series(w, 'cortex_query_frontend_retries') if m[1] == qf]
            self.assertEqual(len(retries), st['downstream'])
            self.assertEqual(sum(m[4] for m in retries), st['retries'])
        # the readers' first splits start at midnight 0 and are too new for 10 minutes; then only the fresh query
        skipped = [m for m in series(w, 'cortex_frontend_query_result_cache_skipped_total') if m[1] == 'qf1']
        self.assertEqual({(tuple(m[3].items()), m[4]) for m in skipped}, {((('reason', 'too-new'),), 1)})
        self.assertEqual([m[0] >= 1200 for m in skipped].count(True), 1)
        self.assertTrue(all(m[0] <= 600 for m in skipped if m[0] < 1200))


class QuerierMetricsTest(unittest.TestCase):
    def test_querier_inflight_requests_rise_and_return_to_zero(self):
        w, nodes = run()
        for q in ('q1', 'q2'):
            got = [m for m in series(w, 'cortex_querier_inflight_requests') if m[1] == q]
            self.assertTrue(got)
            self.assertEqual({tuple(sorted(m[3].items())) for m in got},
                             {(('method', 'POST'), ('route', 'prometheus_api_v1_query_range'))})
            self.assertEqual(got[-1][4], 0)
            self.assertGreater(max(m[4] for m in got), 0)


if __name__ == '__main__':
    unittest.main()
