"""Checks that the stored data can be traced and refetched: every file in data/ is listed in the manifest with the
hash it has, its source, its terms and the commands that rebuild and check it; the sections can be pointed at a
refetched copy; the HELM fetcher keeps to the releases the stored files came from; and the IETF check compares
ballots as the stored rows record them.

Run: python3 -m unittest discover -s tests
"""
import contextlib
import glob
import hashlib
import importlib
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, '..', 'data')
sys.path[:0] = [os.path.join(HERE, '..', 'model'), DATA]

from datafiles import ENV, path
from fetch_helm import SOURCES, within
from fetch_ietf import compare_rows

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
    """The HELM fetcher reads only the releases the stored files were built from."""

    def test_releases_after_the_pin_are_dropped_in_version_order(self):
        self.assertEqual(within(['v1.10.0', 'v1.2.0', 'v1.9.0', 'v1.13.0', 'v1.14.0'], 'v1.13.0'),
                         ['v1.2.0', 'v1.9.0', 'v1.10.0', 'v1.13.0'])

    def test_every_source_is_pinned(self):
        for name, src in SOURCES.items():
            self.assertRegex(src['until'], r'^v\d+\.\d+\.\d+$', name)


class Compare(unittest.TestCase):
    """The IETF check compares the ballots up to a year as multisets of stored rows."""

    def test_identical_rows_in_any_order_agree(self):
        a = [{'year': 2010, 'objections': 1}, {'year': 2011, 'objections': 0}]
        self.assertEqual(compare_rows(a, list(reversed(a)), 2024), (2, 0, 0))

    def test_later_years_are_ignored_and_changes_are_counted(self):
        stored = [{'year': 2010, 'objections': 1}, {'year': 2011, 'objections': 0}]
        fresh = [{'year': 2010, 'objections': 2}, {'year': 2011, 'objections': 0}, {'year': 2026, 'objections': 3}]
        self.assertEqual(compare_rows(stored, fresh, 2024), (1, 1, 1))


class CommandLine(unittest.TestCase):
    """Each fetch script reads its command line before it opens a connection: --help prints its usage and exits 0,
    and an option it does not document exits 2, so a mistyped --check never starts a download."""

    def test_no_fetch_script_downloads_on_help_or_a_mistyped_option(self):
        def no_network(*args, **kwargs):
            raise AssertionError('a download started')
        for name in ('fetch_helm', 'fetch_ietf', 'fetch_rust_rfcs'):
            module = importlib.import_module(name)
            for argv, code in ((['--help'], 0), (['--chekc'], 2), (['--out'], 2)):
                with self.subTest(script=name, argv=argv), mock.patch('urllib.request.urlopen', no_network), \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as stop:
                    module.main(argv)
                self.assertEqual(stop.exception.code, code)


if __name__ == '__main__':
    unittest.main()
