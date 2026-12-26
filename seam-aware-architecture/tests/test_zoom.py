"""What a drawing of arrows can and cannot tell apart, and what a coarser drawing does to a medium.

A medium's place on the arity plane; the same deployment drawn at a coarser grain (components merged into boxes);
the projection and the media it masks; the fewest and the most party sets that draw one projection; and the
processes that write each medium.
"""
import itertools
import unittest

import model_path  # noqa: F401
from incidence.zoom import ambiguity_bits, cliques, coarsen, levels, masked, min_clique_cover, projection, read_back, region, writers


def medium(parties: dict[str, int], roles: dict[str, set] | None = None) -> dict:
    """A medium in the form incidence.compare.by_medium returns: parties with roles, copies, the two arities."""
    roles = roles or {}
    return {'parties': {c: roles.get(c, {'read': {''}}) for c in parties}, 'copies': dict(parties),
            'logical': len(parties), 'instance': sum(parties.values())}


def partitions(items: list[str]):
    """Every way to group items into non-empty boxes, as a dict item -> box name."""
    if not items:
        yield {}
        return
    first, rest = items[0], items[1:]
    for p in partitions(rest):
        boxes = sorted(set(p.values()))
        for b in boxes:
            yield {**p, first: b}
        yield {**p, first: 'box-' + first}


class Region(unittest.TestCase):
    def test_each_point_of_the_plane_has_one_region(self):
        self.assertEqual(region(1, 1), 'no-seam')
        self.assertEqual(region(1, 3), 'one-component')
        self.assertEqual(region(2, 2), 'arrow-suffices')
        self.assertEqual(region(2, 5), 'copies-lost')
        self.assertEqual(region(3, 3), 'ends-lost')


class Coarsen(unittest.TestCase):
    def test_merging_lowers_the_parties_and_keeps_the_copies(self):
        out = coarsen({'m': medium({'a': 1, 'b': 2, 'c': 3})}, {'a': 'X', 'b': 'X', 'c': 'Y'})
        self.assertEqual(out['m'], {'logical': 2, 'instance': 6, 'parties': ['X', 'Y']})

    def test_one_box_holds_every_medium_on_the_left_edge(self):
        out = coarsen({'m': medium({'a': 1, 'b': 1}), 'k': medium({'a': 1})}, {'a': 'all', 'b': 'all'})
        self.assertEqual(region(out['m']['logical'], out['m']['instance']), 'one-component')
        self.assertEqual(region(out['k']['logical'], out['k']['instance']), 'no-seam')

    def test_no_grouping_moves_a_medium_onto_the_point_where_an_arrow_suffices(self):
        media = {'three': medium({'a': 1, 'b': 1, 'c': 1}), 'copies': medium({'a': 2, 'd': 1}),
                 'exact': medium({'b': 1, 'd': 1})}
        for group in partitions(['a', 'b', 'c', 'd']):
            out = coarsen(media, group)
            for name in ('three', 'copies'):
                self.assertNotEqual(region(out[name]['logical'], out[name]['instance']), 'arrow-suffices',
                                    (name, group))


class Projection(unittest.TestCase):
    def test_three_pairwise_queues_and_one_shared_queue_draw_the_same_arrows(self):
        pairs = {'ab': medium({'a': 1, 'b': 1}), 'bc': medium({'b': 1, 'c': 1}), 'ac': medium({'a': 1, 'c': 1})}
        shared = {'abc': medium({'a': 1, 'b': 1, 'c': 1})}
        self.assertEqual(projection(pairs), projection(shared))
        self.assertEqual(projection(shared), {frozenset('ab'), frozenset('bc'), frozenset('ac')})

    def test_a_medium_inside_a_larger_one_leaves_no_arrow_of_its_own(self):
        media = {'big': medium({'a': 1, 'b': 1, 'c': 1, 'd': 1}), 'small': medium({'a': 2, 'b': 1}),
                 'edge': medium({'d': 1, 'e': 1}), 'alone': medium({'a': 3})}
        self.assertEqual(masked(media), ['small'])
        without = {k: v for k, v in media.items() if k != 'small'}
        self.assertEqual(projection(without), projection(media))

    def test_two_media_with_one_party_set_mask_each_other(self):
        media = {'x': medium({'a': 1, 'b': 1}), 'y': medium({'a': 1, 'b': 2})}
        self.assertEqual(masked(media), ['x', 'y'])


class ReadBack(unittest.TestCase):
    """Reading a drawing back into groups by its maximal cliques: it returns the true groups exactly when no group
    sits inside another and every maximal clique sits inside a group (Wang and Kleinberg, ICLR 2024, Theorem 1)."""

    def test_three_queues_between_three_services_read_back_as_one_group_that_is_not_there(self):
        media = {'q1': medium({'a': 1, 'b': 1}), 'q2': medium({'b': 1, 'c': 1}), 'q3': medium({'a': 1, 'c': 1})}
        got = read_back(media)
        self.assertEqual(got['groups'], 3)
        self.assertEqual(got['nested'], [])
        self.assertEqual(got['maximal'], [frozenset('abc')])
        self.assertEqual(got['uncovered'], [frozenset('abc')])
        self.assertEqual(got['recovered'], 0)

    def test_a_group_inside_another_is_lost_and_the_rest_read_back_true(self):
        media = {'big': medium({'a': 1, 'b': 1, 'c': 1}), 'small': medium({'a': 1, 'b': 2})}
        got = read_back(media)
        self.assertEqual(got['nested'], [frozenset('ab')])
        self.assertEqual(got['uncovered'], [])
        self.assertEqual(got['recovered'], 1)

    def test_groups_that_nest_nowhere_and_cover_every_clique_read_back_exactly(self):
        media = {'x': medium({'a': 1, 'b': 1, 'c': 1}), 'y': medium({'c': 1, 'd': 1}), 'own': medium({'d': 2})}
        got = read_back(media)
        self.assertEqual((got['groups'], got['recovered']), (2, 2))
        self.assertEqual((got['nested'], got['uncovered']), ([], []))

    def test_the_read_back_is_exact_iff_nothing_nests_and_nothing_is_uncovered_on_every_small_system(self):
        verts = 'abcd'
        sets = [frozenset(c) for k in (2, 3, 4) for c in itertools.combinations(verts, k)]
        for k in (1, 2, 3):
            for gs in itertools.combinations(sets, k):
                got = read_back({str(i): medium({c: 1 for c in g}) for i, g in enumerate(gs)})
                exact = set(got['maximal']) == set(gs)
                self.assertEqual(exact, not got['nested'] and not got['uncovered'], gs)

    def test_two_media_with_one_party_set_count_as_one_group(self):
        media = {'x': medium({'a': 1, 'b': 1}), 'y': medium({'a': 2, 'b': 1})}
        self.assertEqual(read_back(media)['groups'], 1)


class Cliques(unittest.TestCase):
    def test_a_triangle_has_four_cliques_and_is_covered_by_one(self):
        edges = {frozenset('ab'), frozenset('bc'), frozenset('ac')}
        self.assertEqual(len(cliques(['a', 'b', 'c'], edges)), 4)
        self.assertEqual(min_clique_cover(['a', 'b', 'c'], edges), 1)

    def test_a_path_needs_one_clique_per_edge(self):
        edges = {frozenset('ab'), frozenset('bc'), frozenset('cd')}
        self.assertEqual(min_clique_cover(['a', 'b', 'c', 'd'], edges), 3)
        self.assertEqual(len(cliques(['a', 'b', 'c', 'd'], edges)), 3)

    def test_the_cover_matches_brute_force_on_every_graph_of_five_vertices_with_up_to_six_edges(self):
        verts = ['a', 'b', 'c', 'd', 'e']
        all_pairs = [frozenset(p) for p in itertools.combinations(verts, 2)]
        for k in range(1, 7):
            for es in itertools.combinations(all_pairs, k):
                edges = set(es)
                cl = cliques(verts, edges)
                best = next(n for n in range(1, len(edges) + 1)
                            if any(set().union(*({frozenset(p) for p in itertools.combinations(sorted(c), 2)}
                                                 for c in s)) == edges
                                   for s in itertools.combinations(cl, n)))
                self.assertEqual(min_clique_cover(verts, edges), best, edges)


class Writers(unittest.TestCase):
    def test_writers_count_components_and_their_copies(self):
        m = medium({'a': 3, 'b': 2, 'c': 4}, {'a': {'write': {'append'}}, 'b': {'read': {''}, 'write': {''}},
                                              'c': {'read': {''}, 'control': {''}}})
        self.assertEqual(writers({'m': m}), {'m': {'components': 2, 'processes': 5}})



class Levels(unittest.TestCase):
    GROUPS = {'read': ['query-frontend', 'querier'], 'write': ['distributor', 'ingester'], 'backend': ['ruler']}

    def test_three_grains_each_component_by_its_target(self):
        comps = {'q': {'target': 'querier'}, 'rq': {'target': 'querier'}, 'i': {'target': 'ingester'},
                 'r': {'target': 'ruler'}}
        self.assertEqual(levels(comps, self.GROUPS), {
            'microservices': {'q': 'q', 'rq': 'rq', 'i': 'i', 'r': 'r'},
            'targets': {'q': 'querier', 'rq': 'querier', 'i': 'ingester', 'r': 'ruler'},
            'read-write': {'q': 'read', 'rq': 'read', 'i': 'write', 'r': 'backend'},
            'monolithic': {'q': 'all', 'rq': 'all', 'i': 'all', 'r': 'all'}})

    def test_a_target_in_no_group_is_an_error(self):
        with self.assertRaises(KeyError):
            levels({'x': {'target': 'block-builder'}}, self.GROUPS)



class Ambiguity(unittest.TestCase):
    """How many systems of groups draw the same arrows: at least 2 ** (cliques - maximal cliques), fewer than
    2 ** cliques."""

    @staticmethod
    def exact(vertices, edges):
        found = cliques(vertices, edges)
        n = 0
        for k in range(len(found) + 1):
            for family in itertools.combinations(found, k):
                drawn = set()
                for g in family:
                    drawn |= {frozenset(p) for p in itertools.combinations(sorted(g), 2)}
                n += drawn == edges
        return n

    def test_the_triangle_has_four_cliques_one_maximal_and_nine_systems(self):
        v = ['a', 'b', 'c']
        e = {frozenset(p) for p in (('a', 'b'), ('b', 'c'), ('a', 'c'))}
        self.assertEqual(ambiguity_bits(v, e), (3, 4))
        self.assertEqual(self.exact(v, e), 9)

    def test_the_exact_count_lies_within_the_bounds_on_every_graph_of_four_vertices(self):
        v = ['a', 'b', 'c', 'd']
        pairs = [frozenset(p) for p in itertools.combinations(v, 2)]
        for k in range(1, len(pairs) + 1):
            for chosen in itertools.combinations(pairs, k):
                e = set(chosen)
                lo, hi = ambiguity_bits(v, e)
                n = self.exact(v, e)
                self.assertTrue(2 ** lo <= n < 2 ** hi, (sorted(map(sorted, e)), lo, hi, n))


if __name__ == '__main__':
    unittest.main()
