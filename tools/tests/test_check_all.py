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


def _with_simulations(d):
    """_repo, with alpha listing one of its two test files as a simulation test."""
    _repo(d)
    with open(os.path.join(d, 'alpha', 'experiment.json'), 'w', encoding='utf-8') as f:
        json.dump({'slug': 'alpha', 'posts': [], 'simulation_tests': ['test_deploy']}, f)
    for name in ('test_deploy', 'test_unit'):
        open(os.path.join(d, 'alpha', 'tests', name + '.py'), 'w', encoding='utf-8').close()
    return d


class CheckAllTest(unittest.TestCase):

    def test_finds_only_folders_with_a_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(check_all.experiments(_repo(d)), ['alpha', 'beta'])

    def test_fast_checks_cover_every_experiment(self):
        with tempfile.TemporaryDirectory() as d:
            names = [step.name for step in check_all.steps(_repo(d), full=False)]
        for expected in ('tools tests', 'repository layout', 'python 3.10 floor', 'compile', 'lint', 'alpha tests', 'alpha docs',
                         'alpha figures', 'beta tests', 'beta docs', 'beta figures'):
            self.assertIn(expected, names)
        self.assertFalse(any(n.endswith('reproduction') for n in names))

    def test_full_adds_the_reproduction(self):
        with tempfile.TemporaryDirectory() as d:
            names = [step.name for step in check_all.steps(_repo(d), full=True)]
        self.assertIn('alpha reproduction', names)
        self.assertIn('beta reproduction', names)

    def test_full_reproduces_under_two_hash_seeds(self):
        with tempfile.TemporaryDirectory() as d:
            plan = check_all.steps(_repo(d), full=True)
        runs = [step for step in plan if step.name.startswith('alpha reproduction')]
        self.assertEqual(sorted(step.seed for step in runs), [0, 1])
        self.assertTrue(all(step.argv[0] == sys.executable for step in runs), 'no POSIX env command')

    def test_every_fast_step_checks_the_conventions_too(self):
        with tempfile.TemporaryDirectory() as d:
            names = [step.name for step in check_all.steps(_repo(d), full=False)]
        self.assertIn('alpha conventions', names)
        self.assertIn('beta conventions', names)

    def test_a_step_runs_under_its_seed_and_a_hung_step_fails(self):
        with tempfile.TemporaryDirectory() as d:
            seed = check_all.Step('seed', [sys.executable, '-c', 'import os, sys; sys.exit(os.environ["PYTHONHASHSEED"] != "1")'], 1)
            hang = check_all.Step('hang', [sys.executable, '-c', 'import time; time.sleep(30)'], timeout=0.5)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(check_all.run([seed], d), 0)
                self.assertEqual(check_all.run([hang], d), 1)
        self.assertIn('timed out after 0.5 s', out.getvalue())

    def test_only_limits_the_experiment_checks_to_one_series(self):
        with tempfile.TemporaryDirectory() as d:
            names = [step.name for step in check_all.steps(_repo(d), full=True, only='beta')]
        self.assertIn('lint', names)
        self.assertIn('beta reproduction', names)
        self.assertFalse([n for n in names if n.startswith('alpha')])

    def test_only_refuses_a_folder_that_is_not_an_experiment(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                check_all.steps(_repo(d), full=True, only='not-an-experiment')

    def test_seed_limits_the_reproduction_to_one_hash_seed(self):
        with tempfile.TemporaryDirectory() as d:
            names = [step.name for step in check_all.steps(_repo(d), full=True, only='beta', seed=1)]
        self.assertIn('beta reproduction, hash seed 1', names)
        self.assertNotIn('beta reproduction', names)

    def test_the_command_line_takes_a_seed(self):
        self.assertEqual(check_all.parse_args(['--full', '--only', 'beta', '--seed', '1']), (True, 'beta', 1))
        self.assertEqual(check_all.parse_args(['--full', '--seed', '0']), (True, None, 0))

    def test_options_are_read_in_any_order(self):
        self.assertEqual(check_all.parse_args(['--only', 'beta', '--full']), (True, 'beta', None))
        self.assertEqual(check_all.parse_args(['--seed', '1', '--only', 'beta', '--full']), (True, 'beta', 1))
        self.assertEqual(check_all.scope(['--tag', 'beta-v2.0', '--full']), ['--only', 'beta', '--full'])
        with self.assertRaises(ValueError):
            check_all.parse_args(['--full', '--full'])
        for bad in (['--seed', '0'], ['--full', '--seed', '2'], ['--full', '--seed']):
            with self.assertRaises(ValueError):
                check_all.parse_args(bad)

    def test_a_release_tag_scopes_the_run_to_its_series(self):
        self.assertEqual(check_all.scope(['--full', '--tag', 'adoption-mechanics-v1.1', '--seed', '0']),
                         ['--only', 'adoption-mechanics', '--full', '--seed', '0'])
        self.assertEqual(check_all.scope(['--tag', 'refs/tags/beta-v2.0']), ['--only', 'beta'])

    def test_any_other_tag_leaves_the_run_whole(self):
        self.assertEqual(check_all.scope(['--full', '--tag', 'v1.0']), ['--full'])
        self.assertEqual(check_all.scope(['--tag', '']), [])
        self.assertEqual(check_all.scope(['--full']), ['--full'])
        with self.assertRaises(ValueError):
            check_all.scope(['--full', '--tag'])

    def test_fast_checks_run_the_proper_tests_only(self):
        with tempfile.TemporaryDirectory() as d:
            plan = {step.name: step.argv for step in check_all.steps(_with_simulations(d), full=False)}
        self.assertEqual(plan['alpha tests'][1:], [os.path.join('alpha', 'reproduce.py'), '--tests'])
        self.assertNotIn('alpha simulation tests', plan)

    def test_full_adds_the_simulation_tests(self):
        with tempfile.TemporaryDirectory() as d:
            plan = {step.name: step.argv for step in check_all.steps(_with_simulations(d), full=True)}
        self.assertEqual(plan['alpha simulation tests'][1:], [os.path.join('alpha', 'reproduce.py'), '--simulation'])
        self.assertNotIn('beta simulation tests', plan)

    def test_the_list_for_continuous_integration_is_gone(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_all.main(['--list']), 2)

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
                check_all.run([check_all.Step('first', [sys.executable, '-c', 'pass']), check_all.Step('second', [sys.executable, '-c', 'pass'])], d)
        lines = out.getvalue().splitlines()
        self.assertEqual([lines.index('...  first'), lines.index('...  second')], [0, 2])

    def test_run_fails_when_any_step_fails(self):
        ok = check_all.Step('passes', [sys.executable, '-c', 'pass'])
        bad = check_all.Step('fails', [sys.executable, '-c', 'raise SystemExit(3)'])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(check_all.run([ok, ok], d, quiet=True), 0)
            self.assertEqual(check_all.run([ok, bad, ok], d, quiet=True), 1)


if __name__ == '__main__':
    unittest.main()
