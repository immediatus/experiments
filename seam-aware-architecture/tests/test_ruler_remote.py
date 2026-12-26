"""Ruler remote evaluation, as Mimir 3.2.7 runs it with a ruler query-frontend.

Read from Mimir's `pkg/ruler/remotequerier.go` (`sendRequest`), `rule_query_consistency.go`
(`WrapQueryFuncWithReadConsistency`), `compat.go`, `pkg/mimir/modules.go` (the remote querier's timeout is the
querier's, 2 minutes) and the vendored Prometheus `rules/group.go` (`buildDependencyMap`) and `manager.go`:
- with a query-frontend address, rule queries go to the query-frontend, not to an embedded querier;
- a rule reads strongly when it depends on an earlier rule of its group: its selector's metric name matches an
  earlier rule's name; a selector without a metric name makes every rule of the group read strongly, since the
  dependencies cannot be told; a single rule never does;
- a failed request is retried up to 3 times, backing off from 100 ms to 2 s, unless it failed with a 4xx.

Run: python3 -m unittest discover -s tests -p test_ruler_remote.py
"""
import unittest

import model_path  # noqa: F401
from tally.components.ruler import strong_rules
from tally.series import HttpError
from test_ruler import REnv, group


class FakeFrontend:
    def __init__(self, w, name):
        self.requests, self.fail = [], []
        self.rt = w.node(name)
        self.rt.serve('query', self.query)

    async def query(self, caller, req):
        self.requests.append((self.rt.monotonic(), req))
        if self.fail:
            raise HttpError(self.fail.pop(0), 'injected')
        return {'series': [[[['__name__', 'up'], ['pod', 'p%d' % i]], 1, [req['end']]] for i in range(2)]}


def env(*groups):
    e = REnv(query_frontends=['rqf1'])
    e.fe = FakeFrontend(e.w, 'rqf1')
    for g in groups:
        e.put_group('t1', g)
    e.run(40)
    e.start_rulers()
    return e


class Remote(unittest.TestCase):
    def test_rule_queries_go_to_the_ruler_query_frontend(self):
        e = env(group('g', [('rec:up', {'__name__': 'up'})]))
        e.run(200)
        r = e.rulers['r1']
        self.assertTrue(r.recorded)
        tenant, record, t_ms, count = r.recorded[-1]
        self.assertEqual((tenant, record, count), ('t1', 'rec:up', 2))
        _, req = e.fe.requests[-1]
        self.assertEqual((req['tenant'], req['matchers'], req['end'], req['start']),
                         ('t1', {'__name__': 'up'}, t_ms, t_ms - 300_000 + 1))
        self.assertNotIn('consistency', req)
        self.assertEqual(r.querier.stats['ingester_queries'], 0)

    def test_a_group_with_dependent_rules_reads_strongly(self):
        e = env(group('chain', [('a:up', {'__name__': 'up'}), ('b:up', {'__name__': 'a:up'}),
                                ('c:up', {'__name__': 'd:up'}), ('d:up', {'__name__': 'up'})]))
        e.run(200)
        strong = {req['matchers']['__name__'] for _, req in e.fe.requests if req.get('consistency') == 'strong'}
        eventual = {req['matchers']['__name__'] for _, req in e.fe.requests if 'consistency' not in req}
        self.assertEqual(strong, {'a:up'})           # b:up depends on a:up, defined before it
        self.assertEqual(eventual, {'up', 'd:up'})   # c:up reads d:up, defined after it: no dependency

    def test_the_dependencies_of_rules(self):
        self.assertEqual(strong_rules([{'record': 'a', 'matchers': {'__name__': 'up'}}]), [False])
        self.assertEqual(strong_rules([{'record': 'a', 'matchers': {'__name__': 'up'}},
                                       {'record': 'b', 'matchers': {'__name__': 'a'}}]), [False, True])
        # a selector without a metric name: the dependencies cannot be told, so every rule reads strongly
        self.assertEqual(strong_rules([{'record': 'a', 'matchers': {'__name__': 'up'}},
                                       {'record': 'b', 'matchers': {'job': 'x'}}]), [True, True])
        self.assertEqual(strong_rules([{'record': 'a', 'matchers': {'job': 'x'}}]), [False])

    def test_a_failed_remote_query_is_retried_three_times(self):
        e = env(group('g', [('rec:up', {'__name__': 'up'})]))
        e.fe.fail = [503] * 4
        e.run(250)
        times = [t for t, _ in e.fe.requests]
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertTrue(all(0.05 <= g <= 2.01 for g in gaps[:3]), gaps)   # three retries of the first evaluation
        self.assertGreater(gaps[3], 30.0)                                  # then the next evaluation
        self.assertEqual(e.metric_total('cortex_prometheus_rule_evaluation_failures_total', reason='operator'), 1)

    def test_a_4xx_is_not_retried(self):
        e = env(group('g', [('rec:up', {'__name__': 'up'})]))
        e.fe.fail = [422]
        e.run(250)
        times = [t for t, _ in e.fe.requests]
        self.assertGreater(times[1] - times[0], 30.0)
        self.assertEqual(e.metric_total('cortex_prometheus_rule_evaluation_failures_total', reason='user'), 1)

if __name__ == '__main__':
    unittest.main()
