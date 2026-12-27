"""Seeded randomness: one stream per (seed, node, name), stable across processes and hash seeds.

Run: python3 -m unittest discover -s tests
"""
import os
import subprocess
import sys
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE = ('import sys; sys.path.insert(0, %r); from cairn.rt.sim import World; '
         'print(World(seed=1).node("a").rng("net").random())' % os.path.join(HERE, '..', 'model'))


def draws(seed, node, name, n=5):
    rng = World(seed=seed).node(node).rng(name)
    return [rng.random() for _ in range(n)]


class RngTest(unittest.TestCase):
    def test_same_seed_node_name_same_stream(self):
        self.assertEqual(draws(1, 'a', 'net'), draws(1, 'a', 'net'))

    def test_different_names_nodes_and_seeds_differ(self):
        base = draws(1, 'a', 'net')
        self.assertNotEqual(base, draws(1, 'a', 'disk'))
        self.assertNotEqual(base, draws(1, 'b', 'net'))
        self.assertNotEqual(base, draws(2, 'a', 'net'))

    def test_same_object_for_same_name(self):
        rt = World(seed=1).node('a')
        self.assertIs(rt.rng('net'), rt.rng('net'))

    def test_stable_across_hash_seeds(self):
        out = []
        for hash_seed in ('0', '1'):
            env = dict(os.environ, PYTHONHASHSEED=hash_seed)
            out.append(subprocess.run([sys.executable, '-c', PROBE], env=env, capture_output=True,
                                      text=True, check=True).stdout)
        self.assertEqual(out[0], out[1])
        self.assertTrue(out[0].strip())


if __name__ == '__main__':
    unittest.main()
