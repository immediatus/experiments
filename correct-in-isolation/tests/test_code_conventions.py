"""Checks the code rules of this experiment that neither a linter nor tools/conventions.py sees: each random draw the
model uses is written once, and the index of sections in reproduce.py lists exactly the sections each part defines.
tools/conventions.py checks the rules every experiment shares (sums, docstrings, no __main__ in model/).

Run: python3 -m unittest discover -s tests
"""
import ast
import glob
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
CODE = ('model', 'sections', 'data', 'audit', 'cluster')


def read(path):
    """The text of a file under the experiment, as UTF-8."""
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return f.read()


def code_files(folders=CODE):
    """Paths, relative to the experiment, of every Python file in the given folders."""
    out = []
    for folder in folders:
        out += sorted(os.path.relpath(p, ROOT).replace(os.sep, '/') for p in glob.glob(os.path.join(ROOT, folder, '*.py')))
    return out


def expand(ranges):
    """Section numbers from text such as 'T1 to T5, T19, T22 to T24'."""
    out = set()
    for a, b in re.findall(r'T(\d+)(?: to T(\d+))?', ranges):
        out |= set(range(int(a), int(b or a) + 1))
    return out


class Draws(unittest.TestCase):
    """The Pareto draw is written once, in model/draws.py, and every module and section calls it."""

    def test_one_pareto_draw(self):
        pattern = re.compile(r'rng\.random\(\)\)\s*\*\*\s*\(-1')
        places = [path for path in code_files() if pattern.search(read(path))]
        self.assertEqual(places, ['model/draws.py'])


class SectionIndex(unittest.TestCase):
    """The docstring of reproduce.py lists, part by part, exactly the sections each part's module defines."""

    def test_reproduce_lists_every_section_of_every_part(self):
        doc = ast.get_docstring(ast.parse(read('reproduce.py')))
        for part in range(1, 7):
            tree = ast.parse(read('sections/part%d.py' % part))
            defined = {int(n.name[1:]) for n in tree.body if isinstance(n, ast.FunctionDef) and re.fullmatch(r't\d+', n.name)}
            listed = re.search(r'Part %d\s+\([^)]*\):\s+(.*?)\.(?=\s+Part|\s+The)' % part, doc, re.S)
            with self.subTest(part=part):
                self.assertIsNotNone(listed)
                self.assertEqual(expand(listed.group(1)), defined)


if __name__ == '__main__':
    unittest.main()
