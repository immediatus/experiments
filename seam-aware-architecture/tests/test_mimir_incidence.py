"""Typed incidence of components on media: module closure AND enabling flag, identity from flags, and the arity
incidence.compare.by_medium reads off it."""
import unittest

import model_path  # noqa: F401
from incidence.compare import by_medium
from incidence.incidence import incidence, medium_id, normalise
from incidence.mimir import orphaned_limits, roles_text, starved_ring_readers

CITE = {'path': 'x.go', 'line': 1, 'token': 'x'}


def row(module, kind, role, identity, **kw):
    r = {'module': module, 'kind': kind, 'role': role, 'subrole': kw.pop('subrole', None),
         'enabled_by': kw.pop('enabled_by', None), 'identity': identity, 'cite': CITE}
    r.update(kw)
    return r


BUCKET = [{'flag': '-blocks-storage.gcs.bucket-name'}]
META = [{'flag': '-blocks-storage.bucket-store.metadata-cache.memcached.addresses'}]
RULES_CACHE = [{'flag': '-ruler-storage.cache.memcached.addresses'}]

COMPONENTS = {
    'querier': {'target': 'querier', 'replicas': 6,
                'args': {'-blocks-storage.gcs.bucket-name': 'blocks-bucket',
                         '-blocks-storage.bucket-store.metadata-cache.memcached.addresses':
                             'dnssrvnoa+memcached-metadata.default.svc.cluster.local.:11211'}},
    'ruler': {'target': 'ruler', 'replicas': 2,
              'args': {'-blocks-storage.gcs.bucket-name': 'blocks-bucket',
                       '-ruler-storage.cache.memcached.addresses':
                           'dnssrvnoa+memcached-metadata.default.svc.cluster.local.:11211'}},
    'store-gateway': {'target': 'store-gateway', 'replicas': 3,
                      'args': {'-blocks-storage.gcs.bucket-name': 'blocks-bucket',
                               '-blocks-storage.bucket-store.metadata-cache.memcached.addresses':
                                   'dnssrvnoa+memcached-metadata.default.svc.cluster.local.:11211',
                               '-blocks-storage.bucket-store.chunks-cache.memcached.addresses':
                                   'dnssrvnoa+memcached.default.svc.cluster.local.:11211'}},
    'query-frontend': {'target': 'query-frontend', 'replicas': 2, 'args': {'-ingest-storage.enabled': 'true'}},
}
CLOSURES = {'querier': {'querier', 'store-queryable'}, 'ruler': {'ruler', 'ruler-storage'},
            'store-gateway': {'store-gateway'}, 'query-frontend': {'query-frontend', 'memberlist-kv'}}
ROLES = [
    row('store-queryable', 'bucket', 'read', BUCKET),
    row('store-queryable', 'cache', 'read', META),
    row('store-queryable', 'cache', 'write', META),
    row('store-gateway', 'bucket', 'read', BUCKET),
    row('store-gateway', 'cache', 'read', META),
    row('store-gateway', 'cache', 'read', [{'flag': '-blocks-storage.bucket-store.chunks-cache.memcached.addresses'}]),
    row('ruler-storage', 'cache', 'read', RULES_CACHE),
    row('memberlist-kv', 'gossip', 'read', [{'flag': '-memberlist.join'}], lazy=True),
    row('query-frontend', 'ring', 'read', [{'flag': '-ingester.partition-ring.prefix', 'default': 'collectors/'},
                                           {'const': 'ingester-partitions'}],
        enabled_by={'flag': '-ingest-storage.enabled', 'value': 'true'}, requires=['-memberlist.join']),
    row('usage-stats', 'bucket', 'write', BUCKET, subrole='seed', only_targets=['querier', 'store-gateway']),
]


class Incidence(unittest.TestCase):
    def setUp(self):
        self.dropped = []
        self.inc = incidence(COMPONENTS, CLOSURES | {'querier': CLOSURES['querier'] | {'usage-stats'},
                                                     'ruler': CLOSURES['ruler'] | {'usage-stats'}},
                             ROLES, self.dropped)

    def test_a_flag_without_its_module_is_no_incidence(self):
        self.assertNotIn(('ruler', 'bucket:blocks-bucket'), self.inc)

    def test_a_module_without_its_flag_is_no_incidence(self):
        self.assertNotIn(('query-frontend', 'gossip:'), {k for k in self.inc if k[0] == 'query-frontend'})
        self.assertEqual([k for k in self.inc if k[0] == 'query-frontend'], [])

    def test_a_required_flag_absent_is_recorded_as_dropped(self):
        reasons = {(d['component'], d['module'], d['reason']) for d in self.dropped}
        self.assertIn(('query-frontend', 'query-frontend', '-memberlist.join absent'), reasons)

    def test_a_lazy_module_that_never_connects_is_not_dropped(self):
        self.assertNotIn('memberlist-kv', {d['module'] for d in self.dropped})

    def test_identity_separates_two_caches(self):
        self.assertIn(('store-gateway', 'cache:memcached-metadata'), self.inc)
        self.assertIn(('store-gateway', 'cache:memcached'), self.inc)

    def test_one_cache_shared_across_subsystems_is_one_medium(self):
        self.assertIn(('ruler', 'cache:memcached-metadata'), self.inc)
        self.assertIn(('querier', 'cache:memcached-metadata'), self.inc)

    def test_read_and_write_are_both_kept(self):
        self.assertEqual(set(self.inc[('querier', 'cache:memcached-metadata')]), {'read', 'write'})

    def test_subroles_are_kept_under_their_role(self):
        self.assertEqual(self.inc[('querier', 'bucket:blocks-bucket')]['write'], {'seed'})

    def test_a_plain_row_is_kept_beside_subroles(self):
        self.assertEqual(self.inc[('querier', 'bucket:blocks-bucket')]['read'], {''})

    def test_only_targets_limits_a_row(self):
        self.assertNotIn('write', self.inc.get(('ruler', 'bucket:blocks-bucket'), {}))

    def test_instance_arity_sums_copies(self):
        m = by_medium(self.inc, {n: c['replicas'] for n, c in COMPONENTS.items()})['cache:memcached-metadata']
        self.assertEqual((m['logical'], m['instance']), (3, 11))
        self.assertEqual(sorted(m['parties']), ['querier', 'ruler', 'store-gateway'])



class OrphanedLimits(unittest.TestCase):
    """A per-tenant limit is orphaned when every component that runs its reading module dropped the overrides."""

    LIMITS = [{'limit': 'x', 'module': 'm'}]
    CLOSURES = {'a': {'m'}, 'b': {'m', 'n'}, 'c': {'n'}}

    @staticmethod
    def drop(component):
        return {'component': component, 'module': 'runtime-config', 'kind': 'overrides', 'role': 'read'}

    def test_every_reader_without_the_file_orphans_the_limit(self):
        self.assertEqual(orphaned_limits(self.LIMITS, self.CLOSURES, [self.drop('a'), self.drop('b')]),
                         [('x', ['a', 'b'])])

    def test_one_reader_with_the_file_keeps_the_limit(self):
        self.assertEqual(orphaned_limits(self.LIMITS, self.CLOSURES, [self.drop('a')]), [])

    def test_a_limit_no_component_reads_is_not_orphaned(self):
        self.assertEqual(orphaned_limits([{'limit': 'y', 'module': 'z'}], self.CLOSURES, [self.drop('a')]), [])



class StarvedRingReaders(unittest.TestCase):
    """A module that reads a ring is starved when every component running it dropped its read of that ring."""

    ENTRIES = [{'reader_module': 'r', 'ring_module': 'ring-x'}]
    CLOSURES = {'a': {'r', 'ring-x'}, 'b': {'r', 'ring-x'}, 'c': {'ring-x'}}

    @staticmethod
    def drop(component, module='ring-x'):
        return {'component': component, 'module': module, 'kind': 'ring', 'role': 'read'}

    def test_every_reader_without_the_ring_is_starved(self):
        self.assertEqual(starved_ring_readers(self.ENTRIES, self.CLOSURES, [self.drop('a'), self.drop('b')]),
                         [('r', 'ring-x', ['a', 'b'])])

    def test_one_reader_with_the_ring_is_not_starved(self):
        self.assertEqual(starved_ring_readers(self.ENTRIES, self.CLOSURES, [self.drop('a')]), [])

    def test_dropping_another_ring_does_not_count(self):
        self.assertEqual(starved_ring_readers(self.ENTRIES, self.CLOSURES, [self.drop('a', 'ring-y'), self.drop('b', 'ring-y')]),
                         [])


class Text(unittest.TestCase):
    def test_plain_and_subroled_incidences_both_print(self):
        self.assertEqual(roles_text({'read': {'', 'seed'}, 'write': {'append', 'delete'}, 'control': {''}}),
                         'r+r(seed)+w(append,delete)+c')


class Identity(unittest.TestCase):
    def test_addresses_normalise_to_the_service(self):
        self.assertEqual(normalise('dnssrvnoa+memcached-frontend.default.svc.cluster.local.:11211'), 'memcached-frontend')
        self.assertEqual(normalise('dns:///ruler-query-frontend-headless.default.svc.cluster.local.:9095'),
                         'ruler-query-frontend')
        self.assertEqual(normalise('query-scheduler-discovery.default.svc.cluster.local.:9095'), 'query-scheduler')
        self.assertEqual(normalise('blocks-bucket'), 'blocks-bucket')
        self.assertEqual(normalise('partition-ingesters/'), 'partition-ingesters/')

    def test_self_identity_is_the_component(self):
        r = row('query-scheduler', 'queue', 'control', [{'self': True}])
        self.assertEqual(medium_id(r, 'ruler-query-scheduler', {}), 'queue:ruler-query-scheduler')

    def test_a_default_fills_an_absent_flag(self):
        r = row('ruler', 'ring', 'write', [{'flag': '-ruler.ring.prefix', 'default': 'rulers/'}, {'const': 'ring'}])
        self.assertEqual(medium_id(r, 'ruler', {}), 'ring:rulers/ring')

    def test_a_required_flag_absent_gives_none(self):
        self.assertIsNone(medium_id(row('m', 'bucket', 'read', BUCKET), 'c', {}))


if __name__ == '__main__':
    unittest.main()
