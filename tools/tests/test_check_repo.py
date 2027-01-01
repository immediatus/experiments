"""check_repo catches each departure from the repository's standard."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import check_repo  # noqa: E402

BLOG = 'https://e-mindset.space'
POST = BLOG + '/blog/series-part1-first/'


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def _repo(d, **meta):
    """A repository with one compliant experiment, 'series'; meta overrides manifest fields."""
    e = os.path.join(d, 'series')
    manifest = {'title': 'Series', 'slug': 'series', 'blog': BLOG, 'python': '>=3.10', 'dependencies': [],
                'posts': [{'part': 1, 'title': 'First', 'url': POST}]}
    manifest.update(meta)
    _write(os.path.join(e, 'experiment.json'), json.dumps(manifest))
    _write(os.path.join(e, 'README.md'), '[First](%s)\n' % POST)
    _write(os.path.join(e, 'reproduce.py'), 'sys.exit(harness.main(sys.argv[1:], HERE, harness.collect(globals())))\n')
    _write(os.path.join(e, 'expected', 'results.txt'), 'T1 first\n  1 | 2\nT2 second\n  3\n')
    _write(os.path.join(e, 'docs', 'SECTIONS.md'), '| Section | Prints |\n|---|---|\n| T1 | first |\n| T2 | second |\n')
    _write(os.path.join(e, 'docs', 'FALSIFICATION.md'), '# Falsification\n\n## Reporting a run\n\nAttach the data.\n')
    for doc in ('CLAIMS', 'ASSUMPTIONS', 'SOURCES'):
        _write(os.path.join(e, 'docs', doc + '.md'), '# %s\n' % doc)
    for folder in ('model', 'tests'):
        os.makedirs(os.path.join(e, folder))
    _write(os.path.join(d, 'README.md'), '| [Series](%s) | [`series/`](series/) |\n' % POST)
    _write(os.path.join(d, 'CHANGELOG.md'), '# Changelog\n\n### series\n\n- First release.\n')
    return d


def _problems(change=None, **meta):
    with tempfile.TemporaryDirectory() as d:
        _repo(d, **meta)
        if change:
            change(d)
        return check_repo.check(d)


def _git_with_draft(track_draft):
    """A git checkout of the compliant repository plus a second experiment, 'draft', that neither README lists;
    git tracks everything but the draft, or the draft too."""
    def change(d):
        shutil.copytree(os.path.join(d, 'series'), os.path.join(d, 'draft'))
        _edit('draft/experiment.json', '"series"', '"draft"')(d)
        subprocess.run(['git', 'init', '-q', d], check=True)
        subprocess.run(['git', 'add', '--', '.' if track_draft else ':!draft'], cwd=d, check=True)
    return change


def _edit(rel, old, new):
    def change(d):
        path = os.path.join(d, rel)
        with open(path, encoding='utf-8') as f:
            text = f.read()
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(old, new))
    return change


ZENODO = {'description': '<p>The series.</p>', 'creators': [{'name': 'Doe, Jane', 'orcid': '0000-0002-1825-0097'}],
          'keywords': ['testing'], 'license': 'Apache-2.0', 'record_id': 42}
RELEASE = {'tag': 'series-v1.0', 'doi': '10.5281/zenodo.2', 'concept_doi': '10.5281/zenodo.1'}


def _released(d):
    """The compliant repository with its series released as RELEASE, recorded everywhere a release is cited."""
    _repo(d, release=RELEASE)
    e = os.path.join(d, 'series')
    _write(os.path.join(e, 'README.md'), '[First](%s)\n\nRelease `series-v1.0`: 10.5281/zenodo.2, concept DOI 10.5281/zenodo.1\n' % POST)
    _write(os.path.join(e, 'RELEASE_NOTES.md'), '# Release notes\n\n## Unreleased\n\n- Next.\n\n## v1.0 (2026-11-30)\n\n- First.\n')
    with open(os.path.join(d, 'README.md'), 'a', encoding='utf-8') as f:
        f.write('| Series | `series-v1.0` | 10.5281/zenodo.2 |\n')
    _write(os.path.join(d, 'CITATION.cff'), 'identifiers:\n  - value: 10.5281/zenodo.1\n  - value: 10.5281/zenodo.2\n')
    return d


SIM_TEST = 'import unittest\n\n\nclass Deploy(unittest.TestCase):\n    def test_long(self):\n        pass\n'


def _edit_new(rel, text):
    def change(d):
        _write(os.path.join(d, rel), text)
    return change


def _release_problems(change):
    with tempfile.TemporaryDirectory() as d:
        _released(d)
        change(d)
        return check_repo.check(d)


class CheckRepoTest(unittest.TestCase):

    def test_compliant_repository_passes(self):
        self.assertEqual(_problems(), [])

    def test_missing_required_file_fails(self):
        self.assertTrue(any('ASSUMPTIONS' in p for p in _problems(lambda d: os.remove(os.path.join(d, 'series', 'docs', 'ASSUMPTIONS.md')))))

    def test_release_notes_are_allowed_at_the_top_level(self):
        with tempfile.TemporaryDirectory() as d:
            _write(os.path.join(_repo(d), 'series', 'RELEASE_NOTES.md'),
                   '# Release notes\n\n## Unreleased\n\n- Next.\n\n## v1.0 (2026-11-30)\n\n- First.\n')
            self.assertEqual(check_repo.check(d), [])

    def test_release_notes_need_version_headings(self):
        with tempfile.TemporaryDirectory() as d:
            _write(os.path.join(_repo(d), 'series', 'RELEASE_NOTES.md'), '# Release notes\n\n## Version one\n\n- First.\n')
            self.assertTrue(any('RELEASE_NOTES.md' in e for e in check_repo.check(d)))

    def test_loose_top_level_file_fails(self):
        self.assertTrue(any('notes.txt' in p for p in _problems(lambda d: _write(os.path.join(d, 'series', 'notes.txt'), 'x'))))

    def test_slug_must_be_the_folder_name(self):
        self.assertTrue(any('folder name' in p for p in _problems(slug='other')))

    def test_post_outside_the_blog_fails(self):
        posts = [{'part': 1, 'title': 'First', 'url': 'https://elsewhere.example/post/'}]
        self.assertTrue(any('not under the blog' in p for p in _problems(posts=posts)))

    def test_parts_are_numbered_in_order(self):
        posts = [{'part': 2, 'title': 'First', 'url': POST}]
        self.assertTrue(any('numbered' in p for p in _problems(posts=posts)))

    def test_dependencies_are_not_allowed(self):
        self.assertTrue(any('standard library' in p for p in _problems(dependencies=['numpy'])))

    def test_readme_must_link_every_post(self):
        self.assertTrue(any('does not link the post' in p for p in _problems(_edit('series/README.md', POST, BLOG))))

    def test_sections_table_must_match_the_results(self):
        found = _problems(_edit('series/docs/SECTIONS.md', '| T2 | second |\n', '| T3 | third |\n'))
        self.assertTrue(any('does not list T2' in p for p in found))
        self.assertTrue(any('lists T3' in p for p in found))

    def test_a_section_listed_twice_fails(self):
        found = _problems(_edit('series/docs/SECTIONS.md', '| T2 | second |\n', '| T2 | second |\n| T2 | again |\n'))
        self.assertTrue(any('lists T2 twice' in p for p in found), found)

    def test_a_complete_zenodo_block_passes(self):
        self.assertEqual(_problems(zenodo=ZENODO), [])

    def test_a_zenodo_block_must_be_complete_and_well_typed(self):
        for change, needle in (({'description': ''}, 'description'), ({'creators': []}, 'creators'),
                               ({'creators': [{'orcid': '0000-0002-1825-0097'}]}, 'creator 1'),
                               ({'creators': [{'name': 'Doe, Jane', 'orcid': '1234'}]}, 'ORCID'),
                               ({'keywords': 'a, b'}, 'keywords'), ({'license': 7}, 'license'),
                               ({'record_id': '42'}, 'record_id')):
            with self.subTest(change=change):
                found = _problems(zenodo=dict(ZENODO, **change))
                self.assertTrue(any('zenodo' in p and needle in p for p in found), found)

    def test_falsification_needs_a_reporting_section(self):
        self.assertTrue(any('Reporting a run' in p for p in _problems(_edit('series/docs/FALSIFICATION.md', '## Reporting a run', '## Other'))))

    def test_reproduce_must_use_the_harness(self):
        self.assertTrue(any('harness' in p for p in _problems(_edit('series/reproduce.py', 'harness.main(', 'run('))))

    def test_unreferenced_figure_fails(self):
        def change(d):
            _write(os.path.join(d, 'series', 'figures', 'shown.svg'), '<svg/>')
            _write(os.path.join(d, 'series', 'figures', 'orphan.svg'), '<svg/>')
            _write(os.path.join(d, 'series', 'docs', 'part1.md'), '![shown](../figures/shown.svg)\n')
        found = _problems(change)
        self.assertTrue(any('orphan.svg' in p for p in found))
        self.assertFalse(any('shown.svg' in p for p in found))

    def test_repository_readme_must_link_the_folder(self):
        self.assertTrue(any('experiment folder' in p for p in _problems(_edit('README.md', '(series/)', '(x/)'))))

    def test_changelog_needs_a_heading(self):
        self.assertTrue(any('CHANGELOG' in p for p in _problems(_edit('CHANGELOG.md', '### series', '### other'))))

    def test_a_draft_series_git_does_not_track_needs_no_repository_entry(self):
        found = _problems(_git_with_draft(track_draft=False))
        self.assertFalse(any('draft' in p for p in found), found)

    def test_a_series_git_tracks_still_needs_its_repository_entry(self):
        found = _problems(_git_with_draft(track_draft=True))
        self.assertTrue(any('experiment folder draft/' in p for p in found), found)
        self.assertTrue(any('"### draft"' in p for p in found), found)


    def test_simulation_tests_name_test_files(self):
        problems = _problems(simulation_tests=['test_missing'])
        self.assertTrue(any('simulation_tests' in p and 'test_missing' in p for p in problems))

    def test_the_readme_row_counts_what_the_experiment_has(self):
        row = '| [Series](%s) | [`series/`](series/) | the model; one part, %s |\n'
        fine = _edit('README.md', '| [Series](%s) | [`series/`](series/) |\n' % POST, row % (POST, '2 sections and 0 figures'))
        self.assertEqual(_problems(fine), [])
        wrong = _edit('README.md', '| [Series](%s) | [`series/`](series/) |\n' % POST, row % (POST, '3 result sections'))
        self.assertTrue(any('3 sections' in p and '2' in p for p in _problems(wrong)), _problems(wrong))

    def test_listed_simulation_tests_that_exist_pass(self):
        self.assertEqual(_problems(_edit_new('series/tests/test_deploy.py', SIM_TEST), simulation_tests=['test_deploy']), [])
        self.assertEqual(_problems(_edit_new('series/tests/test_deploy.py', SIM_TEST),
                                   simulation_tests=['test_deploy.Deploy.test_long']), [])

    def test_a_listed_test_must_exist_in_its_file(self):
        problems = _problems(_edit_new('series/tests/test_deploy.py', SIM_TEST), simulation_tests=['test_deploy.Deploy.test_gone'])
        self.assertTrue(any('test_deploy.Deploy.test_gone' in p for p in problems))

    def test_recorded_release_passes(self):
        self.assertEqual(_release_problems(lambda d: None), [])

    def test_release_needs_tag_doi_and_concept_doi(self):
        self.assertTrue(any('release' in p and 'concept_doi' in p
                            for p in _problems(release={'tag': 'series-v1.0', 'doi': '10.5281/zenodo.2'})))

    def test_release_tag_names_the_series(self):
        self.assertTrue(any('other-v1.0' in p for p in _problems(release=dict(RELEASE, tag='other-v1.0'))))

    def test_release_needs_its_notes_section(self):
        problems = _release_problems(_edit('series/RELEASE_NOTES.md', '## v1.0 (2026-11-30)', '## v0.9 (2026-11-30)'))
        self.assertTrue(any('RELEASE_NOTES.md' in p and 'v1.0' in p for p in problems))

    def test_series_readme_must_cite_the_version_doi(self):
        problems = _release_problems(_edit('series/README.md', ': 10.5281/zenodo.2,', ':'))
        self.assertTrue(any('series: README.md' in p and '10.5281/zenodo.2' in p for p in problems))

    def test_series_readme_must_cite_the_concept_doi(self):
        problems = _release_problems(_edit('series/README.md', 'concept DOI 10.5281/zenodo.1', ''))
        self.assertTrue(any('series: README.md' in p and '10.5281/zenodo.1' in p for p in problems))

    def test_series_readme_must_name_the_release_tag(self):
        problems = _release_problems(_edit('series/README.md', '`series-v1.0`', 'the release'))
        self.assertTrue(any('series: README.md' in p and 'series-v1.0' in p for p in problems))

    def test_repository_readme_must_cite_the_release(self):
        problems = _release_problems(_edit('README.md', '| `series-v1.0` | 10.5281/zenodo.2 |', '| `series-v0.9` | 10.5281/zenodo.0 |'))
        self.assertTrue(any(p.startswith('README.md') and 'series-v1.0' in p for p in problems))

    def test_a_doi_is_not_found_inside_a_longer_one(self):
        problems = _release_problems(_edit('CITATION.cff', '  - value: 10.5281/zenodo.1\n', '  - value: 10.5281/zenodo.10\n'))
        self.assertIn('CITATION.cff does not carry 10.5281/zenodo.1, the concept doi of series-v1.0', problems)
        problems = _release_problems(_edit('series/README.md', 'concept DOI 10.5281/zenodo.1', 'concept DOI 10.5281/zenodo.12'))
        self.assertTrue(any('series: README.md' in p and '10.5281/zenodo.1' in p for p in problems), problems)

    def test_citation_must_carry_both_dois(self):
        problems = _release_problems(_edit('CITATION.cff', '  - value: 10.5281/zenodo.2\n', ''))
        self.assertTrue(any(p.startswith('CITATION.cff') and '10.5281/zenodo.2' in p for p in problems))

    def test_unreleased_series_needs_no_citation(self):
        self.assertEqual(_problems(), [])


if __name__ == '__main__':
    unittest.main()
