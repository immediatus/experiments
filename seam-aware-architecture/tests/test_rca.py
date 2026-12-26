"""Anomalies and the three rankers of Milestone 9 (T14), on hand-built spans and graphs.

Run: python3 -m unittest discover -s tests -p test_rca.py
"""
import gc
import os
import unittest

import model_path  # noqa: F401
from incidence.rca import THRESHOLD, anomalies, fault_run, fault_runs, magnitude, random_walk, register_rule

ROLES = {'a1': 'a', 'b1': 'b', 'c1': 'c'}


def spans(node, start, stop, duration, every=1.0, error=None, kind='server'):
    out, t = [], start
    while t < stop:
        attrs = {'peer': 'x', 'method': 'm'}
        if error:
            attrs['error'] = error
        out.append({'node': node, 'kind': kind, 'name': 'm', 'start': t, 'end': t + duration, 'attrs': attrs})
        t += every
    return out


def steady(node, until=1800.0):
    """A component answering every second in 10 to 14 ms, a little noise so the baseline has a spread."""
    out = []
    for k in range(int(until)):
        d = 0.010 + 0.001 * (k % 5)
        out.append({'node': node, 'kind': 'server', 'name': 'm', 'start': float(k), 'end': k + d,
                    'attrs': {'peer': 'x', 'method': 'm'}})
    return out


class AnomalyTest(unittest.TestCase):
    def test_a_slowdown_after_the_fault_scores_high_and_a_steady_component_low(self):
        s = steady('a1') + steady('b1', 1200.0) + spans('b1', 1200.0, 1800.0, 0.5)
        a = anomalies(s, ROLES, 1200.0, 1800.0, baseline=600.0)
        self.assertGreater(a['b'], THRESHOLD)
        self.assertLess(a['a'], THRESHOLD)

    def test_failures_count_even_when_durations_do_not_move(self):
        s = steady('a1') + steady('b1', 1200.0) + spans('b1', 1200.0, 1800.0, 0.012, error='HttpError')
        self.assertGreater(anomalies(s, ROLES, 1200.0, 1800.0)['b'], THRESHOLD)

    def test_unclosed_spans_and_memberlist_spans_are_left_out(self):
        s = steady('a1') + [{'node': 'a1', 'kind': 'server', 'name': 'm', 'start': 1300.0, 'end': None,
                              'attrs': {'peer': 'x', 'method': 'm'}}]
        s += [dict(x, name='ml_packet', attrs={'peer': 'x', 'method': 'ml_packet', 'error': 'RpcTimeout'})
              for x in spans('a1', 1200.0, 1800.0, 0.01)]
        self.assertLess(anomalies(s, ROLES, 1200.0, 1800.0)['a'], THRESHOLD)


GRAPH = {'nodes': [{'id': 'fe', 'component': 'fe'}, {'id': 'mid', 'component': 'mid'},
                   {'id': 'db', 'component': 'db'}, {'id': 'side', 'component': 'side'}],
         'edges': [{'from': 'fe', 'to': 'mid'}, {'from': 'mid', 'to': 'db'}, {'from': 'fe', 'to': 'side'}]}


class RankerTest(unittest.TestCase):
    def test_the_walk_blames_the_dependency_under_the_anomalous_path(self):
        a = {'fe': 4.0, 'mid': 5.0, 'db': 6.0, 'side': 0.0}
        self.assertEqual(random_walk(GRAPH, a)[0], 'db')

    def test_the_walk_follows_anomaly_where_the_structure_alone_would_not(self):
        a = {'fe': 4.0, 'mid': 0.0, 'db': 0.0, 'side': 6.0}
        self.assertEqual(random_walk(GRAPH, a)[0], 'side')

    def test_magnitude_orders_by_anomaly_and_breaks_ties_by_name(self):
        self.assertEqual(magnitude({'b': 2.0, 'a': 2.0, 'c': 5.0}), ['c', 'a', 'b'])

    def test_the_register_rule_ranks_media_by_the_mean_anomaly_of_their_parties(self):
        register = {'m:shared': ['a', 'b', 'c'], 'm:pair': ['a', 'd'], 'm:solo': ['d']}
        a = {'a': 5.0, 'b': 4.0, 'c': 6.0, 'd': 0.0}
        self.assertEqual(register_rule(register, a), ['m:shared', 'm:pair', 'm:solo'])

    def test_media_with_the_same_parties_tie_deterministically(self):
        register = {'bucket:x': ['a', 'b'], 'cache:x': ['a', 'b']}
        a = {'a': 5.0, 'b': 4.0}
        self.assertEqual(register_rule(register, a), ['bucket:x', 'cache:x'])
        self.assertEqual(register_rule(dict(reversed(list(register.items()))), a), ['bucket:x', 'cache:x'])

    def test_more_parties_above_the_threshold_win_a_tie_on_the_mean(self):
        register = {'m:one': ['a', 'z'], 'm:two': ['b', 'c']}
        a = {'a': 8.0, 'z': 0.0, 'b': 4.0, 'c': 4.0}
        self.assertEqual(register_rule(register, a)[0], 'm:two')


def bursts(node, times, n, duration, gap=1.0):
    """A periodic job: n spans of `duration`, one every `gap` seconds, from each start time."""
    return [x for t in times for x in spans(node, t, t + n * gap, duration, every=gap)]


class BaselineTest(unittest.TestCase):
    """The baseline is the 10 minutes before the fault: a job that runs every 15 minutes may be absent from it, and
    then scores 0 (a known limit, M9-g); a longer baseline would see it. A burst counts by its loudest window, since
    that is what a dashboard shows."""

    def test_a_job_absent_from_the_10_minute_baseline_scores_0(self):
        job = bursts('b1', (914.7, 1814.7, 2714.7), 5, 0.010) + bursts('b1', (3614.7,), 40, 0.5)
        s = steady('a1', 4200.0) + job
        self.assertEqual(anomalies(s, ROLES, 3600.0, 4200.0)['b'], 0.0)
        self.assertGreater(anomalies(s, ROLES, 3600.0, 4200.0, baseline=3600.0)['b'], THRESHOLD)

    def test_a_burst_of_failures_in_one_window_counts(self):
        s = steady('a1', 4200.0) + steady('b1', 4200.0) + spans('b1', 3605.0, 3609.0, 0.012, error='RpcTimeout')
        self.assertGreater(anomalies(s, ROLES, 3600.0, 4200.0)['b'], THRESHOLD)
        self.assertLess(anomalies(s, ROLES, 3600.0, 4200.0)['a'], THRESHOLD)


class ForkTest(unittest.TestCase):
    def test_the_heap_is_frozen_when_each_child_is_forked_and_thawed_after(self):
        seen, real = [], os.fork

        def fork():
            seen.append(gc.get_freeze_count())
            return real()
        os.fork = fork
        try:
            fault_runs(1, ('none',), at=120.0, duration=30.0, baseline=60.0)
        finally:
            os.fork = real
        self.assertTrue(seen and all(n > 0 for n in seen), seen)
        self.assertEqual(gc.get_freeze_count(), 0)

    def test_a_child_s_error_reaches_the_parent(self):
        with self.assertRaisesRegex(RuntimeError, 'unknown fault'):
            fault_runs(1, ('no-such-fault',), at=120.0, duration=30.0, baseline=60.0)


class FaultRunTest(unittest.TestCase):
    def test_a_quiet_run_is_undetected_and_reports_no_ranking(self):
        r = fault_run('none', 1, at=1200.0, duration=300.0, baseline=600.0)
        self.assertFalse(r['detected'])
        self.assertEqual((r['walk'], r['magnitude'], r['register_rule']), ([], [], []))

    def test_a_fault_run_reports_every_ranker_and_the_target(self):
        r = fault_run('log', 1, at=1200.0, duration=300.0, baseline=600.0)
        self.assertEqual(r['target'], 'topic:ingest')
        self.assertTrue(r['detected'])
        self.assertIn('topic:ingest', r['register'])
        self.assertEqual(len(r['register_rule']), 3)
        self.assertEqual(r['walk_is_party'], r['walk'][0] in r['register']['topic:ingest'])

    def test_a_forked_fault_run_equals_a_straight_one(self):
        straight = [fault_run(f, 1, at=1200.0, duration=300.0, baseline=600.0) for f in ('log', 'none')]
        forked = fault_runs(1, ('log', 'none'), at=1200.0, duration=300.0, baseline=600.0)
        self.assertEqual(forked, straight)


if __name__ == '__main__':
    unittest.main()
