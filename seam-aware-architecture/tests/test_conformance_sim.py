"""The conformance suite against the simulation runtime.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World
from conformance import Conformance


class SimEnv:
    seed = 1

    def __init__(self):
        self.world = World(seed=self.seed)
        self.world.writeback(None)  # the contract both runtimes give a component is POSIX's

    def node(self, name, zone='z0'):
        return self.world.node(name, zone)

    def go(self, rt, coro):
        rt.spawn(coro, 'scenario')

    def run(self, seconds):
        self.world.run(until=self.world.now() + seconds)

    def crash(self, name, host=False):
        self.world.crash(name, host=host)

    def restart(self, name, main):
        self.world.restart(name, main)

    def spans(self):
        return self.world.recorder.spans

    def calls(self):
        return self.world.recorder.calls

    def end(self):
        self.world.end()
        out = list(self.world.errors)
        self.world.errors.clear()
        return out

    def close(self):
        self.world.end()
        assert not self.world.errors, self.world.errors


class SimConformance(Conformance, unittest.TestCase):
    def make_env(self):
        return SimEnv()


if __name__ == '__main__':
    unittest.main()
