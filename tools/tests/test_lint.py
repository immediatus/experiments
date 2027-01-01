"""lint runs ruff when it is installed and otherwise a standard-library check that catches unused imports,
imports of another module's private names, imports inside a function, open() without an encoding and open() outside
a with statement."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import lint  # noqa: E402


def _check(source):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'm.py')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(source)
        return lint.fallback([path])


class LintTest(unittest.TestCase):

    def test_clean_module_passes(self):
        self.assertEqual(_check('import math\n\nprint(math.pi)\n'), [])

    def test_unused_import_fails(self):
        self.assertTrue(any('unused import os' in e for e in _check('import os\nimport math\n\nprint(math.pi)\n')))

    def test_unused_from_import_fails(self):
        self.assertTrue(any('unused import floor' in e for e in _check('from math import floor, pi\n\nprint(pi)\n')))

    def test_private_import_fails(self):
        self.assertTrue(any('private name _helper' in e for e in _check('from other import _helper\n\n_helper()\n')))

    def test_open_without_encoding_fails(self):
        self.assertTrue(any('encoding' in e for e in _check('with open("x.txt") as f:\n    pass\n')))

    def test_binary_open_and_explicit_encoding_pass(self):
        self.assertEqual(_check('with open("x", "rb") as a, open("y", encoding="utf-8") as b:\n    pass\n'), [])

    def test_open_outside_a_with_fails(self):
        for source in ('data = open("x", encoding="utf-8").read()\n', 'f = open("x", encoding="utf-8")\n',
                       'import json\n\njson.dump({}, open("x", "w", encoding="utf-8"))\n'):
            with self.subTest(source=source):
                self.assertTrue(any('open() outside a with' in e for e in _check(source)), _check(source))

    def test_open_that_is_closed_at_once_or_chosen_in_a_with_passes(self):
        self.assertEqual(_check('open("x", "w", encoding="utf-8").close()\n'
                                'with open("a", encoding="utf-8") if 1 else open("b", encoding="utf-8") as f:\n'
                                '    pass\n'), [])

    def test_reexport_marked_noqa_passes(self):
        self.assertEqual(_check('from math import (  # noqa: F401\n    floor, pi)\n'), [])

    def test_import_inside_a_function_fails(self):
        self.assertTrue(any('import inside a function' in e for e in _check('def f():\n    import math\n    return math.pi\n')))

    def test_nested_function_import_is_reported_once_and_noqa_honored(self):
        nested = _check('def outer():\n    def inner():\n        import math\n        return math.pi\n    return inner()\n')
        self.assertEqual(len([e for e in nested if 'import inside a function' in e]), 1)
        self.assertEqual(_check('def f():\n    import math  # noqa: PLC0415\n    return math.pi\n'), [])

    def test_import_at_module_top_passes(self):
        self.assertEqual(_check('import math\n\n\ndef f():\n    return math.pi\n'), [])

    def test_name_used_only_in_a_string_annotation_is_used(self):
        self.assertEqual(_check('import typing\n\nx: "typing.Any" = 1\n'), [])


    def test_io_open_and_path_text_methods_without_an_encoding_fail(self):
        for source in ('import io\n\nwith io.open("x") as f:\n    pass\n',
                       'from pathlib import Path\n\nwith Path("x").open() as f:\n    pass\n',
                       'from pathlib import Path\n\nPath("x").read_text()\n',
                       'import pathlib\n\npathlib.Path("x").write_text("y")\n'):
            with self.subTest(source=source):
                self.assertTrue(any('without an encoding' in e for e in _check(source)), _check(source))

    def test_path_text_methods_with_an_encoding_or_in_binary_pass(self):
        self.assertEqual(_check('from pathlib import Path\n\nPath("x").read_text(encoding="utf-8")\n'
                                'with Path("x").open("rb") as f:\n    pass\n'), [])

    def test_a_bare_noqa_or_a_list_of_codes_with_f401_passes(self):
        for line in ('import os  # noqa\n', 'import os  # noqa: E402, F401\n', 'import os  # noqa:F401\n'):
            with self.subTest(line=line):
                self.assertEqual(_check(line), [])

    def test_a_noqa_for_another_code_does_not_hide_an_unused_import(self):
        self.assertTrue(any('unused import os' in e for e in _check('import os  # noqa: E402\n')))

    def test_assigning_a_name_does_not_use_its_import(self):
        self.assertTrue(any('unused import os' in e for e in _check('import os\n\nos = 1\n')))


class CommandLine(unittest.TestCase):

    def test_a_path_that_does_not_exist_is_an_error(self):
        self.assertEqual(lint.main(['/nonexistent/x.py']), 2)


if __name__ == '__main__':
    unittest.main()
