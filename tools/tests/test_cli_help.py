"""Every command-line tool answers -h and --help the same way: its usage on standard output and exit 0. An option it
does not know prints the usage on standard error, prints nothing on standard output, and exits 2 before any work."""
import os
import subprocess
import sys
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
CLIS = ('check_all.py', 'check_docs.py', 'check_repo.py', 'conventions.py', 'coverage.py', 'lint.py', 'python_floor.py',
        'zenodo_release.py')


def _run(name: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, os.path.join(TOOLS, name), *args], capture_output=True, text=True,
                          encoding='utf-8', timeout=60, cwd=TOOLS)


class Help(unittest.TestCase):

    def test_help_prints_the_usage_and_exits_0(self):
        for name in CLIS:
            for flag in ('-h', '--help'):
                with self.subTest(name=name, flag=flag):
                    r = _run(name, flag)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertIn('usage', r.stdout.lower())
                    self.assertIn(name, r.stdout)

    def test_an_unknown_option_is_refused_with_exit_2(self):
        for name in CLIS:
            with self.subTest(name=name):
                r = _run(name, '--no-such-option')
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertEqual(r.stdout, '')
                self.assertIn('usage', r.stderr.lower())


if __name__ == '__main__':
    unittest.main()
