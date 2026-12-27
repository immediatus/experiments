"""The census of Mimir's default changes (Part 2): parsing the CHANGELOG and the flag-prefix rule.

Run: python3 -m unittest discover -s tests -p test_changelog.py
"""
import json
import unittest

import model_path  # noqa: F401
from datafiles import path
from incidence.changelog import MEDIA, OTHER, agreement, census, flag_pairs, flags_named, limit_flags, parse, prefix_medium, tally

SAMPLE = """# Changelog

## main / unreleased

### Grafana Mimir

* [CHANGE] Ingester: change the default of `-ingester.ring.heartbeat-period` to 1m. #900

## 2.1.0

### Grafana Mimir

* [CHANGE] Querier: reduce the default of `-querier.max-concurrent` to 8. #101
  The old value can be restored.
  * Important: roll out queriers before query-frontends.
* [FEATURE] Ruler: a new default thing. #102
* [CHANGE] Distributor: remove a deprecated flag. #103

### Jsonnet

* [CHANGE] Set `-blocks-storage.bucket-store.sync-interval` default to 5m. #104 #105

### Mimirtool

* [CHANGE] Default output is now JSON. #106

## 2.0.10

### Grafana Mimir

* [CHANGE] Memcached: raise the default `-blocks-storage.bucket-store.chunks-cache.memcached.timeout`. #99
"""


class Parse(unittest.TestCase):
    def setUp(self):
        self.entries = parse(SAMPLE)

    def test_every_top_level_bullet_is_one_entry_with_its_release_and_section(self):
        got = [(e['release'], e['section'], e['tag']) for e in self.entries]
        self.assertEqual(got, [
            ('main', 'Grafana Mimir', 'CHANGE'),
            ('2.1.0', 'Grafana Mimir', 'CHANGE'), ('2.1.0', 'Grafana Mimir', 'FEATURE'),
            ('2.1.0', 'Grafana Mimir', 'CHANGE'), ('2.1.0', 'Jsonnet', 'CHANGE'),
            ('2.1.0', 'Mimirtool', 'CHANGE'), ('2.0.10', 'Grafana Mimir', 'CHANGE')])

    def test_continuation_lines_and_sub_bullets_belong_to_their_entry(self):
        text = self.entries[1]['text']
        self.assertIn('The old value can be restored.', text)
        self.assertIn('roll out queriers before query-frontends', text)

    def test_pull_requests_are_collected(self):
        self.assertEqual(self.entries[4]['prs'], [104, 105])

    def test_the_census_keeps_released_changes_of_the_binary_and_jsonnet_that_mention_a_default(self):
        got = [(e['release'], e['prs']) for e in census(self.entries, upto='3.2.7')]
        self.assertEqual(got, [('2.1.0', [101]), ('2.1.0', [104, 105]), ('2.0.10', [99])])

    def test_the_census_stops_at_the_pinned_release(self):
        self.assertEqual([e['release'] for e in census(self.entries, upto='2.0.10')], ['2.0.10'])


class Flags(unittest.TestCase):
    def test_flags_are_the_backquoted_dotted_names(self):
        self.assertEqual(flags_named('change `-querier.max-concurrent` and `foo` and `-a.b-c.d=3s`'),
                         ['-querier.max-concurrent', '-a.b-c.d'])

    def test_the_prefix_rule_maps_flags_to_medium_kinds(self):
        cases = {
            '-ingester.ring.heartbeat-period': 'ring',
            '-blocks-storage.bucket-store.chunks-cache.memcached.timeout': 'cache',
            '-blocks-storage.bucket-store.sync-interval': 'bucket',
            '-memberlist.packet-dial-timeout': 'gossip',
            '-ingest-storage.kafka.write-timeout': 'topic',
            '-query-scheduler.max-outstanding-requests-per-tenant': 'queue',
            '-ingester.max-global-series-per-user': 'overrides',
            '-querier.max-concurrent': None,
        }
        limits = frozenset({'-ingester.max-global-series-per-user'})
        for flag, kind in cases.items():
            with self.subTest(flag=flag):
                self.assertEqual(prefix_medium(flag, limits), kind)

    def test_a_limit_is_known_only_from_the_registered_limit_flags(self):
        self.assertIsNone(prefix_medium('-ingester.max-global-series-per-user', frozenset()))

    def test_tsdb_settings_are_local_except_shipping(self):
        self.assertIsNone(prefix_medium('-blocks-storage.tsdb.head-compaction-interval', frozenset()))
        self.assertEqual(prefix_medium('-blocks-storage.tsdb.ship-interval', frozenset()), 'bucket')


GO = """
const (
	RequestRateFlag = "distributor.request-rate-limit"
)

func (l *Limits) RegisterFlags(f *flag.FlagSet) {
	f.Float64Var(&l.RequestRate, RequestRateFlag, 0, "Per-tenant rate.")
	f.IntVar(&l.IngestionTenantShardSize, "distributor.ingestion-tenant-shard-size", 0, "Shard size.")
	f.Var(&l.DropLabels, "distributor.drop-label", "Labels.")
	f.IntVar(&cfg.Other, "not.a-limit", 0, "Not on the limits struct.")
}
"""


class Limits(unittest.TestCase):
    def test_limit_flags_are_the_flags_registered_on_the_limits_struct_with_constants_resolved(self):
        self.assertEqual(limit_flags(GO), frozenset({
            '-distributor.request-rate-limit', '-distributor.ingestion-tenant-shard-size',
            '-distributor.drop-label'}))


FACTS = {'entries': [
    {'id': 'a', 'release': '2.0.0', 'flags': ['-x.ring.y'], 'prefix_media': ['ring']},
    {'id': 'b', 'release': '2.0.0', 'flags': ['-q.max'], 'prefix_media': []},
    {'id': 'c', 'release': '2.1.0', 'flags': [], 'prefix_media': []},
    {'id': 'd', 'release': '2.1.0', 'flags': ['-memberlist.z'], 'prefix_media': ['gossip']},
]}
REVIEW = {'entries': {
    'a': {'medium': 'ring', 'b_change': False, 'order': False, 'cond': True},
    'b': {'medium': 'queue', 'b_change': False, 'order': False, 'cond': False},
    'c': {'medium': 'component', 'b_change': False, 'order': True, 'cond': False},
    'd': {'medium': 'gossip', 'b_change': True, 'order': False, 'cond': False},
}}


class Cairn(unittest.TestCase):
    def test_media_entries_split_into_inside_changed_with_b_fixed_and_b_changed(self):
        t = tally(FACTS, REVIEW)
        self.assertEqual((t['entries'], t['media'], t['inside_b_fixed'], t['b_changed']), (4, 3, 2, 1))
        self.assertEqual((t['order'], t['cond']), (1, 1))
        self.assertEqual(t['by_medium'], {'gossip': 1, 'queue': 1, 'ring': 1})
        self.assertEqual(t['by_release'], {'2.0.0': (2, 2), '2.1.0': (2, 1)})

    def test_stated_conditions_are_counted_on_media_and_on_inherited_defaults(self):
        review = {'entries': dict(REVIEW['entries'], d=dict(REVIEW['entries']['d'], cond=True),
                                  c=dict(REVIEW['entries']['c'], cond=True))}
        t = tally(FACTS, review)
        self.assertEqual((t['cond'], t['cond_media'], t['cond_inherited']), (3, 2, 1))

    def test_an_entry_without_a_review_is_an_error(self):
        with self.assertRaises(KeyError):
            tally({'entries': FACTS['entries'] + [{'id': 'e', 'release': '2.2.0', 'flags': [], 'prefix_media': []}]},
                  REVIEW)


class Agreement(unittest.TestCase):
    def test_agreement_is_read_on_entries_that_name_a_flag(self):
        a = agreement(FACTS, REVIEW)
        # a, b, d name flags; the prefix rule calls a and d media, the reading a, b and d
        self.assertEqual(a['n'], 3)
        self.assertAlmostEqual(a['observed'], 2 / 3)
        # chance: prefix yes 2/3, reading yes 1, so expected agreement 2/3 and kappa 0
        self.assertAlmostEqual(a['kappa'], 0.0)
        self.assertEqual(a['kind_agree'], (2, 2))

    def test_the_pairs_are_the_prefix_call_and_the_reading_per_entry_that_names_a_flag(self):
        self.assertEqual(sorted(flag_pairs(FACTS, REVIEW)), [(False, True), (True, True), (True, True)])


class StoredCensus(unittest.TestCase):
    def setUp(self):
        with open(path('mimir_changelog.json'), encoding='utf-8') as f:
            self.facts = json.load(f)
        with open(path('mimir_defaults_review.json'), encoding='utf-8') as f:
            self.review = json.load(f)

    def test_every_census_entry_has_exactly_one_classification(self):
        self.assertEqual(sorted(e['id'] for e in self.facts['entries']), sorted(self.review['entries']))

    def test_classifications_use_the_rubric_values(self):
        for i, r in self.review['entries'].items():
            with self.subTest(entry=i):
                self.assertIn(r['medium'], MEDIA + OTHER)
                self.assertEqual({type(r[k]) for k in ('b_change', 'order', 'cond')}, {bool})
                self.assertFalse(r['b_change'] and r['medium'] not in MEDIA)
                self.assertTrue(r['note'])

if __name__ == '__main__':
    unittest.main()
