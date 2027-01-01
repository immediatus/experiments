"""zenodo_release packs one experiment with the shared tools it imports and publishes it as a Zenodo version."""
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import zenodo_release as zr  # noqa: E402

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def _write(path, text=''):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def _repo(d):
    """A repository with two experiments and four tools: alpha imports results (which imports helper) and its
    own module named svg, which shadows the tool of that name; beta imports lint."""
    _write(os.path.join(d, 'LICENSE'), 'Apache License\n')
    _write(os.path.join(d, 'tools', 'results.py'), 'import os\nfrom helper import util\n')
    _write(os.path.join(d, 'tools', 'helper.py'), 'def util():\n    return 1\n')
    _write(os.path.join(d, 'tools', 'svg.py'), '')
    _write(os.path.join(d, 'tools', 'lint.py'), '')
    meta = {'title': 'Alpha: a test series', 'slug': 'alpha', 'blog': 'https://example.org',
            'posts': [{'part': 1, 'title': 'One', 'url': 'https://example.org/blog/one/'}],
            'python': '>=3.10', 'dependencies': [],
            'zenodo': {'description': 'The alpha experiment.', 'creators': [{'name': 'Doe, Jane'}],
                       'keywords': ['testing'], 'license': 'Apache-2.0'}}
    _write(os.path.join(d, 'alpha', 'experiment.json'), json.dumps(meta))
    _write(os.path.join(d, 'alpha', 'reproduce.py'), 'import sys\nfrom results import x\n')
    _write(os.path.join(d, 'alpha', 'model', 'svg.py'), '')
    _write(os.path.join(d, 'alpha', 'model', 'core.py'), 'import svg\nimport math\n')
    _write(os.path.join(d, 'alpha', '__pycache__', 'core.cpython-312.pyc'), 'x')
    _write(os.path.join(d, 'alpha', 'RELEASE_NOTES.md'), '# Release notes\n\n## v1.0 (2026-11-30)\n\n- First.\n')
    _write(os.path.join(d, 'beta', 'experiment.json'), json.dumps(dict(meta, slug='beta')))
    _write(os.path.join(d, 'beta', 'reproduce.py'), 'import lint\n')
    return d


class Tag(unittest.TestCase):

    def test_a_release_tag_names_the_series_and_version(self):
        self.assertEqual(zr.parse_tag('adoption-mechanics-v1.0'), ('adoption-mechanics', '1.0'))
        self.assertEqual(zr.parse_tag('refs/tags/beta-v2.13'), ('beta', '2.13'))

    def test_other_tags_are_refused(self):
        for tag in ('v1.0', 'alpha-1.0', 'alpha-v1', 'alpha-v1.0-rc1', ''):
            with self.assertRaises(ValueError):
                zr.parse_tag(tag)


class Dependencies(unittest.TestCase):

    def test_imported_tools_are_found_with_what_they_import(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(zr.tool_dependencies(_repo(d), 'alpha'), ['helper.py', 'results.py'])

    def test_a_module_the_folder_defines_shadows_the_tool(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertNotIn('svg.py', zr.tool_dependencies(_repo(d), 'alpha'))

    def test_each_series_gets_only_its_own_tools(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(zr.tool_dependencies(_repo(d), 'beta'), ['lint.py'])

    def test_a_module_inside_a_package_does_not_shadow_a_tool(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            _write(os.path.join(d, 'beta', 'model', 'pkg', '__init__.py'), '')
            _write(os.path.join(d, 'beta', 'model', 'pkg', 'lint.py'), '')  # imported as pkg.lint, never as lint
            self.assertEqual(zr.tool_dependencies(d, 'beta'), ['lint.py'])

    def test_a_package_the_folder_defines_shadows_the_tool(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            _write(os.path.join(d, 'beta', 'model', 'lint', '__init__.py'), '')
            self.assertEqual(zr.tool_dependencies(d, 'beta'), [])

    def test_a_tool_imported_from_the_tools_package_is_found(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            _write(os.path.join(d, 'beta', 'reproduce.py'), 'from tools import lint, svg\n')
            self.assertEqual(zr.tool_dependencies(d, 'beta'), ['lint.py', 'svg.py'])


class OutsideGit(unittest.TestCase):

    def test_a_publish_outside_a_git_checkout_is_refused_before_anything_is_built(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            with self.assertRaises(SystemExit) as caught:
                zr.main(['alpha-v1.0', '--repo', _repo(d), '--out', out])
            self.assertIn('not a git checkout', str(caught.exception))
            self.assertEqual(os.listdir(out), [])


class Citation(unittest.TestCase):

    def test_names_with_yaml_syntax_are_quoted(self):
        meta = {'title': 'T', 'blog': 'https://example.org',
                'zenodo': {'creators': [{'name': "O'Neil: #1, Ann"}, {'name': 'Plain "Team" - x'}], 'license': 'MIT'}}
        text = zr._citation(meta, 'alpha', '1.0')
        self.assertIn('  - family-names: "O\'Neil: #1"\n    given-names: "Ann"\n', text)
        self.assertIn('  - name: "Plain \\"Team\\" - x"\n', text)
        self.assertIn('license: "MIT"\n', text)


class Archive(unittest.TestCase):

    def test_the_archive_holds_the_folder_its_tools_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            for build in ('p/PGenerated/x.cs', 'p/PCheckerOutput/BugFinding/t.txt', 'p/obj/a.dll', 'tla/states/s.st'):
                _write(os.path.join(d, 'alpha', build), 'build output')
            path = zr.build_archive(_repo(d), 'alpha', '1.0', out, files=None)
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
            root = 'alpha-v1.0/'
            self.assertEqual(os.path.basename(path), 'alpha-v1.0.zip')
            for want in ('alpha/experiment.json', 'alpha/reproduce.py', 'alpha/model/core.py',
                         'tools/results.py', 'tools/helper.py', 'LICENSE', 'README.md', 'CITATION.cff'):
                self.assertIn(root + want, names)
            self.assertFalse([n for n in names if 'beta' in n or '__pycache__' in n or n.endswith('lint.py')])
            self.assertFalse([n for n in names if 'build output' in n or '/p/' in n or '/tla/' in n], names)

    def test_the_citation_carries_each_creators_orcid(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            repo = _repo(d)
            meta_path = os.path.join(repo, 'alpha', 'experiment.json')
            with open(meta_path, encoding='utf-8') as f:
                meta = json.load(f)
            meta['zenodo']['creators'] = [{'name': 'Doe, Jane', 'orcid': '0009-0000-3281-2191'}, {'name': 'Roe, Rick'}]
            _write(meta_path, json.dumps(meta))
            with zipfile.ZipFile(zr.build_archive(repo, 'alpha', '1.0', out, files=None)) as z:
                cff = z.read('alpha-v1.0/CITATION.cff').decode('utf-8')
            self.assertIn('  - family-names: "Doe"\n    given-names: "Jane"\n    orcid: "https://orcid.org/0009-0000-3281-2191"\n', cff)
            self.assertIn('  - family-names: "Roe"\n    given-names: "Rick"\nlicense:', cff)

    def test_a_tracked_file_list_limits_the_folder(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            repo = _repo(d)
            _write(os.path.join(repo, 'alpha', 'scratch.txt'), 'local only')
            tracked = ['alpha/experiment.json', 'alpha/reproduce.py', 'alpha/model/core.py', 'alpha/model/svg.py']
            with zipfile.ZipFile(zr.build_archive(repo, 'alpha', '1.0', out, files=tracked)) as z:
                self.assertNotIn('alpha-v1.0/alpha/scratch.txt', z.namelist())

    def test_the_archive_is_the_same_bytes_when_built_twice(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as a, \
                tempfile.TemporaryDirectory() as b:
            repo = _repo(d)
            with open(zr.build_archive(repo, 'alpha', '1.0', a, files=None), 'rb') as f1, \
                    open(zr.build_archive(repo, 'alpha', '1.0', b, files=None), 'rb') as f2:
                self.assertEqual(f1.read(), f2.read())


NOTES = """# Release notes

## Unreleased

- Not yet.

## v1.1 (2026-12-15)

Corrects one number.

- **T12** moves from 0.31 to `0.32`, see [the post](https://example.org/blog/one/).
- Tests: 324.

## v1.0 (2026-11-30)

- First release.
"""


class ReleaseNotes(unittest.TestCase):

    def test_the_section_of_the_version_is_taken(self):
        with tempfile.TemporaryDirectory() as d:
            repo = _repo(d)
            _write(os.path.join(repo, 'alpha', 'RELEASE_NOTES.md'), NOTES)
            notes = zr.release_notes(repo, 'alpha', '1.1')
        self.assertTrue(notes.startswith('Corrects one number.'))
        self.assertIn('Tests: 324.', notes)
        self.assertNotIn('First release', notes)
        self.assertNotIn('Not yet', notes)

    def test_a_version_without_notes_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            repo = _repo(d)
            os.remove(os.path.join(repo, 'alpha', 'RELEASE_NOTES.md'))
            with self.assertRaises(ValueError):
                zr.release_notes(repo, 'alpha', '1.0')
            _write(os.path.join(repo, 'alpha', 'RELEASE_NOTES.md'), NOTES)
            with self.assertRaises(ValueError):
                zr.release_notes(repo, 'alpha', '2.0')

    def test_notes_become_the_html_zenodo_shows(self):
        html = zr.notes_html('Corrects one number.\n\n- **T12** moves to `0.32`, see [the post](https://e.org/a).\n'
                             '- Tests: 3 < 4.\n')
        self.assertEqual(html, '<p>Corrects one number.</p><ul><li><strong>T12</strong> moves to <code>0.32</code>, '
                               'see <a href="https://e.org/a">the post</a>.</li><li>Tests: 3 &lt; 4.</li></ul>')

    def test_code_blocks_are_kept_verbatim(self):
        html = zr.notes_html('Run it:\n\n```bash\npython3 a/reproduce.py --check   # prints "identical"\n  x < y\n```\n')
        self.assertEqual(html, '<p>Run it:</p><pre><code>python3 a/reproduce.py --check   # prints &quot;identical&quot;\n'
                               '  x &lt; y</code></pre>')

    def test_every_release_carries_the_commands_that_reproduce_it(self):
        block = zr.reproduce_block('alpha', '1.1', 'https://github.com/x/experiments')
        for want in ('unzip alpha-v1.1.zip', 'cd alpha-v1.1', 'python3 alpha/reproduce.py --check',
                     'python3 alpha/reproduce.py --simulation',
                     'python3 alpha/reproduce.py --figures --check', 'PYTHONHASHSEED=1',
                     'git clone https://github.com/x/experiments', 'git checkout alpha-v1.1'):
            self.assertIn(want, block)

    def test_the_metadata_notes_end_with_the_reproduce_commands(self):
        with tempfile.TemporaryDirectory() as d:
            repo = _repo(d)
            _write(os.path.join(repo, 'alpha', 'RELEASE_NOTES.md'), NOTES)
            notes = zr.metadata(repo, 'alpha', '1.1')['notes']
        self.assertLess(notes.index('Tests: 324.'), notes.index('<h3>Reproduce'))
        self.assertIn('<pre><code>unzip alpha-v1.1.zip', notes)

    def test_the_notes_travel_in_the_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            repo = _repo(d)
            _write(os.path.join(repo, 'alpha', 'RELEASE_NOTES.md'), NOTES)
            meta = zr.metadata(repo, 'alpha', '1.1')
        self.assertIn('<li>Tests: 324.</li>', meta['notes'])


class Verify(unittest.TestCase):

    def test_each_check_is_reported_as_it_starts(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            repo = _repo(d)
            _write(os.path.join(repo, 'alpha', 'tests', 'test_ok.py'),
                   'import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n')
            _write(os.path.join(repo, 'alpha', 'reproduce.py'), 'import sys\nsys.exit(0)\n')
            seen = []
            zr.verify_archive(zr.build_archive(repo, 'alpha', '1.0', out), 'alpha', report=seen.append)
        self.assertEqual([line for line in seen if 'running' in line],
                         ['tests: running inside the unpacked archive', 'figures: running inside the unpacked archive'])
        self.assertTrue(seen[1].startswith('tests: passed in '))

    def test_simulation_tests_run_only_in_the_full_check(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            repo = _repo(d)
            with open(os.path.join(repo, 'alpha', 'experiment.json'), encoding='utf-8') as f:
                meta = json.load(f)
            _write(os.path.join(repo, 'alpha', 'experiment.json'), json.dumps(dict(meta, simulation_tests=['test_deploy'])))
            _write(os.path.join(repo, 'alpha', 'tests', 'test_ok.py'),
                   'import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n')
            _write(os.path.join(repo, 'alpha', 'tests', 'test_deploy.py'),
                   'import unittest\n\n\nclass T(unittest.TestCase):\n    def test_deploy(self):\n        self.fail()\n')
            with open(os.path.join(TOOLS, 'harness.py'), encoding='utf-8') as f:
                _write(os.path.join(repo, 'tools', 'harness.py'), f.read())
            _write(os.path.join(repo, 'alpha', 'reproduce.py'),
                   'import os\nimport sys\n\nHERE = os.path.dirname(os.path.abspath(__file__))\n'
                   'sys.path.insert(0, os.path.join(HERE, "..", "tools"))\n\nimport harness\n\n'
                   'sys.exit(harness.main(sys.argv[1:], HERE, harness.collect(globals())))\n')
            path = zr.build_archive(repo, 'alpha', '1.0', out)
            seen = []
            zr.verify_archive(path, 'alpha', report=seen.append)
            self.assertFalse([line for line in seen if line.startswith('simulation tests')])
            with self.assertRaisesRegex(RuntimeError, 'simulation tests'):
                zr.verify_archive(path, 'alpha', full=True, report=seen.append)


class CommandLine(unittest.TestCase):

    def test_no_verify_builds_without_running_the_checks(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            repo = _repo(d)
            called = []
            real = zr.verify_archive
            zr.verify_archive = lambda *a, **k: called.append(a)
            try:
                self.assertEqual(zr.main(['alpha-v1.0', '--repo', repo, '--out', out, '--build-only', '--no-verify']), 0)
                self.assertEqual(called, [])
                self.assertEqual(zr.main(['alpha-v1.0', '--repo', repo, '--out', out, '--build-only']), 0)
                self.assertEqual(len(called), 1)
            finally:
                zr.verify_archive = real
            self.assertTrue(os.path.isfile(os.path.join(out, 'alpha-v1.0.zip')))


class Metadata(unittest.TestCase):

    def test_metadata_comes_from_the_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            meta = zr.metadata(_repo(d), 'alpha', '1.0')
        self.assertEqual(meta['title'], 'Alpha: a test series')
        self.assertEqual(meta['version'], 'alpha-v1.0')
        self.assertEqual(meta['upload_type'], 'software')
        self.assertEqual(meta['creators'], [{'name': 'Doe, Jane'}])
        self.assertIn({'identifier': 'https://example.org/blog/one/', 'relation': 'isSupplementTo',
                       'resource_type': 'publication-other', 'scheme': 'url'}, meta['related_identifiers'])

    def test_a_manifest_without_zenodo_metadata_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            repo = _repo(d)
            path = os.path.join(repo, 'alpha', 'experiment.json')
            with open(path, encoding='utf-8') as f:
                meta = json.load(f)
            del meta['zenodo']
            _write(path, json.dumps(meta))
            with self.assertRaises(ValueError):
                zr.metadata(repo, 'alpha', '1.0')


class FakeTransport:
    """Records each call and answers like Zenodo's deposit API."""

    def __init__(self, existing=()):
        self.calls = []
        self.existing = list(existing)

    def __call__(self, method, url, body=None, content_type=None):
        self.calls.append((method, url.replace('https://z.test', '')))
        if method == 'GET' and '/api/deposit/depositions?' in url:
            page = int(url.split('page=')[1].split('&')[0])
            size = int(url.split('size=')[1].split('&')[0])
            return self.existing[(page - 1) * size:page * size]
        if method == 'POST' and url.endswith('/api/deposit/depositions'):
            return {'id': 7, 'links': {'bucket': 'https://z.test/api/files/b7'}, 'files': []}
        if url.endswith('/actions/newversion'):
            return {'id': 5, 'links': {'latest_draft': 'https://z.test/api/deposit/depositions/9'}}
        if method == 'GET' and url.endswith('/depositions/9'):
            return {'id': 9, 'links': {'bucket': 'https://z.test/api/files/b9'},
                    'files': [{'id': 'old', 'filename': 'alpha-v1.0.zip'}]}
        if url.endswith('/actions/publish'):
            dep = url.split('/')[-3]
            return {'id': int(dep), 'record_id': int(dep), 'doi': '10.5072/zenodo.%s' % dep,
                    'conceptdoi': '10.5072/zenodo.4'}
        return {}


class Publish(unittest.TestCase):

    def _zip(self, d):
        path = os.path.join(d, 'alpha-v1.1.zip')
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('x', 'y')
        return path

    def test_a_first_release_creates_a_record(self):
        with tempfile.TemporaryDirectory() as d:
            t = FakeTransport()
            out = zr.Zenodo('https://z.test', 'token', t).publish(self._zip(d), {'title': 'A'}, record_id=None)
        self.assertEqual([c[0] for c in t.calls], ['GET', 'POST', 'PUT', 'PUT', 'POST'])
        self.assertEqual(t.calls[2], ('PUT', '/api/files/b7/alpha-v1.1.zip'))
        self.assertEqual(out, {'record_id': 7, 'doi': '10.5072/zenodo.7', 'concept_doi': '10.5072/zenodo.4'})

    def test_a_later_release_is_a_new_version_without_the_old_files(self):
        with tempfile.TemporaryDirectory() as d:
            t = FakeTransport()
            out = zr.Zenodo('https://z.test', 'token', t).publish(self._zip(d), {'title': 'A'}, record_id=5)
        self.assertEqual(t.calls[1:4], [('POST', '/api/deposit/depositions/5/actions/newversion'),
                                        ('GET', '/api/deposit/depositions/9'),
                                        ('DELETE', '/api/deposit/depositions/9/files/old')])
        self.assertEqual(t.calls[4], ('PUT', '/api/files/b9/alpha-v1.1.zip'))
        self.assertEqual(t.calls[-1], ('POST', '/api/deposit/depositions/9/actions/publish'))
        self.assertEqual(out['doi'], '10.5072/zenodo.9')

    def _published(self, title, version, dep_id, state='done'):
        return {'id': dep_id, 'record_id': dep_id + 100, 'state': state, 'doi': '10.5072/zenodo.%d' % dep_id,
                'metadata': {'title': title, 'version': version}}

    def test_a_version_already_on_zenodo_is_not_published_again(self):
        for record_id in (None, 5):
            with self.subTest(record_id=record_id), tempfile.TemporaryDirectory() as d:
                t = FakeTransport([self._published('A', 'alpha-v1.1', 31)])
                with self.assertRaises(RuntimeError) as err:
                    zr.Zenodo('https://z.test', 'token', t).publish(
                        self._zip(d), {'title': 'A', 'version': 'alpha-v1.1'}, record_id=record_id)
                self.assertIn('10.5072/zenodo.31', str(err.exception))
                self.assertEqual([c[0] for c in t.calls], ['GET'])

    def test_an_unpublished_draft_of_the_version_also_stops_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            t = FakeTransport([self._published('A', 'alpha-v1.1', 32, state='unsubmitted')])
            with self.assertRaises(RuntimeError) as err:
                zr.Zenodo('https://z.test', 'token', t).publish(
                    self._zip(d), {'title': 'A', 'version': 'alpha-v1.1'}, record_id=5)
            self.assertIn('draft', str(err.exception))

    def test_a_series_with_a_record_needs_its_record_id(self):
        with tempfile.TemporaryDirectory() as d:
            t = FakeTransport([self._published('A', 'alpha-v1.0', 21)])
            with self.assertRaises(RuntimeError) as err:
                zr.Zenodo('https://z.test', 'token', t).publish(
                    self._zip(d), {'title': 'A', 'version': 'alpha-v1.1'}, record_id=None)
            self.assertIn('"record_id": 121', str(err.exception))
            self.assertEqual([c[0] for c in t.calls], ['GET'])

    def test_other_series_and_earlier_versions_do_not_stop_a_new_version(self):
        with tempfile.TemporaryDirectory() as d:
            t = FakeTransport([self._published('B', 'beta-v1.1', 40), self._published('A', 'alpha-v1.0', 21)])
            out = zr.Zenodo('https://z.test', 'token', t).publish(
                self._zip(d), {'title': 'A', 'version': 'alpha-v1.1'}, record_id=21)
        self.assertEqual(out['doi'], '10.5072/zenodo.9')

    def test_every_page_of_the_account_is_searched(self):
        others = [self._published('B', 'beta-v1.%d' % i, 100 + i) for i in range(150)]
        with tempfile.TemporaryDirectory() as d:
            t = FakeTransport(others + [self._published('A', 'alpha-v1.1', 31)])
            with self.assertRaises(RuntimeError):
                zr.Zenodo('https://z.test', 'token', t).publish(
                    self._zip(d), {'title': 'A', 'version': 'alpha-v1.1'}, record_id=None)
        self.assertGreater(len(t.calls), 1)

    def test_publishing_needs_a_token(self):
        with self.assertRaises(ValueError):
            zr.Zenodo('https://z.test', '', FakeTransport())


class BlogChecksStayOut(unittest.TestCase):
    """The checks of the posts against the experiments belong to the blog's checkout: no series archive packs the
    tool that runs them, so no file of a series folder may import it."""

    def test_no_series_archive_packs_post_sync(self):
        repo = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
        slugs = [d for d in sorted(os.listdir(repo)) if os.path.isfile(os.path.join(repo, d, 'experiment.json'))]
        self.assertTrue(slugs)
        self.assertEqual([s for s in slugs if 'post_sync.py' in zr.tool_dependencies(repo, s)], [])


if __name__ == '__main__':
    unittest.main()
