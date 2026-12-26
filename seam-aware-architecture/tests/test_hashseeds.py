"""The helper that runs a snippet once under each hash seed: each run has its own seed, so a snippet that prints a
string's hash prints two different values, and a run that fails raises."""
import subprocess
import unittest

import model_path  # noqa: F401
from hashseeds import under_hash_seeds


class HashSeedsTest(unittest.TestCase):
    def test_each_run_has_its_own_hash_seed(self):
        out = under_hash_seeds("print(hash('seam'))")
        self.assertEqual(len(out), 2)
        self.assertNotEqual(out[0], out[1])

    def test_the_same_snippet_prints_the_same_words_when_it_does_not_hash(self):
        self.assertEqual(under_hash_seeds("print('a', 1)"), [['a', '1'], ['a', '1']])

    def test_a_failing_run_raises(self):
        with self.assertRaises(subprocess.CalledProcessError):
            under_hash_seeds('raise SystemExit(3)')


if __name__ == '__main__':
    unittest.main()
