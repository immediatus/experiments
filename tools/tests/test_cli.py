"""options reads a script's command line, and stops before any work on --help or an option it does not document."""
import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import cli  # noqa: E402


def _stop(argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cli.options(argv, 'usage', **kw)
        except SystemExit as stop:
            return stop.code, out.getvalue(), err.getvalue()
    raise AssertionError('options did not stop on %r' % argv)


class Options(unittest.TestCase):

    def test_flags_values_and_a_choice_are_read_in_any_order(self):
        got = cli.options(['--out', 'x.json', 'gpqa', '--check'], 'usage', flags=('--check',), values=('--out',),
                          choices=('lite', 'gpqa'))
        self.assertEqual(got, {'--check': True, '--out': 'x.json', 'choice': 'gpqa'})
        self.assertEqual(cli.options([], 'usage', flags=('--check',), values=('--out',), choices=('lite', 'gpqa')),
                         {'--check': False, '--out': None, 'choice': None})

    def test_help_prints_the_usage_and_exits_0(self):
        for flag in ('-h', '--help'):
            self.assertEqual(_stop(['--check', flag], flags=('--check',)), (0, 'usage\n', ''))

    def test_anything_undocumented_exits_2_with_the_usage(self):
        for argv in (['--chekc'], ['extra'], ['--out'], ['lite', 'gpqa'], ['--check', '--check']):
            with self.subTest(argv=argv):
                code, out, err = _stop(argv, flags=('--check',), values=('--out',), choices=('lite', 'gpqa'))
                self.assertEqual((code, out), (2, ''))
                self.assertTrue(err.endswith('\n\nusage\n'), err)
                self.assertIn(repr(argv[-1]), err)


class WriteText(unittest.TestCase):

    def test_it_creates_the_folder_and_writes_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'new', 'copy', 'x.json')
            self.assertEqual(cli.write_text(path, '{"\u03c1": 1}\n'), path)
            with open(path, encoding='utf-8') as f:
                self.assertEqual(f.read(), '{"\u03c1": 1}\n')

    def test_a_bare_file_name_writes_into_the_current_folder(self):
        with tempfile.TemporaryDirectory() as d:
            here = os.getcwd()
            os.chdir(d)
            try:
                cli.write_text('x.txt', 'a')
                self.assertTrue(os.path.isfile(os.path.join(d, 'x.txt')))
            finally:
                os.chdir(here)


if __name__ == '__main__':
    unittest.main()
