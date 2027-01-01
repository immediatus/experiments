"""conventions checks the rules of CONVENTIONS.md section 3 that a linter cannot see, in every experiment: a builtin
sum only counts or adds integers, files in model/ have no __main__ block, and every public model function has a
docstring that names its parameters, or its module's shared parameters do."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import conventions  # noqa: E402


def _experiment(d, files):
    for rel, text in files.items():
        path = os.path.join(d, 'exp', rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
    return conventions.check(d, 'exp')


def _problems(files):
    with tempfile.TemporaryDirectory() as d:
        return _experiment(d, files)


GOOD = '"""A model."""\n\n\ndef area(width, height):\n    """The area of a width by height rectangle."""\n    return width * height\n'


class Sums(unittest.TestCase):

    def test_a_float_sum_is_named_by_file_and_line(self):
        problems = _problems({'model/m.py': GOOD, 'reproduce.py': 'xs = [0.1, 0.2]\nprint(sum(xs))\n'})
        self.assertEqual(problems, ['exp/reproduce.py:2: builtin sum of what may be floats; use math.fsum, '
                                    'or mark an integer sum with the comment "# integer sum"'])

    def test_counting_and_marked_integer_sums_pass(self):
        source = ('xs = [1, 2]\n'
                  'a = sum(1 for x in xs)\n'
                  'b = sum(x > 1 for x in xs)\n'
                  'c = sum(xs)  # integer sum\n'
                  'd = sum(\n    x for x in xs  # integer sum\n)\n')
        self.assertEqual(_problems({'sections/part1.py': source}), [])

    def test_sums_in_nested_packages_count_and_tests_do_not(self):
        problems = _problems({'model/pkg/__init__.py': '', 'model/pkg/m.py': '"""M."""\nX = sum([0.5])\n',
                              'tests/test_m.py': 'X = sum([0.5])\n'})
        self.assertEqual([p.split(':')[0] for p in problems], ['exp/model/pkg/m.py'])


class MainBlocks(unittest.TestCase):

    def test_a_main_block_in_model_is_refused(self):
        source = GOOD + '\n\nif __name__ == "__main__":\n    print(area(1, 2))\n'
        self.assertEqual(_problems({'model/pkg/run.py': source}),
                         ['exp/model/pkg/run.py:9: a __main__ block in model/, whose files are libraries'])

    def test_a_main_block_outside_model_passes(self):
        self.assertEqual(_problems({'data/fetch.py': 'if __name__ == "__main__":\n    pass\n'}), [])


class Docstrings(unittest.TestCase):

    def test_a_public_function_without_a_docstring_is_refused(self):
        problems = _problems({'model/m.py': '"""M."""\n\n\ndef f(x):\n    return x\n'})
        self.assertEqual(problems, ['exp/model/m.py:4: public function f has no docstring'])

    def test_each_parameter_the_docstring_leaves_out_is_named(self):
        source = '"""M."""\n\n\ndef f(rate, *, seed=0, **extra):\n    """Scales by rate."""\n    return rate\n'
        self.assertEqual(_problems({'model/m.py': source}),
                         ["exp/model/m.py:4: the docstring of f does not name seed, extra"])

    def test_shared_parameters_private_functions_and_methods_pass(self):
        source = ('"""M.\n\nShared parameters:\n- `rng`: the seeded generator\n"""\n\n\n'
                  'def draw(rng):\n    """One draw."""\n    return rng.random()\n\n\n'
                  'def _helper(x):\n    return x\n\n\n'
                  'class C:\n    def method(self, y):\n        return y\n')
        self.assertEqual(_problems({'model/m.py': source}), [])

    def test_only_model_functions_need_docstrings(self):
        self.assertEqual(_problems({'sections/part1.py': 'def t1(x):\n    return x\n'}), [])


class CommandLine(unittest.TestCase):

    def test_main_exits_1_on_a_problem_and_0_when_clean(self):
        with tempfile.TemporaryDirectory() as d:
            _experiment(d, {'model/m.py': GOOD, 'experiment.json': '{}'})
            self.assertEqual(conventions.main([os.path.join(d, 'exp')], quiet=True), 0)
            _experiment(d, {'reproduce.py': 'print(sum([0.5]))\n'})
            self.assertEqual(conventions.main([os.path.join(d, 'exp')], quiet=True), 1)


if __name__ == '__main__':
    unittest.main()
