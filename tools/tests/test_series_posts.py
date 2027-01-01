"""The blog's posts carry every figure exactly as its experiment builds it: specification, description and caption,
and every diagram block whole. A copy edited in a post, or a figure changed without the post, fails here.

These checks belong to the blog's checkout, which holds this repository beside its posts. They live in tools/tests
so that no series archive packs them, and they skip where no blog sits beside the checkout, as in continuous
integration. Each experiment's figures are built in a process of its own, since every experiment has a module
named figspec.

Run: python3 -m unittest discover -s tools/tests
"""
import json
import os
import re
import subprocess
import sys
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
REPO = os.path.join(TOOLS, '..')
sys.path.insert(0, TOOLS)
import check_repo  # noqa: E402
import post_sync  # noqa: E402
import results  # noqa: E402
from svg import Figure  # noqa: E402

BLOG = post_sync.blog_dir(REPO)

# What each series' posts draw differently from the standard chart; every series in the repository has an entry.
SERIES = {
    'adoption-mechanics': dict(
        docs_only={'region'},  # drawn for the companion page of part 3, in no post
        partial={'energy': ['grid']}),  # part 4 animates it by hand from the grid alone
    'capacity-in-arrears': {},
    'correct-in-isolation': dict(
        hand_drawn={'chart-start-cycle'}),  # part 4 draws it by hand; StartCycle checks its data against T89
    'seam-aware-architecture': {},
}

BUILD = r'''
import json, os, sys
sys.path[:0] = ['figures', 'model', '.', os.path.join('..', 'tools')]
from figspec import figures
out = {'figures': [[f.name, f.spec, f.aria, f.caption] for f in figures(os.path.join('expected', 'results.txt'))],
       'diagrams': {}}
if os.path.isfile(os.path.join('figures', 'diagrams.py')):
    import diagrams
    out['diagrams'] = {name: diagrams.block(name) for name in diagrams.DIAGRAMS}
print(json.dumps(out))
'''


def slugs():
    """The series in the repository; a series still being drafted beside them, untracked by git, is left out."""
    found = [d for d in sorted(os.listdir(REPO)) if os.path.isfile(os.path.join(REPO, d, 'experiment.json'))]
    return check_repo.tracked(REPO, found)


def build(slug):
    """The experiment's figures and diagram blocks, built in its own folder by its own code; none without a figspec."""
    if not os.path.isfile(os.path.join(REPO, slug, 'figures', 'figspec.py')):
        return [], {}
    out = subprocess.run([sys.executable, '-B', '-c', BUILD], cwd=os.path.join(REPO, slug),
                         capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    return [Figure(*f) for f in data['figures']], data['diagrams']


class Coverage(unittest.TestCase):

    def test_every_series_in_the_repository_is_checked(self):
        self.assertEqual(sorted(SERIES), slugs())


@unittest.skipIf(BLOG is None, 'no blog beside this checkout')
class Posts(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.series = {}
        for slug in SERIES:
            figures, diagrams = build(slug)
            cls.series[slug] = (figures, diagrams, post_sync.posts(BLOG, slug))

    def test_every_post_the_manifest_lists_exists(self):
        for slug, (_, _, posts) in self.series.items():
            with open(os.path.join(REPO, slug, 'experiment.json'), encoding='utf-8') as f:
                self.assertGreaterEqual(len(posts), len(json.load(f)['posts']), slug)

    def test_every_figure_is_carried_verbatim(self):
        for slug, (figures, _, posts) in self.series.items():
            opts = SERIES[slug]
            self.assertEqual(post_sync.mismatches(figures, posts, opts.get('docs_only', ()), opts.get('partial')), [], slug)

    def test_every_diagram_block_is_carried_verbatim(self):
        for slug, (_, diagrams, posts) in self.series.items():
            self.assertEqual([n for n, b in diagrams.items() if not any(b in t for t in posts.values())], [], slug)

    def test_every_zenodo_doi_in_the_posts_is_the_series_recorded_release(self):
        for slug, (_, _, posts) in self.series.items():
            with open(os.path.join(REPO, slug, 'experiment.json'), encoding='utf-8') as f:
                release = json.load(f).get('release')
            self.assertEqual(post_sync.stale_dois(release, posts), [], slug)

    def test_every_chart_box_is_as_tall_as_its_figure_draws(self):
        for slug, (figures, _, posts) in self.series.items():
            self.assertEqual(post_sync.heights(figures, posts), [], slug)

    def test_every_chart_in_the_posts_comes_from_the_experiment(self):
        for slug, (figures, diagrams, posts) in self.series.items():
            drawn = set(SERIES[slug].get('hand_drawn', ())) | {'diagram-' + n for n in diagrams}
            self.assertEqual(post_sync.unclaimed(figures, posts, drawn), [], slug)


@unittest.skipIf(BLOG is None, 'no blog beside this checkout')
class StartCycle(unittest.TestCase):
    """Correct in Isolation's part 4 draws the restart of the fifteen surveyed components by hand, in three panels;
    each panel's groups, rounds and count back are T89's, and the waits of the first are T89's needs at the
    defaults."""

    SLUG = 'correct-in-isolation'
    VARIANTS = ('defaults', 'Consul excluding the kyverno namespace', 'Kyverno with forceFailurePolicyIgnore')

    @classmethod
    def setUpClass(cls):
        text = next(t for t in post_sync.posts(BLOG, cls.SLUG).values() if 'chart-start-cycle' in t)
        found = re.search(r"getElementById\('chart-start-cycle'\).*?var G=(\{.*?\});", text, re.S)
        cls.panels = json.loads(found.group(1))['panels']
        block = results.read(os.path.join(REPO, cls.SLUG, 'expected', 'results.txt'))['T89']
        rows = [results.cells(r) for r in results.rows(block)]
        cls.needs = {r[1]: (r[2], set() if r[3] == '-' else set(r[3].split(', '))) for r in rows if r[0] == 'needs'}
        cls.rounds = {(r[1], c): int(r[2]) for r in rows if r[0] == 'rounds' for c in r[3].split(', ')}

    def group(self, component):
        if component in ('kyverno', 'consul'):
            return component
        return 'sys' if self.needs[component][0] == 'kube-system' else 'ten'

    def test_each_group_starts_in_the_round_t89_gives(self):
        for panel, variant in zip(self.panels, self.VARIANTS):
            lane = {}
            for c in self.needs:
                lane.setdefault(self.group(c), set()).add(self.rounds.get((variant, c)))
            self.assertEqual({g: r.pop() for g, r in lane.items() if len(r) == 1}, panel['lane'], variant)

    def test_the_count_back_and_the_rounds_are_t89s(self):
        for panel, variant in zip(self.panels, self.VARIANTS):
            started = [r for (v, _), r in self.rounds.items() if v == variant]
            self.assertEqual((panel['up'], panel['rounds']), (len(started), max(started)), variant)

    def test_the_default_waits_are_t89s_needs(self):
        waits = {(self.group(c), self.group(n)) for c, (_, needs) in self.needs.items() for n in needs}
        self.assertEqual(waits, {tuple(w) for w in self.panels[0]['waits']})


if __name__ == '__main__':
    unittest.main()
