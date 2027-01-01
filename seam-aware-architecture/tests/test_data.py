"""Checks that the stored data can be traced and refetched: every file in data/ is listed in the manifest with the
hash it has, its source, its terms and the commands that rebuild and check it; the sections can be pointed at a
refetched copy; the Mimir fetcher's pins are the ones the stored files record; and the realised incidence of the
stored files is the one the series reports.

Run: python3 -m unittest discover -s tests
"""
import glob
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, '..', 'data')
sys.path[:0] = [os.path.join(HERE, '..', 'model'), DATA, os.path.join(HERE, '..', '..', 'tools')]

import cli  # noqa: E402
import fetch_mimir  # noqa: E402
import fetch_readwrite  # noqa: E402
from datafiles import ENV, path  # noqa: E402
from incidence.mimir import realise  # noqa: E402

with open(os.path.join(DATA, 'manifest.json'), encoding='utf-8') as f:
    MANIFEST = json.load(f)


def stored(name):
    with open(os.path.join(DATA, name), encoding='utf-8') as f:
        return json.load(f)


class Manifest(unittest.TestCase):
    """Every stored file is listed, with its true hash and how to rebuild and check it."""

    def test_every_stored_file_is_listed_and_every_listed_file_exists(self):
        files = {os.path.basename(p) for p in glob.glob(os.path.join(DATA, '*.json')) if not p.endswith('manifest.json')}
        self.assertEqual(files, set(MANIFEST['files']))

    def test_hashes_and_sizes_match(self):
        for name, entry in MANIFEST['files'].items():
            with open(os.path.join(DATA, name), 'rb') as f:
                blob = f.read()
            self.assertEqual(hashlib.sha256(blob).hexdigest(), entry['sha256'], name)
            self.assertEqual(len(blob), entry['bytes'], name)

    def test_each_entry_names_its_source_terms_and_commands(self):
        for name, entry in MANIFEST['files'].items():
            for key in ('source', 'retrieved', 'terms', 'build', 'check'):
                self.assertTrue(entry.get(key), '%s lacks %s' % (name, key))
            script = entry['build'].split()[1]
            if script.endswith('.py'):
                self.assertTrue(os.path.exists(os.path.join(HERE, '..', script)), script)


class Folder(unittest.TestCase):
    """The sections read data/ unless the environment names another folder."""

    def test_the_default_is_the_stored_folder(self):
        self.assertEqual(os.path.realpath(path('x.json', {})), os.path.realpath(os.path.join(DATA, 'x.json')))

    def test_the_environment_redirects_every_file(self):
        self.assertEqual(path('x.json', {ENV: '/tmp/fresh'}), os.path.join('/tmp/fresh', 'x.json'))


class Out(unittest.TestCase):
    """--out names a folder that need not exist yet: each fetcher writes through the repository's write_text, which
    creates it before writing (tools/tests/test_cli.py)."""

    def test_each_fetcher_writes_through_write_text(self):
        for fetcher in (fetch_mimir, fetch_readwrite):
            with self.subTest(fetcher=fetcher.__name__):
                self.assertIs(fetcher.write_text, cli.write_text)


class Pins(unittest.TestCase):
    """The fetcher and the stored files name one release, one commit and one manifest."""

    def test_the_check_names_only_the_stored_files_a_rebuild_changes(self):
        files = {n: stored(n) for n in ('mimir_modules.json', 'mimir_workloads.json')}
        self.assertEqual(fetch_mimir.stale(files), [])
        files['mimir_modules.json'] = dict(files['mimir_modules.json'], tag='v0.0.0')
        self.assertEqual(fetch_mimir.stale(files), ['mimir_modules.json'])

    def test_the_stored_files_record_the_fetchers_pin(self):
        for name in ('mimir_modules.json', 'mimir_workloads.json', 'mimir_roles.json'):
            d = stored(name)
            self.assertEqual((d['tag'], d['commit']), (fetch_mimir.TAG, fetch_mimir.COMMIT), name)
        self.assertEqual(stored('mimir_workloads.json')['source'], fetch_mimir.MANIFEST)
        self.assertEqual(stored('mimir_modules.json')['source'], fetch_mimir.MODULES)

    def test_every_role_names_a_module_of_the_release(self):
        known = set(stored('mimir_modules.json')['names'].values())
        self.assertEqual([r['module'] for r in stored('mimir_roles.json')['rows'] if r['module'] not in known], [])

    def test_every_citation_is_a_pin(self):
        roles = stored('mimir_roles.json')
        pins = {(p['path'], p['line'], p['token']) for p in roles['pins']}
        for r in roles['rows']:
            for c in [r['cite']] + ([r['only_cite']] if 'only_cite' in r else []):
                self.assertIn((c['path'], c['line'], c['token']), pins)
        self.assertEqual({p[0] for p in pins}, set(roles['file_sha256']))

    def test_every_ring_consequence_is_cited_by_pins(self):
        roles = stored('mimir_roles.json')
        pins = {(p['path'], p['line'], p['token']) for p in roles['pins']}
        for r in roles['ring_consequences']:
            self.assertGreater(len(r['cite']), 0)
            for c in r['cite']:
                self.assertIn((c['path'], c['line'], c['token']), pins)

    def test_every_limit_reader_is_cited_by_a_pin(self):
        roles = stored('mimir_roles.json')
        pins = {(p['path'], p['line'], p['token']) for p in roles['pins']}
        for r in roles['limit_readers']:
            for c in r['cite']:
                self.assertIn((c['path'], c['line'], c['token']), pins)


class Realised(unittest.TestCase):
    """The stored files give the incidence the series reports."""

    @classmethod
    def setUpClass(cls):
        cls.r = realise(path)
        cls.rows = {x['medium']: x for x in cls.r['compare']}

    def test_twenty_two_media_and_twenty_one_seams(self):
        self.assertEqual((len(self.rows), sum(x['seam'] for x in self.rows.values())), (22, 21))

    def test_the_blocks_bucket(self):
        b = self.rows['bucket:blocks-bucket']
        self.assertEqual((b['logical'], b['instance'], b['drawn']), (5, 19, 'node'))
        self.assertEqual(b['missing'], ['querier', 'ruler-querier'])

    def test_the_ruler_reaches_no_blocks_and_one_shared_cache(self):
        self.assertNotIn('ruler', self.rows['bucket:blocks-bucket']['parties_realised'])
        self.assertIn('ruler', self.rows['cache:memcached-metadata']['parties_realised'])

    def test_the_frontends_offsets_reader_has_no_partition_ring(self):
        self.assertEqual(self.r['starved'], [('query-frontend-topic-offsets-reader', 'ingester-partitions-ring',
                                               ['query-frontend', 'ruler-query-frontend'])])

    def test_the_one_orphaned_limit_is_the_querier_shard(self):
        self.assertEqual(self.r['orphaned'], [('max_queriers_per_tenant', ['query-scheduler', 'ruler-query-scheduler'])])

    def test_drawn_kinds(self):
        seams = [x for x in self.rows.values() if x['seam']]
        counts = {k: sum(x['drawn'] == k for x in seams) for k in ('node', 'edges', 'absent')}
        self.assertEqual(counts, {'node': 2, 'edges': 1, 'absent': 18})


if __name__ == '__main__':
    unittest.main()
