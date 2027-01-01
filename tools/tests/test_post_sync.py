"""post_sync finds a series' posts and reports every figure a post does not carry exactly as figspec builds it."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import post_sync  # noqa: E402
from svg import Figure  # noqa: E402

SPEC = {'id': 'chart-a', 'h': 300, 'els': [{'t': 'pt', 'x': 1, 'y': 2}]}
FIG = Figure('a', SPEC, 'One dot at 1, 2.', 'One dot, labeled.')
POST = ('+++\ntitle = "A"\nseries_repo = "https://github.com/immediatus/experiments/tree/main/demo"\n+++\n'
        '<figure><canvas id="chart-a" aria-label="One dot at 1, 2."></canvas>\n'
        '<script>(function(){var S={"id":"chart-a","h":300,"els":[{"t":"pt","x":1,"y":2}]};})();</script>\n'
        '<figcaption>One dot, labeled.</figcaption></figure>\n')


class Mismatches(unittest.TestCase):

    def test_a_post_that_carries_the_figure_exactly_passes(self):
        self.assertEqual(post_sync.mismatches([FIG], {'p': POST}), [])

    def test_an_edited_caption_is_reported(self):
        self.assertEqual(post_sync.mismatches([FIG], {'p': POST.replace('labeled', 'labelled')}), [('a', 'caption')])

    def test_an_edited_number_is_reported(self):
        self.assertEqual(post_sync.mismatches([FIG], {'p': POST.replace('"y":2', '"y":3')}), [('a', 'spec')])

    def test_an_edited_description_is_reported(self):
        self.assertEqual(post_sync.mismatches([FIG], {'p': POST.replace('at 1, 2', 'at 1,2')}), [('a', 'aria')])

    def test_a_figure_in_no_post_is_reported_in_full(self):
        self.assertEqual(post_sync.mismatches([FIG], {'p': '+++\n+++\n'}), [('a', 'spec'), ('a', 'aria'), ('a', 'caption')])

    def test_a_figure_drawn_only_for_the_repository_is_skipped(self):
        self.assertEqual(post_sync.mismatches([FIG], {'p': ''}, docs_only={'a'}), [])

    def test_a_hand_drawn_panel_is_checked_on_the_keys_it_uses(self):
        fig = Figure('g', dict(SPEC, id='chart-g', grid={'rows': [1, 2]}), 'Grid.', 'A grid.')
        post = '<div aria-label="Grid.">\n<script>var S={"grid":{"rows":[1,2]}};</script><figcaption>A grid.</figcaption>'
        self.assertEqual(post_sync.mismatches([fig], {'p': post}, partial={'g': ['grid']}), [])
        self.assertEqual(post_sync.mismatches([fig], {'p': post.replace('[1,2]', '[1,3]')}, partial={'g': ['grid']}),
                         [('g', 'spec')])

    def test_a_named_exception_that_no_longer_exists_is_an_error(self):
        with self.assertRaises(ValueError):
            post_sync.mismatches([FIG], {'p': POST}, docs_only={'gone'})
        with self.assertRaises(ValueError):
            post_sync.mismatches([FIG], {'p': POST}, partial={'gone': ['grid']})


class Unclaimed(unittest.TestCase):

    def test_every_chart_canvas_in_the_posts_comes_from_a_figure(self):
        self.assertEqual(post_sync.unclaimed([FIG], {'p': POST}), [])

    def test_a_chart_no_figure_builds_is_reported(self):
        extra = POST + '<canvas id="chart-z" aria-label="z"></canvas>'
        self.assertEqual(post_sync.unclaimed([FIG], {'p': extra}), ['p: chart-z'])

    def test_a_named_hand_drawn_chart_is_allowed(self):
        extra = POST + '<canvas id="anim-z"></canvas>'
        self.assertEqual(post_sync.unclaimed([FIG], {'p': extra}, hand_drawn={'anim-z'}), [])
        self.assertEqual(post_sync.unclaimed([FIG], {'p': extra}), ['p: anim-z'])


class Heights(unittest.TestCase):
    TALL = '<canvas id="chart-a" style="width:100%%;height:%dpx;display:block;"></canvas>'

    def test_a_canvas_as_tall_as_its_specification_passes(self):
        self.assertEqual(post_sync.heights([FIG], {'p': self.TALL % 300}), [])

    def test_a_canvas_box_of_another_height_is_reported_with_both_heights(self):
        self.assertEqual(post_sync.heights([FIG], {'p': self.TALL % 340}), [('p', 'chart-a', 340, 300)])

    def test_a_canvas_no_figure_builds_is_not_this_checks_concern(self):
        other = '<canvas id="diagram-z" style="width:100%;height:500px;"></canvas>'
        self.assertEqual(post_sync.heights([FIG], {'p': self.TALL % 300 + other}), [])

    def test_a_canvas_with_no_fixed_height_is_left_to_its_script(self):
        self.assertEqual(post_sync.heights([FIG], {'p': POST}), [])

    def test_a_canvas_with_style_before_id_is_checked(self):
        swapped = '<canvas style="width:100%;height:340px;" id="chart-a"></canvas>'
        self.assertEqual(post_sync.heights([FIG], {'p': swapped}), [('p', 'chart-a', 340, 300)])


class Posts(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.blog = os.path.join(self.root, 'content', 'blog')
        for day, folder in (('2026-01-01', 'demo'), ('2026-01-08', 'other'), ('2026-01-15', 'demo')):
            os.makedirs(os.path.join(self.blog, day))
            with open(os.path.join(self.blog, day, 'index.md'), 'w', encoding='utf-8') as f:
                f.write(POST.replace('/demo"', '/%s"' % folder))
        os.makedirs(os.path.join(self.root, 'experiments', 'demo', 'tests'))

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_posts_are_the_ones_whose_front_matter_names_the_experiment(self):
        self.assertEqual(sorted(post_sync.posts(self.blog, 'demo')), ['2026-01-01', '2026-01-15'])

    def test_a_folder_name_that_is_a_prefix_of_another_does_not_match(self):
        self.assertEqual(post_sync.posts(self.blog, 'dem'), {})

    def test_the_blog_is_found_beside_the_experiments_checkout(self):
        here = os.path.join(self.root, 'experiments', 'demo', 'tests')
        self.assertEqual(post_sync.blog_dir(here), self.blog)

    def test_no_blog_beside_a_standalone_checkout(self):
        alone = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(alone, 'experiments', 'demo', 'tests'))
            self.assertIsNone(post_sync.blog_dir(os.path.join(alone, 'experiments', 'demo', 'tests')))
        finally:
            shutil.rmtree(alone)


class StaleDois(unittest.TestCase):
    RELEASE = {'tag': 's-v1.2', 'doi': '10.5281/zenodo.12', 'concept_doi': '10.5281/zenodo.10'}

    def test_the_recorded_version_and_concept_dois_pass(self):
        posts = {'p1.md': 'series_doi = "10.5281/zenodo.10"\nArchived as [doi:10.5281/zenodo.12](https://doi.org/10.5281/zenodo.12).'}
        self.assertEqual(post_sync.stale_dois(self.RELEASE, posts), [])

    def test_an_earlier_version_doi_is_reported(self):
        posts = {'p1.md': 'Archived as [doi:10.5281/zenodo.11](https://doi.org/10.5281/zenodo.11).'}
        self.assertEqual(post_sync.stale_dois(self.RELEASE, posts), [('p1.md', '10.5281/zenodo.11')])

    def test_a_doi_of_another_archive_is_left_alone(self):
        posts = {'p1.md': 'See doi:10.1145/3552326.3587448 and doi:10.48550/arXiv.2505.05410.'}
        self.assertEqual(post_sync.stale_dois(self.RELEASE, posts), [])

    def test_an_unreleased_series_may_cite_no_zenodo_record(self):
        self.assertEqual(post_sync.stale_dois(None, {'p1.md': 'doi:10.5281/zenodo.11'}), [('p1.md', '10.5281/zenodo.11')])
        self.assertEqual(post_sync.stale_dois(None, {'p1.md': 'no archive yet'}), [])


if __name__ == '__main__':
    unittest.main()
