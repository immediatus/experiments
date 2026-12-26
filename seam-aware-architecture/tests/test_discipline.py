"""The rules that keep the experiment honest.

1. Components import only the runtime interface and pure standard-library modules, so they cannot read
   the wall clock, draw unseeded randomness, or reach the network or disk behind the runtime's back.
2. Instruments never import the ground-truth recorder, so what they find is found, not read.
3. A whole run (loss, a crash with messages in flight, a restart, a failure) is identical event for event
   under PYTHONHASHSEED 0 and 1.

Run: python3 -m unittest discover -s tests
"""
import ast
import os
import subprocess
import sys
import tempfile
import unittest

import model_path  # noqa: F401
from tally.rt.real import RealRuntime
from tally.rt.sim import SimRuntime

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, '..', 'model')
TALLY = os.path.join(MODEL, 'tally')

ALLOWED = {'__future__', 'dataclasses', 'heapq', 'bisect', 'json', 'math', 'hashlib', 'enum', 'typing',
           'collections', 'functools', 'itertools', 're', 'struct', 'zlib', 'base64'}

RUN = r'''
import sys
sys.path.insert(0, %r)
from tally.rt.api import RpcTimeout, RpcUnavailable
from tally.rt.sim import World

world = World(seed=11)
world.net.latency(lambda rng, src, dst: rng.expovariate(200.0))
world.net.drop_rate(0.05)
nodes = {name: world.node(name, zone) for name, zone in (('a', 'z1'), ('b', 'z2'), ('c', 'z3'))}
state = {}

def install(rt):
    async def put(caller, payload):
        key = payload['k']
        state.setdefault(rt.name, {})[key] = payload['v']
        await rt.disk.append('log', ('%%s=%%s;' %% (key, payload['v'])).encode())
        rt.metric('puts', 1, peer=caller)
        return {'n': len(state[rt.name])}
    rt.serve('put', put)

for rt in nodes.values():
    install(rt)

def client(rt, peers):
    async def run():
        rng = rt.rng('client')
        for i in range(200):
            target = peers[rng.randrange(len(peers))]
            with rt.span('op', i=i):
                try:
                    await rt.rpc(target, 'put', {'k': 'k%%d' %% (i %% 7), 'v': i}, 0.05)
                except (RpcTimeout, RpcUnavailable):
                    pass
            await rt.sleep(rng.uniform(0.0, 0.01))
    return run()

async def faulty(rt):
    await rt.sleep(0.3)
    raise ValueError(repr(object()))  # an address in the message must not reach the digest

nodes['a'].spawn(faulty(nodes['a']), 'faulty')
nodes['a'].spawn(client(nodes['a'], ['b', 'c']), 'client')
nodes['b'].spawn(client(nodes['b'], ['a', 'c']), 'client')
world.run(until=0.5)
world.crash('c')
world.run(until=0.8)

async def main(rt):
    install(rt)
world.restart('c', main)
world.run()
world.end()
assert [type(e).__name__ for _, e in world.errors] == ['ValueError'], world.errors
print(len(world.recorder.calls), world.trace_hash())
''' % MODEL


def imports_of(path, model_root):
    """Every module a file imports, fully qualified: relative imports resolved against the file's
    package, and each name brought in by `from X import n` reported as X.n too."""
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    package = os.path.relpath(os.path.dirname(path), model_root).split(os.sep)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            module = '.'.join(base + ([node.module] if node.module else []))
            yield module
            for alias in node.names:
                yield module + '.' + alias.name


def python_files(root, skip=()):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != '__pycache__')
        rel = os.path.relpath(dirpath, root)
        if any(rel == s or rel.startswith(s + os.sep) for s in skip):
            continue
        for name in sorted(filenames):
            if name.endswith('.py'):
                yield os.path.join(dirpath, name)


COMPONENT_SKIP = ('rt', 'instruments', 'scenario')  # the runtime, the instruments and the harness
SUPERVISOR = 'supervisor.py'  # real mode's process manager builds the real runtime: harness, not component


def component_violations(model_root=MODEL):
    """Components may import pure standard-library modules, the runtime interface, and each other;
    never a runtime implementation or the recorder."""
    tally = os.path.join(model_root, 'tally')
    bad = []
    for path in python_files(tally, skip=COMPONENT_SKIP):
        if os.path.relpath(path, tally) == SUPERVISOR:
            continue
        for mod in imports_of(path, model_root):
            parts = mod.split('.')
            if parts[0] in ALLOWED and parts[0] != 'tally':
                continue
            if parts[0] == 'tally' and (parts[:2] != ['tally', 'rt'] or len(parts) == 2 or parts[2] == 'api'):
                continue
            bad.append((os.path.relpath(path, tally), mod))
    return bad


FORBIDDEN_TO_INSTRUMENTS = ('tally.rt.record', 'tally.rt.sim', 'tally.rt.real', 'tally.rt.drivers', 'tally.scenario')


def instrument_violations(model_root=MODEL):
    """Instruments read exported telemetry only: never the recorder, nor a runtime that holds it."""
    tally = os.path.join(model_root, 'tally')
    root = os.path.join(tally, 'instruments')
    bad = []
    if os.path.isdir(root):
        for path in python_files(root):
            for mod in imports_of(path, model_root):
                if any(mod == f or mod.startswith(f + '.') for f in FORBIDDEN_TO_INSTRUMENTS):
                    bad.append((os.path.relpath(path, tally), mod))
    return bad


def probe_tree(files):
    """A scratch model tree holding the given {relative path: source} files."""
    tmp = tempfile.TemporaryDirectory(prefix='tally-probe-')
    for rel, src in files.items():
        path = os.path.join(tmp.name, 'tally', rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(src)
    return tmp


class DisciplineTest(unittest.TestCase):
    def test_both_runtimes_offer_components_the_same_surface(self):
        # ground truth (stalls, cracks, episodes) lives on the World, never on a runtime; real mode's
        # start and stop are the harness's lifecycle, not the components'
        def public(cls):
            return {n for n in dir(cls) if not n.startswith('_') and callable(getattr(cls, n))}
        self.assertEqual(public(SimRuntime), public(RealRuntime) - {'start', 'stop'})

    def test_components_import_only_allowed_modules(self):
        self.assertEqual(component_violations(), [])

    def test_the_component_walk_reaches_every_medium(self):
        # the media are components: a skip that dropped them would leave the rule unenforced there
        media = os.path.join(TALLY, 'media')
        modules = sorted(f for f in os.listdir(media) if f.endswith('.py'))
        walked = {os.path.relpath(p, TALLY) for p in python_files(TALLY, skip=COMPONENT_SKIP)}
        self.assertGreaterEqual(len(modules), 8)
        for name in modules:
            self.assertIn(os.path.join('media', name), walked)

    def test_instruments_cannot_import_recorder(self):
        self.assertEqual(instrument_violations(), [])

    def test_component_probes_are_caught(self):
        probes = {'media/p1.py': 'import time\n',
                  'media/p2.py': 'from tally.rt import record\n',
                  'media/p3.py': 'from ..rt import sim\n',
                  'media/p4.py': 'import tally.rt.real\n',
                  'media/p5.py': 'from ..rt.sim import World\n',
                  'media/ok.py': 'import json\nfrom ..rt.api import RpcError\nfrom tally.rt import api\nfrom . import ok\n'}
        with probe_tree(probes) as root:
            caught = sorted({path for path, _ in component_violations(root)})
        self.assertEqual(caught, ['media/p1.py', 'media/p2.py', 'media/p3.py', 'media/p4.py', 'media/p5.py'])

    def test_the_v1_folders_are_guarded(self):
        probes = {'components/x.py': 'import subprocess\n', 'versions/x.py': 'from tally.rt.sim import World\n',
                  'workload.py': 'import os\n'}
        with probe_tree(probes) as root:
            caught = sorted({path for path, _ in component_violations(root)})
        self.assertEqual(caught, ['components/x.py', 'versions/x.py', 'workload.py'])

    def test_only_the_root_supervisor_is_exempt(self):
        probes = {'supervisor.py': 'from tally.rt.real import RealRuntime\n',
                  'versions/supervisor.py': 'from tally.rt.real import RealRuntime\n',
                  'versions/v9.py': 'import subprocess\n'}
        with probe_tree(probes) as root:
            caught = sorted({path for path, _ in component_violations(root)})
        self.assertEqual(caught, ['versions/supervisor.py', 'versions/v9.py'])

    def test_instrument_probes_are_caught(self):
        probes = {'instruments/p1.py': 'from tally.rt import record\n',
                  'instruments/p2.py': 'from ..rt import record\n',
                  'instruments/p3.py': 'from tally.rt.sim import World\n',
                  'instruments/p4.py': 'import tally.rt.real as r\n',
                  'instruments/p5.py': 'from ..rt.drivers import KERNEL\n',
                  'instruments/ok.py': 'import json\nimport os\nfrom ..rt.api import RpcError\n'}
        with probe_tree(probes) as root:
            caught = sorted({path for path, _ in instrument_violations(root)})
        self.assertEqual(caught, ['instruments/p1.py', 'instruments/p2.py', 'instruments/p3.py', 'instruments/p4.py',
                                  'instruments/p5.py'])

    def test_whole_run_identical_under_hash_seeds(self):
        out = []
        for hash_seed in ('0', '1'):
            env = dict(os.environ, PYTHONHASHSEED=hash_seed)
            out.append(subprocess.run([sys.executable, '-c', RUN], env=env, capture_output=True, text=True,
                                      check=True).stdout.split())
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][0]), 300)


if __name__ == '__main__':
    unittest.main()
