"""Checks that the experiment links every file of its code: each code folder has a README that links every file in
it, and the experiment's README links each of those indexes, so a reader arriving from a claim or from the README
can reach any module, test, figure, diagram or stored input by following links.

Run: python3 -m unittest discover -s tests -p test_code_map.py
"""
import glob
import os
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')

FOLDERS = {
    'sections': ('*.py',),
    'model': ('**/*.py', 'cairn/versions/*.json'),
    'tests': ('*.py',),
    'figures': ('*.py', '*.svg'),
    'diagrams': ('*.mmd',),
    'realmode': ('*.py',),
    'data': ('*.py', '*.json'),
}


def read(path):
    """The text of a file under the experiment, as UTF-8."""
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return f.read()


class CodeMap(unittest.TestCase):
    """Every file is linked from its folder readme; the readme links every index."""

    def test_every_file_is_linked_from_its_folder_readme(self):
        for folder, patterns in FOLDERS.items():
            index = read(os.path.join(folder, 'README.md'))
            for pattern in patterns:
                for path in glob.glob(os.path.join(ROOT, folder, pattern), recursive=True):
                    rel = os.path.relpath(path, os.path.join(ROOT, folder)).replace(os.sep, '/')
                    if '__pycache__' in rel:
                        continue
                    with self.subTest(file='%s/%s' % (folder, rel)):
                        self.assertIn('](%s)' % rel, index)

    def test_the_readme_links_every_index(self):
        readme = read('README.md')
        for folder in FOLDERS:
            with self.subTest(folder=folder):
                self.assertIn('](%s/README.md)' % folder, readme)


if __name__ == '__main__':
    unittest.main()
