"""The conformance suite against the real runtime: asyncio, loopback TCP and files.

Run: python3 -m unittest discover -s tests
"""
import tempfile
import unittest

import model_path  # noqa: F401
from cairn.rt.real import RealCluster
from conformance import Conformance


class RealEnv:
    seed = 1

    def __init__(self):
        self._dir = tempfile.TemporaryDirectory(prefix='cairn-conformance-')
        self.cluster = RealCluster(self._dir.name, seed=self.seed)

    def node(self, name, zone='z0'):
        return self.cluster.node(name, zone)

    def go(self, rt, coro):
        self.cluster.spawn(rt, coro, 'scenario')

    def run(self, seconds):
        self.cluster.run(seconds)

    def crash(self, name, host=False):
        self.cluster.crash(name, host=host)

    def restart(self, name, main):
        self.cluster.restart(name, main)

    def spans(self):
        return self.cluster.spans()

    def calls(self):
        return self.cluster.calls()

    def end(self):
        self.cluster.end()
        out = list(self.cluster.errors)
        self.cluster.errors.clear()
        return out

    def close(self):
        self.cluster.close()
        errors = self.cluster.errors
        self._dir.cleanup()
        assert not errors, errors


class RealConformance(Conformance, unittest.TestCase):
    def make_env(self):
        return RealEnv()


if __name__ == '__main__':
    unittest.main()
