"""The split between proper tests and simulation tests, kept by file names: a file whose name ends in _runs or
_scenarios holds simulation tests and experiment.json lists it whole; any other file holds proper tests, and
experiment.json may list one of its tests by name, a slow test among a mechanism's fast ones, but never the whole
file. A fast test therefore cannot hide in a file listed whole, as the configuration tests of Cairn's versions did.

Run: python3 -m unittest discover -s tests -p test_simulation_files.py
"""
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SUFFIXES = ('_runs', '_scenarios')


def listed(manifest):
    """The simulation_tests entries of an experiment.json, as a list of names."""
    with open(manifest, encoding='utf-8') as f:
        return json.load(f)['simulation_tests']


def problems(entries, files):
    """What breaks the naming rule, for the entries of experiment.json and the test module names of tests/."""
    out = []
    whole = {e for e in entries if '.' not in e}
    for e in sorted(whole):
        if not e.endswith(SUFFIXES):
            out.append('%s is listed whole but its name does not end in _runs or _scenarios' % e)
    for f in sorted(files):
        if f.endswith(SUFFIXES) and f not in whole:
            out.append('%s holds simulation tests by its name but is not listed whole' % f)
    for e in sorted(entries):
        parts = e.split('.')
        if len(parts) == 2:
            out.append('%s lists a class; list its file whole or its slow tests by name' % e)
        if len(parts) == 3 and parts[0].endswith(SUFFIXES):
            out.append('%s names one test of a file that is listed whole' % e)
    return out


def modules():
    return [n[:-3] for n in os.listdir(HERE) if n.startswith('test_') and n.endswith('.py')]


class SimulationFilesTest(unittest.TestCase):
    def test_the_simulation_list_follows_the_file_names(self):
        self.assertEqual(problems(listed(os.path.join(HERE, '..', 'experiment.json')), modules()), [])

    def test_a_fast_file_listed_whole_is_caught(self):
        self.assertEqual(problems(['test_v2'], ['test_v2']),
                         ['test_v2 is listed whole but its name does not end in _runs or _scenarios'])

    def test_an_unlisted_runs_file_is_caught(self):
        self.assertEqual(problems([], ['test_v2_runs']),
                         ['test_v2_runs holds simulation tests by its name but is not listed whole'])

    def test_a_class_entry_and_a_test_of_a_runs_file_are_caught(self):
        self.assertEqual(problems(['test_v2_runs', 'test_v2_runs.SimTest.test_x', 'test_rca.ForkTest'], ['test_v2_runs']),
                         ['test_rca.ForkTest lists a class; list its file whole or its slow tests by name',
                          'test_v2_runs.SimTest.test_x names one test of a file that is listed whole'])


if __name__ == '__main__':
    unittest.main()
