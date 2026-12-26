"""Scoring a drawing against the truth by Part 1's Definition 4, and Mimir 3.2.7's register under the two trace
profiles (ruling M9-f).

Run: python3 -m unittest discover -s tests -p test_score.py
"""
import unittest

import model_path  # noqa: F401
from datafiles import path
from incidence.mimir import realise
from incidence.score import media_of, mimir_drawing, run_v6, score

TRUTH = {
    'cache:c': {'parties': {'a': {'roles': {'read'}, 'copies': 2}, 'b': {'roles': {'read', 'write'}, 'copies': 1}}},
    'ring:r': {'parties': {'a': {'roles': {'read', 'write'}, 'copies': 3}}},
    'ring:solo': {'parties': {'b': {'roles': {'write'}, 'copies': 1}}},
}
DRAWING = {'nodes': [{'id': 'a', 'component': 'a'}, {'id': 'b', 'component': 'b'},
                     {'id': 'x', 'medium': 'cache:c'}, {'id': 'y', 'medium': 'ring:r'}],
           'edges': [{'from': 'a', 'to': 'x'}, {'from': 'a', 'to': 'y'}]}


class ScoreTest(unittest.TestCase):
    def test_coverage_counts_parties_joined_to_a_node_for_their_medium(self):
        s = score(media_of(TRUTH), [DRAWING])
        self.assertEqual((s['drawn'], s['parties']), (2, 3))  # cache: a of a, b; ring: a of a; solo is no seam

    def test_a_medium_of_one_party_with_copies_is_a_seam_and_found(self):
        rows = {r['medium']: r for r in score(media_of(TRUTH), [DRAWING])['rows']}
        self.assertTrue(rows['ring:r']['seam'])
        self.assertEqual(rows['ring:r']['parties_drawn'], ['a'])
        self.assertFalse(rows['ring:solo']['seam'])

    def test_copies_are_counted_from_the_truth(self):
        m = media_of(TRUTH)
        self.assertEqual(m['cache:c']['instance'], 3)
        self.assertEqual(m['cache:c']['logical'], 2)


class MimirTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = realise(path)['media']

    def covered(self, profile):
        s = score(self.media, [mimir_drawing(self.media, profile)])
        return s, {r['medium'] for r in s['rows'] if r['seam'] and r['drawn'] == 'node' and r['parties_drawn']}

    def test_the_mimir_profile_covers_only_the_schedulers_queues(self):
        s, media = self.covered('mimir')
        self.assertEqual(media, {'queue:query-scheduler', 'queue:ruler-query-scheduler'})
        self.assertEqual((s['drawn'], s['parties']), (4, 63))
        rows = {r['medium']: r for r in s['rows']}
        self.assertEqual(rows['topic:kafka/ingest']['drawn'], 'edges')

    def test_the_ebpf_profile_adds_buckets_caches_and_the_topic(self):
        s, media = self.covered('ebpf')
        self.assertEqual({m.split(':')[0] for m in media}, {'bucket', 'cache', 'topic', 'queue'})
        self.assertEqual((s['drawn'], s['parties']), (24, 63))
        self.assertFalse(any(m.startswith(('ring:', 'gossip:', 'overrides:', 'kv:')) for m in media))


class RunTest(unittest.TestCase):
    def test_a_short_run_scores_every_instrument_against_its_truth(self):
        r = run_v6(0.1, 13 * 3600.0, step=120.0)
        self.assertEqual(set(r['drawings']), {'configuration', 'mimir', 'ebpf', 'placement'})
        media = media_of(r['truth'])
        self.assertIn('gossip:memberlist', media)
        self.assertEqual(score(media, [r['drawings']['configuration']])['drawn'], score(media, [])['parties'])
        mimir = score(media, [r['drawings']['mimir']])
        self.assertEqual({x['medium'] for x in mimir['rows'] if x['drawn'] == 'node'},
                         {'queue:query-scheduler', 'queue:ruler-query-scheduler'})
        self.assertEqual(score(media, [r['drawings']['placement']])['drawn'], 0)  # one process per host in Tally


if __name__ == '__main__':
    unittest.main()
