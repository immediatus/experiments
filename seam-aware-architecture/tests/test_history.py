"""Each version that has mechanisms has its diagram.

The diagram is drawn before the version's mechanisms are built, so the instruments that later extract the
architecture from the running system cannot have shaped it. The experiment entered this repository in one commit,
so the repository's history cannot record that order, and this test checks only what the working tree can show:
a version that has any mechanism file has its diagram.

Run: python3 -m unittest discover -s tests -p test_history.py
"""
import os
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


class History(unittest.TestCase):
    def test_a_version_with_mechanisms_has_its_diagram(self):
        for version, paths in MECHANISMS.items():
            if any(present(p) for p in paths):
                self.assertTrue(present(diagram(version)), f'v{version} has mechanisms but no {diagram(version)}')


if __name__ == '__main__':
    unittest.main()
