"""check_docs catches each kind of inconsistency between an experiment's documents and its results."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import check_docs  # noqa: E402

POST = 'https://e-mindset.space/blog/series-part1-first/'


def _experiment(d, statement='peaks at 317 pods', extra='', section='T2'):
    for sub in ('expected', 'figures', 'docs'):
        os.makedirs(os.path.join(d, sub))
    with open(os.path.join(d, 'experiment.json'), 'w', encoding='utf-8') as f:
        json.dump({'title': 'Series', 'slug': 'series', 'blog': 'https://e-mindset.space',
                   'posts': [{'part': 1, 'title': 'First', 'url': POST}]}, f)
    with open(os.path.join(d, 'expected', 'results.txt'), 'w', encoding='utf-8') as f:
        f.write('T2 staircase\n    10x | 3 |   345 s | 3.17 | 1836\n  peak 317\n'
                'T5 orders\n  10x | (0,10,10) (510,317,159)\n')
    with open(os.path.join(d, 'figures', 'staircase.svg'), 'w', encoding='utf-8') as f:
        f.write('<svg/>')
    with open(os.path.join(d, 'docs', 'CLAIMS.md'), 'w', encoding='utf-8') as f:
        f.write('| Claim | Layer | Statement | Section | Figure | Post | Derived from |\n|---|---|---|---|---|---|---|\n')
        f.write('| Staircase | Estimate | %s | %s | [fig](../figures/staircase.svg) | [First](%s#prop-2) | |\n' % (statement, section, POST))
    with open(os.path.join(d, 'docs', 'part1.md'), 'w', encoding='utf-8') as f:
        f.write('See [claims](CLAIMS.md) and section T2.\n' + extra)
    return d


def _errors(note=None, **kw):
    with tempfile.TemporaryDirectory() as d:
        _experiment(d, **kw)
        if note is not None:
            with open(os.path.join(d, 'docs', 'v1-design-note.md'), 'w', encoding='utf-8') as f:
                f.write(note)
        return check_docs.check(d)


NOTE = '[v1 design note](v1-design-note.md)'


class CheckDocsTest(unittest.TestCase):

    def test_clean_experiment_passes(self):
        self.assertEqual(_errors(), [])

    def test_number_not_in_results_fails(self):
        self.assertTrue(any('318' in e for e in _errors(statement='peaks at 318 pods')))

    def test_rounded_number_passes(self):
        self.assertEqual(_errors(statement='overshoot 3.2 times'), [])

    def test_formula_numbers_are_not_results(self):
        self.assertEqual(_errors(statement='needs $\\lceil \\log_2 (k/2) \\rceil$ rounds'), [])

    def test_missing_figure_fails(self):
        self.assertTrue(any('hunt.svg' in e for e in _errors(extra='![x](../figures/hunt.svg)\n')))

    def test_unknown_section_fails(self):
        self.assertTrue(any('T99' in e for e in _errors(extra='Run section T99.\n')))

    def test_unknown_section_in_parentheses_fails(self):
        self.assertTrue(any('T99' in e for e in _errors(extra='The boundary (T99) holds.\n')))

    def test_post_not_in_manifest_fails(self):
        self.assertTrue(any('no-such-post' in e for e in _errors(extra='[x](https://e-mindset.space/blog/no-such-post/)\n')))

    def test_blog_home_page_passes(self):
        self.assertEqual(_errors(extra='[home](https://e-mindset.space) and [home](https://e-mindset.space/)\n'), [])

    def test_links_outside_the_blog_are_not_posts(self):
        self.assertEqual(_errors(extra='[k8s](https://kubernetes.io/docs/)\n'), [])

    def test_post_link_named_by_its_part_number_fails(self):
        self.assertTrue(any('First' in e for e in _errors(extra='[Part 1](%s)\n' % POST)))

    def test_post_link_named_by_an_anchor_fails(self):
        self.assertTrue(any('First' in e for e in _errors(extra='[prop-2](%s#prop-2)\n' % POST)))

    def test_post_link_named_by_its_title_passes(self):
        self.assertEqual(_errors(extra='[First](%s) and [*First*](%s#prop-2)\n' % (POST, POST)), [])

    def test_post_link_whose_text_holds_the_title_passes(self):
        self.assertEqual(_errors(extra='[First, Proposition 2](%s#prop-2)\n' % POST), [])

    def test_series_page_named_by_the_series_title_passes(self):
        self.assertEqual(_errors(extra='[Series](https://e-mindset.space/series/series/)\n'), [])

    def test_series_page_named_otherwise_fails(self):
        self.assertTrue(any('Series' in e for e in _errors(extra='[the series](https://e-mindset.space/series/series/)\n')))

    def test_another_series_page_is_not_this_series(self):
        self.assertTrue(any('other' in e for e in _errors(extra='[Series](https://e-mindset.space/series/other/)\n')))

    def test_broken_relative_link_fails(self):
        self.assertTrue(any('MISSING.md' in e for e in _errors(extra='[x](../MISSING.md)\n')))

    def test_values_inside_a_tuple_are_separate_numbers(self):
        self.assertEqual(_errors(statement='orders 159 then 317', section='T5'), [])

    def test_number_must_be_in_a_cited_section(self):
        self.assertTrue(any('345' in e for e in _errors(statement='capacity at 345 s', section='T5')))

    def test_number_in_a_cited_design_note_passes(self):
        self.assertEqual(_errors(statement='failed 44 reads', section=NOTE, note='- 44 reads failed in ten minutes.\n'), [])

    def test_number_missing_from_a_cited_design_note_fails(self):
        errors = _errors(statement='failed 45 reads', section=NOTE, note='- 44 reads failed in ten minutes.\n')
        self.assertTrue(any('45' in e and 'v1-design-note.md' in e for e in errors))

    def test_a_missing_design_note_fails(self):
        self.assertTrue(any('v1-design-note.md is missing' in e for e in _errors(statement='failed 44 reads', section=NOTE)))

    def test_a_design_note_does_not_vouch_for_the_results(self):
        errors = _errors(statement='peaks at 317 pods', section=NOTE, note='- 44 reads failed.\n')
        self.assertTrue(any('317' in e for e in errors))


if __name__ == '__main__':
    unittest.main()


class CoverageTest(unittest.TestCase):
    """The companion pages cover every labeled result the claims name, and the falsification table numbers its
    criteria without a gap, as many as the manifest declares."""

    def _with(self, d, claims_label='Proposition 2', part_text='', criteria=None, rows=(1, 2)):
        _experiment(d)
        with open(os.path.join(d, 'docs', 'CLAIMS.md'), 'a', encoding='utf-8') as f:
            f.write('| %s, the staircase | Bound | peaks at 317 pods | T2 | | [First](%s) | |\n' % (claims_label, POST))
        with open(os.path.join(d, 'docs', 'part1.md'), 'a', encoding='utf-8') as f:
            f.write(part_text)
        with open(os.path.join(d, 'docs', 'FALSIFICATION.md'), 'w', encoding='utf-8') as f:
            f.write('| Criterion | Part |\n|---|---|\n' + ''.join('| F%d | 1 |\n' % n for n in rows))
        if criteria is not None:
            meta = json.load(open(os.path.join(d, 'experiment.json'), encoding='utf-8'))
            meta['criteria'] = criteria
            json.dump(meta, open(os.path.join(d, 'experiment.json'), 'w', encoding='utf-8'))
        return check_docs.check(d)

    def test_result_named_on_a_page_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self._with(d, part_text='- **Bound. Proposition 2.** The staircase.\n'), [])

    def test_result_in_a_range_or_list_passes(self):
        for text in ('Propositions 1 to 3 hold.\n', 'Propositions 1 and 2 hold.\n', 'Propositions 4, 2 and 7 hold.\n'):
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(self._with(d, part_text=text), [], text)

    def test_result_missing_from_every_page_fails(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any('Proposition 2' in e for e in self._with(d, part_text='Nothing here.\n')))

    def test_gap_in_criteria_fails(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any('F2' in e for e in self._with(d, part_text='Proposition 2.\n', rows=(1, 3))))

    def test_criteria_count_must_match_the_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any('3 criteria' in e for e in self._with(d, part_text='Proposition 2.\n', criteria=3)))
