"""The workflows pass values from GitHub's context to the shell through the environment, and archive only real
release tags."""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import zenodo_release  # noqa: E402

WORKFLOWS = sorted(glob.glob(os.path.join(ROOT, '.github', 'workflows', '*.yml')))


def run_blocks(text: str) -> list[str]:
    """The shell of every run: step, a one-line command or the indented block under 'run: |'."""
    out, lines = [], text.split('\n')
    for i, line in enumerate(lines):
        m = re.match(r'^(\s*)(?:- )?run:\s*(.*)$', line)
        if not m:
            continue
        if m.group(2) not in ('|', '>'):
            out.append(m.group(2))
            continue
        indent, block = len(m.group(1)), []
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                break
            block.append(nxt)
        out.append('\n'.join(block))
    return out


class Workflows(unittest.TestCase):

    def test_there_are_workflows(self):
        self.assertEqual([os.path.basename(p) for p in WORKFLOWS], ['checks.yml', 'zenodo.yml'])

    def test_no_shell_command_expands_an_expression(self):
        for path in WORKFLOWS:
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for block in run_blocks(text):
                with self.subTest(workflow=os.path.basename(path), run=block[:60]):
                    self.assertNotIn('${{', block)

    def test_the_archive_runs_only_for_a_release_tag(self):
        with open(os.path.join(ROOT, '.github', 'workflows', 'checks.yml'), encoding='utf-8') as f:
            text = f.read()
        archive = text[text.index('\n  archive:'):]
        archive = archive[:archive.index('\n  lint:')] if '\n  lint:' in archive else archive
        self.assertNotIn("contains(github.ref_name, '-v')", archive)
        self.assertIn("needs.release.outputs.tag == 'true'", archive)
        self.assertIn('zenodo_release.py --is-release-tag', text)

    def test_the_release_tag_test_is_the_release_tools(self):
        for tag, want in (('seam-aware-architecture-v1.0', 0), ('alpha-v1.10', 0), ('test-val', 1),
                          ('alpha-v1.0-rc1', 1), ('v1.0', 1), ('', 1)):
            with self.subTest(tag=tag):
                self.assertEqual(zenodo_release.main(['--is-release-tag', tag]), want)


if __name__ == '__main__':
    unittest.main()
