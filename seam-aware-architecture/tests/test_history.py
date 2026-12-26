"""Each version's diagram is drawn before its mechanisms exist.

The diagram is frozen in history first, so the instruments that later extract the architecture from
the running system cannot have shaped it. The rule has two halves:
- in the working tree, a version that has any mechanism file has its diagram;
- in history, the commit that added the diagram is a strict ancestor of the first commit that added
  any of the version's mechanism files. A version with no committed mechanism has nothing to order yet.

Run: python3 -m unittest discover -s tests -p test_history.py
"""
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..'))

# Mechanism files per version, relative to the experiment folder. A directory entry covers every
# file below it. Later versions add their own entries.
MECHANISMS = {
    1: ['model/tally/components/', 'model/tally/versions/v1.py', 'model/tally/workload.py',
        'model/tally/series.py', 'model/tally/supervisor.py'],
    2: ['model/tally/components/compactor.py', 'model/tally/components/store_gateway.py',
        'model/tally/versions/v2.py'],
    3: ['model/tally/components/scheduler.py', 'model/tally/components/frontend.py',
        'model/tally/versions/v3.py'],
    4: ['model/tally/media/bucketcache.py', 'model/tally/components/ruler.py',
        'model/tally/versions/v4.py'],
    5: ['model/tally/media/overrides.py', 'model/tally/media/multikv.py',
        'model/tally/versions/v5.py'],
    6: ['model/tally/media/partition_ring.py', 'model/tally/versions/v6.py'],
}


def diagram(version: int) -> str:
    return f'diagrams/v{version}.mmd'


def present(path: str) -> bool:
    return os.path.exists(os.path.join(ROOT, path))


def git(*args: str) -> str:
    done = subprocess.run(['git', '-C', ROOT, *args], capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ''


def first_added(path: str) -> str:
    """The oldest commit that added a file at or under path, or '' when none has."""
    out = git('log', '--format=%H', '--diff-filter=A', '--reverse', '--', path)
    return out.splitlines()[0] if out else ''


def ancestor(older: str, newer: str) -> bool:
    return subprocess.run(['git', '-C', ROOT, 'merge-base', '--is-ancestor', older, newer],
                          capture_output=True, check=False).returncode == 0


class History(unittest.TestCase):
    def test_a_version_with_mechanisms_has_its_diagram(self):
        for version, paths in MECHANISMS.items():
            if any(present(p) for p in paths):
                self.assertTrue(present(diagram(version)), f'v{version} has mechanisms but no {diagram(version)}')

    def test_each_version_diagram_precedes_its_mechanisms(self):
        for version, paths in MECHANISMS.items():
            commits = [c for c in (first_added(p) for p in paths) if c]
            if not commits:
                continue
            drawn = first_added(diagram(version))
            self.assertTrue(drawn, f'v{version} mechanisms are committed but its diagram is not')
            for commit in commits:
                self.assertNotEqual(drawn, commit, f'v{version} diagram committed together with a mechanism')
                self.assertTrue(ancestor(drawn, commit), f'v{version} mechanism {commit[:7]} precedes its diagram')


if __name__ == '__main__':
    unittest.main()
