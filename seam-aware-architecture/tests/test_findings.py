"""The scenario tests' report: each class records what its tests measured, compares it with the frozen findings in
expected/findings.json, and prints it once, at the end, for a refreeze."""
import ast
import contextlib
import io
import json
import os
import tempfile
import unittest

import test_v3_scenarios
import test_v4_scenarios
from findings import FROZEN, ScenarioCase, freeze, stats


def run(case, frozen):
    """Run a ScenarioCase class against the frozen findings `frozen`; returns its printed lines and the result."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'findings.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(frozen, f)
        case.frozen_path = path
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(unittest.TestLoader().loadTestsFromTestCase(case))
    return [line for line in out.getvalue().splitlines() if line], result


class Stats(unittest.TestCase):

    def test_the_median_of_an_even_count_is_the_mean_of_the_two_middle_values(self):
        self.assertEqual(stats([4, 1, 3, 2]), {'min': 1, 'median': 2.5, 'max': 4})

    def test_the_median_of_an_odd_count_is_the_middle_value(self):
        self.assertEqual(stats([3, 1, 2]), {'min': 1, 'median': 2, 'max': 3})

    def test_the_scenario_classes_share_the_one_summary(self):
        self.assertIs(test_v4_scenarios.stats, stats)
        self.assertIs(test_v3_scenarios.stats, stats)


class Report(unittest.TestCase):

    def test_a_class_prints_what_its_tests_recorded_once_at_the_end_with_its_id(self):
        class Two(ScenarioCase):
            def test_a(self):
                self.record('a', 1)

            def test_b(self):
                self.record('b', {'x': [2]})
        lines, result = run(Two, {'test_findings.Two': {'a': 1, 'b': {'x': [2]}}})
        self.assertTrue(result.wasSuccessful(), result.failures)
        self.assertEqual(lines, ['FINDINGS test_findings.Two ' + json.dumps({'a': 1, 'b': {'x': [2]}}, sort_keys=True)])

    def test_classes_do_not_share_their_findings(self):
        class One(ScenarioCase):
            def test_a(self):
                self.record('a', 1)

        class Other(ScenarioCase):
            def test_b(self):
                self.record('b', 2)
        frozen = {'test_findings.One': {'a': 1}, 'test_findings.Other': {'b': 2}}
        self.assertEqual(run(One, frozen)[0] + run(Other, frozen)[0],
                         ['FINDINGS test_findings.One {"a": 1}', 'FINDINGS test_findings.Other {"b": 2}'])


class Frozen(unittest.TestCase):

    def test_a_finding_that_moved_fails_and_names_where(self):
        class Moved(ScenarioCase):
            def test_a(self):
                self.record('a', {'runs': [{'failed': 139}, {'failed': 166}]})
        lines, result = run(Moved, {'test_findings.Moved': {'a': {'runs': [{'failed': 139}, {'failed': 164}]}}})
        self.assertEqual(len(result.failures), 1)
        self.assertIn("a['runs'][1]['failed']: frozen 164, now 166", result.failures[0][1])
        self.assertEqual(len(lines), 1)  # what it measured is still printed, for a refreeze

    def test_a_finding_never_frozen_fails(self):
        class New(ScenarioCase):
            def test_a(self):
                self.record('a', 1)
        _, result = run(New, {})
        self.assertEqual(len(result.failures), 1)
        self.assertIn('test_findings.New a is not frozen', result.failures[0][1])

    def test_a_float_compares_through_its_json_text(self):
        class Float(ScenarioCase):
            def test_a(self):
                self.record('a', (0.1 + 0.2, 1))
        _, result = run(Float, {'test_findings.Float': {'a': [0.30000000000000004, 1]}})
        self.assertTrue(result.wasSuccessful(), result.failures)

    def test_freeze_writes_the_classes_a_log_printed_and_keeps_the_others(self):
        with tempfile.TemporaryDirectory() as d:
            path, log = os.path.join(d, 'findings.json'), os.path.join(d, 'run.log')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'test_v1_scenarios.Scenarios': {'a': 1}, 'test_v2_scenarios.Scenarios': {'b': 2}}, f)
            with open(log, 'w', encoding='utf-8') as f:
                f.write('test_b ... ok\n\nFINDINGS test_v2_scenarios.Scenarios {"b": 3, "c": [1]}\nOK\n')
            self.assertEqual(freeze([log], path), ['test_v2_scenarios.Scenarios'])
            with open(path, encoding='utf-8') as f:
                text = f.read()
        self.assertEqual(json.loads(text), {'test_v1_scenarios.Scenarios': {'a': 1},
                                            'test_v2_scenarios.Scenarios': {'b': 3, 'c': [1]}})
        self.assertTrue(text.endswith('}\n'))

    def test_freeze_refuses_a_log_without_findings(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, 'run.log')
            with open(log, 'w', encoding='utf-8') as f:
                f.write('OK\n')
            with self.assertRaises(ValueError):
                freeze([log], os.path.join(d, 'findings.json'))


class Coverage(unittest.TestCase):
    """The frozen file and the scenario modules name the same findings."""

    def test_every_recorded_finding_is_frozen_and_every_frozen_one_recorded(self):
        here = os.path.dirname(os.path.abspath(__file__))
        recorded = set()
        for name in sorted(os.listdir(here)):
            if name.startswith('test_v') and name.endswith('_scenarios.py'):
                with open(os.path.join(here, name), encoding='utf-8') as f:
                    tree = ast.parse(f.read())
                for cls in tree.body:
                    if isinstance(cls, ast.ClassDef) and any(getattr(b, 'id', '') == 'ScenarioCase' for b in cls.bases):
                        for call in ast.walk(cls):
                            if (isinstance(call, ast.Call) and getattr(call.func, 'attr', '') == 'record'
                                    and isinstance(call.args[0], ast.Constant)):
                                recorded.add((name[:-3] + '.' + cls.name, call.args[0].value))
        with open(FROZEN, encoding='utf-8') as f:
            frozen = {(cls, name) for cls, values in json.load(f).items() for name in values}
        self.assertEqual(sorted(recorded - frozen), [], 'recorded, not frozen')
        self.assertEqual(sorted(frozen - recorded), [], 'frozen, no longer recorded')

class Globals(unittest.TestCase):

    def test_no_scenario_module_keeps_findings_in_a_global(self):
        here = os.path.dirname(os.path.abspath(__file__))
        found = []
        for name in sorted(os.listdir(here)):
            if name.startswith('test_') and name.endswith('.py'):
                with open(os.path.join(here, name), encoding='utf-8') as f:
                    tree = ast.parse(f.read())
                found += [name for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))
                          for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
                          if isinstance(t, ast.Name) and t.id == 'FINDINGS']
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
