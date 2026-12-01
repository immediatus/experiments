"""Checks the chart-census analysis: whether a webhook's rules and selectors match the pods that serve it (a
rejection edge onto itself, Proposition 25), and the start-time edges between charts installed together, each in
a namespace of its own name, where one chart's fail-closed webhook on Pod creation matches the pods serving
another's webhook (Proposition 23).

Run: python3 -m unittest discover -s tests
"""
import os
import random
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

import unittest

from census import at_least_two, cross_edges, needs_graph, pairwise_flagged, self_match, stranded, two_cycles, upstream_groups, weighted_sample


def hook(policy='Fail', pods=True, ns_sel=None, obj_sel=None, backend=None, ns='a', kind='mutating'):
    return {'type': kind, 'failure_policy': policy, 'pods': pods, 'namespace_selector': ns_sel or {},
            'object_selector': obj_sel or {}, 'backend_namespace': ns,
            'backend_labels': [{'app': ns}] if backend is None else backend}


class SelfMatch(unittest.TestCase):
    def test_unselective_pod_webhook_matches_its_own_pods(self):
        self.assertTrue(self_match(hook()))

    def test_namespace_exclusion_removes_the_self_edge(self):
        sel = {'matchExpressions': [{'key': 'kubernetes.io/metadata.name', 'operator': 'NotIn', 'values': ['a']}]}
        self.assertFalse(self_match(hook(ns_sel=sel)))

    def test_object_exclusion_removes_the_self_edge(self):
        self.assertFalse(self_match(hook(obj_sel={'matchLabels': {'inject': 'true'}})))

    def test_a_webhook_not_on_pods_has_no_self_edge(self):
        self.assertIsNone(self_match(hook(pods=False)))


class CrossEdges(unittest.TestCase):
    def charts(self, b_policy='Fail', b_sel=None):
        return [{'name': 'a', 'rendered': True, 'webhooks': [hook(ns='a')]},
                {'name': 'b', 'rendered': True, 'webhooks': [hook(policy=b_policy, ns='b', ns_sel=b_sel)]}]

    def test_two_unselective_fail_closed_injectors_form_a_cycle(self):
        edges = cross_edges(self.charts())
        self.assertEqual(edges['a'], {'b'})
        self.assertEqual(edges['b'], {'a'})
        self.assertEqual(two_cycles(edges), [('a', 'b')])

    def test_fail_open_breaks_the_cycle(self):
        edges = cross_edges(self.charts(b_policy='Ignore'))
        self.assertEqual(edges.get('a', set()), set())
        self.assertEqual(two_cycles(edges), [])

    def test_an_opt_in_selector_breaks_the_cycle(self):
        sel = {'matchLabels': {'injection': 'enabled'}}
        self.assertEqual(two_cycles(cross_edges(self.charts(b_sel=sel))), [])

    def test_self_edges_are_not_cross_edges(self):
        edges = cross_edges(self.charts())
        self.assertNotIn('a', edges['a'])



class Clusters(unittest.TestCase):
    """Clusters assembled from charts: who needs whom, who is stranded, and what a pairwise check sees."""

    def charts(self):
        inject = {'matchExpressions': [{'key': 'kubernetes.io/metadata.name', 'operator': 'NotIn', 'values': ['x']}]}
        return [{'name': 'a', 'rendered': True, 'webhooks': [hook(ns='a', obj_sel={'matchExpressions': [{'key': 'app', 'operator': 'NotIn', 'values': ['a']}]})]},
                {'name': 'b', 'rendered': True, 'webhooks': [hook(ns='b', obj_sel={'matchExpressions': [{'key': 'app', 'operator': 'NotIn', 'values': ['b']}]})]},
                {'name': 'c', 'rendered': True, 'webhooks': []},
                {'name': 'd', 'rendered': True, 'webhooks': [hook(policy='Ignore', ns='d', ns_sel=inject)]}]

    def test_a_plain_chart_needs_every_unselective_fail_closed_injector(self):
        g = needs_graph(self.charts())
        self.assertEqual(g['c'], {'a', 'b'})
        self.assertEqual(g['a'], {'b'})
        self.assertNotIn('d', g['c'])

    def test_the_pair_of_injectors_strands_itself_and_every_chart_that_needs_it(self):
        g = needs_graph(self.charts())
        self.assertEqual(stranded(g, {'a', 'b', 'c', 'd'}), {'a', 'b', 'c', 'd'})
        self.assertEqual(stranded(g, {'a', 'c', 'd'}), set())

    def test_a_pairwise_check_flags_the_cycle_but_not_the_chart_that_needs_it(self):
        g = needs_graph(self.charts())
        self.assertEqual(pairwise_flagged(g, {'a', 'b', 'c', 'd'}), {'a', 'b'})

    def test_hypergeometric_share_of_clusters_with_two_special_charts(self):
        self.assertAlmostEqual(at_least_two(4, 2, 2), 1 / 6)
        self.assertAlmostEqual(at_least_two(10, 4, 10), 1.0)
        self.assertEqual(at_least_two(10, 4, 1), 0.0)


class Weighted(unittest.TestCase):
    def test_draws_k_distinct_members_favoring_the_heavy(self):
        rng = random.Random(1)
        keys, weights = ['a', 'b', 'c', 'd'], [100.0, 1.0, 1.0, 1.0]
        draws = [weighted_sample(keys, weights, 2, rng) for _ in range(2000)]
        self.assertTrue(all(len(set(x)) == 2 for x in draws))
        self.assertGreater(sum('a' in x for x in draws) / 2000, 0.95)


if __name__ == '__main__':
    unittest.main()


class Upstream(unittest.TestCase):
    """Charts that ship a mutating Pod webhook of the same name are one upstream: a repackaging of the same project, so
    a census counts it once; the relation is transitive, and a chart with no such webhook belongs to no group."""

    def named(self, *names):
        return [dict(hook(), name=n) for n in names]

    def test_a_shared_webhook_name_joins_two_charts(self):
        charts = [{'repo': 'a', 'name': 'vault', 'webhooks': self.named('vault.hashicorp.com')},
                  {'repo': 'b', 'name': 'vault', 'webhooks': self.named('vault.hashicorp.com')},
                  {'repo': 'c', 'name': 'linkerd', 'webhooks': self.named('tap-injector.linkerd.io')}]
        g = upstream_groups(charts)
        self.assertEqual(g['a/vault'], g['b/vault'])
        self.assertNotEqual(g['a/vault'], g['c/linkerd'])

    def test_groups_are_transitive_and_skip_charts_without_pod_mutation(self):
        charts = [{'repo': 'a', 'name': 'x', 'webhooks': self.named('one')},
                  {'repo': 'b', 'name': 'y', 'webhooks': self.named('one', 'two')},
                  {'repo': 'c', 'name': 'z', 'webhooks': self.named('two')},
                  {'repo': 'd', 'name': 'w', 'webhooks': [dict(hook(pods=False), name='one')]}]
        g = upstream_groups(charts)
        self.assertEqual(len({g['a/x'], g['b/y'], g['c/z']}), 1)
        self.assertNotIn('d/w', g)
