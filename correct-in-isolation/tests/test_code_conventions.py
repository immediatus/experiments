"""Checks the code rules of the repository's CONVENTIONS.md that a linter cannot see: every public model function's
docstring names its parameters, or its module's list of shared parameters does; a builtin sum only counts or adds
integers, every other sum being math.fsum; each random draw the model uses is written once; and the index of
sections in reproduce.py lists exactly the sections each part defines.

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


def shared_parameters(doc):
    """The names a module docstring defines under its 'Shared parameters' heading: one '- name' entry per line."""
    if 'Shared parameters' not in doc:
        return set()
    block = doc.split('Shared parameters', 1)[1]
    return set(re.findall(r'^- `?(\w+)`?', block, re.M))


def expand(ranges):
    """Section numbers from text such as 'T1 to T5, T19, T22 to T24'."""
    out = set()
    for a, b in re.findall(r'T(\d+)(?: to T(\d+))?', ranges):
        out |= set(range(int(a), int(b or a) + 1))
    return out


class Docstrings(unittest.TestCase):
    """Every public model function names each parameter in its docstring or in its module's shared parameters."""

    def test_model_docstrings_name_their_parameters(self):
        for path in code_files(('model',)):
            tree = ast.parse(read(path))
            shared = shared_parameters(ast.get_docstring(tree) or '')
            for node in tree.body:
                if not isinstance(node, ast.FunctionDef) or node.name.startswith('_'):
                    continue
                doc = ast.get_docstring(node) or ''
                params = [a.arg for a in node.args.args + node.args.kwonlyargs]
                missing = [p for p in params if p not in shared and not re.search(r'\b%s\b' % p, doc)]
                with self.subTest(function='%s:%s' % (path, node.name)):
                    self.assertEqual(missing, [])


class Sums(unittest.TestCase):
    """A builtin sum counts (a generator of 1 or of a comparison) or carries the comment '# integer sum'."""

    def test_floating_sums_use_fsum(self):
        for path in code_files():
            text = read(path)
            lines = text.split('\n')
            for node in ast.walk(ast.parse(text)):
                if not (isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'sum'):
                    continue
                arg = node.args[0]
                counts = isinstance(arg, ast.GeneratorExp) and (
                    (isinstance(arg.elt, ast.Constant) and arg.elt.value == 1) or isinstance(arg.elt, ast.Compare))
                marked = any('# integer sum' in lines[i - 1] for i in range(node.lineno, node.end_lineno + 1))
                with self.subTest(call='%s:%d' % (path, node.lineno)):
                    self.assertTrue(counts or marked)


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
