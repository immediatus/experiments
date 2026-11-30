"""check_all finds every experiment and runs every check, and fails when any check fails."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import check_all  # noqa: E402


def _repo(d):
    os.makedirs(os.path.join(d, 'tools'))
    for slug in ('alpha', 'beta'):
        os.makedirs(os.path.join(d, slug, 'tests'))
        with open(os.path.join(d, slug, 'experiment.json'), 'w', encoding='utf-8') as f:
            json.dump({'slug': slug, 'posts': []}, f)
    os.makedirs(os.path.join(d, 'not-an-experiment'))
    return d


class CheckAllTest(unittest.TestCase):

    def test_finds_only_folders_with_a_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(check_all.experiments(_repo(d)), ['alpha', 'beta'])

    def test_fast_checks_cover_every_experiment(self):
        with tempfile.TemporaryDirectory() as d:
            names = [name for name, _ in check_all.steps(_repo(d), full=False)]
        for expected in ('tools tests', 'repository layout', 'python 3.10 floor', 'compile', 'lint', 'alpha tests', 'alpha docs',
                         'alpha figures', 'beta tests', 'beta docs', 'beta figures'):
            self.assertIn(expected, names)
        self.assertFalse(any(n.endswith('reproduction') for n in names))

    def test_full_adds_the_reproduction(self):
        with tempfile.TemporaryDirectory() as d:
            names = [name for name, _ in check_all.steps(_repo(d), full=True)]
        self.assertIn('alpha reproduction', names)
        self.assertIn('beta reproduction', names)

    def test_full_reproduces_under_two_hash_seeds(self):
        with tempfile.TemporaryDirectory() as d:
            plan = dict(check_all.steps(_repo(d), full=True))
        seeds = {argv[1] for name, argv in plan.items() if name.startswith('alpha reproduction')}
        self.assertEqual(seeds, {'PYTHONHASHSEED=0', 'PYTHONHASHSEED=1'})

    def test_only_limits_the_experiment_checks_to_one_series(self):
        with tempfile.TemporaryDirectory() as d:
            names = [name for name, _ in check_all.steps(_repo(d), full=True, only='beta')]
        self.assertIn('lint', names)
        self.assertIn('beta reproduction', names)
        self.assertFalse([n for n in names if n.startswith('alpha')])

    def test_only_refuses_a_folder_that_is_not_an_experiment(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                check_all.steps(_repo(d), full=True, only='not-an-experiment')

    def test_seed_limits_the_reproduction_to_one_hash_seed(self):
        with tempfile.TemporaryDirectory() as d:
            names = [name for name, _ in check_all.steps(_repo(d), full=True, only='beta', seed=1)]
        self.assertIn('beta reproduction, hash seed 1', names)
        self.assertNotIn('beta reproduction', names)

    def test_the_command_line_takes_a_seed(self):
        self.assertEqual(check_all.parse_args(['--full', '--only', 'beta', '--seed', '1']), (True, 'beta', 1))
        self.assertEqual(check_all.parse_args(['--full', '--seed', '0']), (True, None, 0))
        for bad in (['--seed', '0'], ['--full', '--seed', '2'], ['--full', '--seed']):
            with self.assertRaises(ValueError):
                check_all.parse_args(bad)

    def test_a_release_tag_scopes_the_run_to_its_series(self):
        self.assertEqual(check_all.scope(['--full', '--tag', 'adoption-mechanics-v1.1', '--seed', '0']),
                         ['--full', '--only', 'adoption-mechanics', '--seed', '0'])
        self.assertEqual(check_all.scope(['--tag', 'refs/tags/beta-v2.0']), ['--only', 'beta'])
        self.assertEqual(check_all.scope(['--list', '--tag', 'beta-v2.0']), ['--list', '--only', 'beta'])

    def test_any_other_tag_leaves_the_run_whole(self):
        self.assertEqual(check_all.scope(['--full', '--tag', 'v1.0']), ['--full'])
        self.assertEqual(check_all.scope(['--tag', '']), [])
        self.assertEqual(check_all.scope(['--full']), ['--full'])

    def test_experiments_prints_the_list_ci_reproduces(self):
        with tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(check_all.main_list(_repo(d), None), 0)
        self.assertEqual(json.loads(out.getvalue()), ['alpha', 'beta'])

    def test_the_command_line_takes_only_with_a_series(self):
        self.assertEqual(check_all.parse_args(['--full', '--only', 'beta']), (True, 'beta', None))
        self.assertEqual(check_all.parse_args(['--only', 'beta']), (False, 'beta', None))
        self.assertEqual(check_all.parse_args([]), (False, None, None))
        for bad in (['--only'], ['--fast'], ['--only', 'a', 'b']):
            with self.assertRaises(ValueError):
                check_all.parse_args(bad)

    def test_run_announces_each_step_before_it_runs(self):
        with tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                check_all.run([('first', [sys.executable, '-c', 'pass']), ('second', [sys.executable, '-c', 'pass'])], d)
        lines = out.getvalue().splitlines()
        self.assertEqual([lines.index('...  first'), lines.index('...  second')], [0, 2])

    def test_run_fails_when_any_step_fails(self):
        ok = ('passes', [sys.executable, '-c', 'pass'])
        bad = ('fails', [sys.executable, '-c', 'raise SystemExit(3)'])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(check_all.run([ok, ok], d, quiet=True), 0)
            self.assertEqual(check_all.run([ok, bad, ok], d, quiet=True), 1)


if __name__ == '__main__':
    unittest.main()
