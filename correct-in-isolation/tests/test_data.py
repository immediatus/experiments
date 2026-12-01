"""Checks that the stored data can be traced and refetched: every file in data/ is listed in the manifest with the
hash it has, its source, its terms and the commands that rebuild and check it; the sections can be pointed at a
refetched copy; the chart census is rendered with the Helm and Kubernetes versions it records; and a fetch script accepts only the
options it documents.

Run: python3 -m unittest discover -s tests
"""
import glob
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, '..', 'data')
sys.path[:0] = [os.path.join(HERE, '..', 'model'), DATA]

from datafiles import ENV, path
from fetch_charts import HELM_VERSION, KUBE_VERSION
from fetching import download, get_bytes, get_json, options
from measure import pareto_fit

with open(os.path.join(DATA, 'manifest.json'), encoding='utf-8') as f:
    MANIFEST = json.load(f)


class Manifest(unittest.TestCase):
    """Every stored file is listed, with its true hash and how to rebuild and check it."""

    def test_every_stored_file_is_listed_and_every_listed_file_exists(self):
        stored = {os.path.basename(p) for p in glob.glob(os.path.join(DATA, '*.json')) if not p.endswith('manifest.json')}
        self.assertEqual(stored, set(MANIFEST['files']))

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


class Pins(unittest.TestCase):
    """The census records the Helm and Kubernetes versions its fetcher pins."""

    def test_the_stored_census_was_rendered_with_the_pinned_versions(self):
        with open(os.path.join(DATA, 'chart_census.json'), encoding='utf-8') as f:
            census = json.load(f)
        self.assertTrue(census['helm'].startswith(HELM_VERSION), census['helm'])
        self.assertEqual(census['kube_version'], KUBE_VERSION)


class Fetching(unittest.TestCase):
    """The fetch scripts' HTTP helper, exercised on local files."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.src = os.path.join(self.dir, 'src.json')
        with open(self.src, 'w', encoding='utf-8') as f:
            json.dump({'a': 1}, f)
        self.url = 'file://' + self.src

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_reads_bytes_and_json(self):
        self.assertEqual(get_json(self.url), {'a': 1})
        self.assertEqual(json.loads(get_bytes(self.url)), {'a': 1})

    def test_download_writes_once_and_leaves_no_partial_file(self):
        dest = os.path.join(self.dir, 'copy.json')
        self.assertEqual(download(self.url, dest), dest)
        with open(dest, 'w', encoding='utf-8') as f:
            f.write('kept')
        download(self.url, dest)
        with open(dest, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'kept')
        self.assertFalse(os.path.exists(dest + '.part'))

    def test_a_missing_source_raises_after_its_tries(self):
        with self.assertRaises(OSError):
            get_bytes('file://' + os.path.join(self.dir, 'absent'), tries=1)


class Options(unittest.TestCase):
    """A fetch script accepts only the options it documents, so a mistyped option never starts a download."""

    def test_known_options_are_read(self):
        got = options(['--check', '--out', 'x.json'], 'usage', flags=('--check',), values=('--out',))
        self.assertEqual(got, {'--check': True, '--out': 'x.json'})
        self.assertEqual(options([], 'usage', flags=('--check',), values=('--out',)), {'--check': False, '--out': None})

    def test_help_prints_the_usage_and_stops(self):
        with self.assertRaises(SystemExit) as stop:
            options(['--help'], 'usage', flags=('--check',))
        self.assertEqual(stop.exception.code, 0)

    def test_an_unknown_option_or_a_missing_value_stops_before_any_work(self):
        for argv in (['--chekc'], ['extra'], ['--out']):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as stop:
                options(argv, 'usage', flags=('--check',), values=('--out',))
            self.assertEqual(stop.exception.code, 2)


class SurgeGrid(unittest.TestCase):
    """The grid's row at the stored baseline and floor is the same estimate as the fit on the stored surge sizes,
    so one configuration never shows two exponents."""

    def test_baseline_grid_row_equals_the_fit_on_stored_sizes(self):
        with open(os.path.join(DATA, 'function_surges.json'), encoding='utf-8') as f:
            d = json.load(f)
        for trig in ('all', 'http'):
            with self.subTest(trigger=trig):
                ks = [k for http, sizes in d['apps'] if trig == 'all' or http for k in sizes]
                fit = pareto_fit(ks)
                row = [r for r in d['grid'] if r['trigger'] == trig and r['window'] == d['window'] and r['floor'] == d['floor']][0]
                self.assertEqual(row['xmin'], round(fit['xmin'], 4))
                self.assertEqual(row['a'], round(fit['a'], 4))

    def test_baseline_grid_interval_equals_the_fit_rows(self):
        with open(os.path.join(DATA, 'function_surges.json'), encoding='utf-8') as f:
            d = json.load(f)
        with open(os.path.join(HERE, '..', 'expected', 'results.txt'), encoding='utf-8') as f:
            fits = {r.split(' | ')[1]: r for r in f.read().splitlines() if r.startswith('  fit | ')}
        for trig in ('all', 'http'):
            with self.subTest(trigger=trig):
                row = [r for r in d['grid'] if r['trigger'] == trig and r['window'] == d['window'] and r['floor'] == d['floor']][0]
                self.assertEqual('%.3f to %.3f' % (row['lo'], row['hi']), fits[trig].split(' | ')[6])


if __name__ == '__main__':
    unittest.main()
