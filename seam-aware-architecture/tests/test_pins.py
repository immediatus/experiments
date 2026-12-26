"""The pin check: every cited source location holds its token at the pinned tag, and a changed file is reported."""
import hashlib
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'data'))

from pins import check_pins, file_sha256, files_naming


class PinCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        os.makedirs(os.path.join(self.repo, 'pkg'))
        with open(os.path.join(self.repo, 'pkg', 'a.go'), 'w', encoding='utf-8') as f:
            f.write('package a\n\tcacheTTL := t.Cfg.Ruler.PollInterval\n')
        self.hashes = {'pkg/a.go': file_sha256(self.repo, 'pkg/a.go')}

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_token_on_its_line_passes(self):
        pins = [{'path': 'pkg/a.go', 'line': 2, 'token': 'Ruler.PollInterval'}]
        self.assertEqual(check_pins(self.repo, pins, self.hashes), [])

    def test_a_missing_token_fails_with_path_and_line(self):
        pins = [{'path': 'pkg/a.go', 'line': 1, 'token': 'PollInterval'}]
        failures = check_pins(self.repo, pins, self.hashes)
        self.assertEqual(len(failures), 1)
        self.assertIn('pkg/a.go:1', failures[0])

    def test_a_changed_file_hash_is_reported_before_tokens(self):
        pins = [{'path': 'pkg/a.go', 'line': 2, 'token': 'Ruler.PollInterval'}]
        failures = check_pins(self.repo, pins, {'pkg/a.go': '0' * 64})
        self.assertEqual(len(failures), 1)
        self.assertIn('sha256', failures[0])

    def test_a_line_past_the_end_fails(self):
        pins = [{'path': 'pkg/a.go', 'line': 9, 'token': 'x'}]
        failures = check_pins(self.repo, pins, self.hashes)
        self.assertEqual(len(failures), 1)
        self.assertIn('pkg/a.go:9', failures[0])

    def test_file_sha256_is_the_hash_of_the_bytes(self):
        with open(os.path.join(self.repo, 'pkg', 'a.go'), 'rb') as f:
            self.assertEqual(file_sha256(self.repo, 'pkg/a.go'), hashlib.sha256(f.read()).hexdigest())



class FilesNaming(unittest.TestCase):
    def test_lists_the_non_test_go_files_under_pkg_that_name_a_token(self):
        with tempfile.TemporaryDirectory() as repo:
            for rel, text in (('pkg/a/a.go', 'x := l.Getter(u)'), ('pkg/a/a_test.go', 'l.Getter(u)'),
                              ('pkg/b/b.go', 'nothing here'), ('vendor/c/c.go', 'Getter'), ('pkg/c/c.md', 'Getter')):
                os.makedirs(os.path.dirname(os.path.join(repo, rel)), exist_ok=True)
                with open(os.path.join(repo, rel), 'w', encoding='utf-8') as f:
                    f.write(text)
            self.assertEqual(files_naming(repo, 'Getter'), ['pkg/a/a.go'])


if __name__ == '__main__':
    unittest.main()
