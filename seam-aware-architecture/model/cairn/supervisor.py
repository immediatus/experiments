"""Real mode: one OS process per node of a version's configuration, on loopback ports.

The command line is realmode/supervise.py, outside model/:

    python3 realmode/supervise.py CONFIG BASE

The supervisor reserves one loopback port per node, writes the address book to BASE/addresses.json,
starts every node as `python3 realmode/supervise.py --node NAME CONFIG BASE`, and marks BASE/_ready/ALL once
each has written BASE/_ready/NAME (its server listens and its component is built). Each node keeps its
directory and telemetry under BASE. SIGTERM stops every node (an ingester first leaves its ring) and
exits 0 if they all stopped cleanly. Real mode exists for artifacts, never for numbers: no restart
policy, no emulated network, no timings worth reading.
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time

from .rt.real import RealRuntime, Telemetry
from .versions import v1, v6

# Every version real mode deploys, each by a test (test_v1 deploys v1 whole; test_v6 deploys the part of v6 its
# REAL_ROLES name, and a v6 configuration that asks for more is refused). v2 to v4 have a start(), the building block
# v6's start reuses, but no test deploys them whole in real mode; v5's rings are gossip, which no real-mode test covers,
# and its pods are the simulation's pod model. They run in the simulation only.
VERSIONS = {1: v1, 6: v6}
USAGE = 'usage: python3 realmode/supervise.py CONFIG BASE   (each node: --node NAME CONFIG BASE)'


def real_version(cfg: dict):
    """The version module that starts the nodes of the configuration `cfg` on the real runtime; ValueError for a
    version that runs in the simulation only, or a configuration with parts that do."""
    if cfg['version'] not in VERSIONS:
        raise ValueError('version %s runs in the simulation only; real mode starts versions %s'
                         % (cfg['version'], ', '.join(map(str, sorted(VERSIONS)))))
    version = VERSIONS[cfg['version']]
    problems = version.real_problems(cfg) if hasattr(version, 'real_problems') else []
    if problems:
        raise ValueError('version %s cannot start whole in real mode: %s' % (cfg['version'], '; '.join(problems)))
    return version


def _reserve_ports(names: list[str]) -> dict[str, list]:
    """Ephemeral loopback ports, all held open until every one is chosen, so no two nodes share one."""
    socks, book = [], {}
    try:
        for name in names:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('127.0.0.1', 0))
            socks.append(s)
            book[name] = ['127.0.0.1', s.getsockname()[1]]
    finally:
        for s in socks:
            s.close()
    return book


def _write(path: str, data: str) -> None:
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(data)
    os.replace(tmp, path)


def node_command(entry: str, name: str, config_path: str, base: str) -> list[str]:
    """The command that starts node `name` of the configuration at `config_path` under `base`, through the script
    `entry` (realmode/supervise.py) on this Python."""
    return [sys.executable, entry, '--node', name, config_path, base]


def supervise(config_path: str, base: str, entry: str) -> int:
    """Run every node of the configuration at `config_path` as its own process under `base`, as the module describes,
    each started through the script `entry`. Returns 0 when stopped by a signal with every node exiting cleanly, 1
    when a node exits on its own or any exit is unclean."""
    with open(config_path, encoding='utf-8') as f:
        cfg = json.load(f)
    real_version(cfg)
    os.makedirs(os.path.join(base, '_ready'), exist_ok=True)
    os.makedirs(os.path.join(base, '_pids'), exist_ok=True)
    names = sorted(cfg['nodes'])
    _write(os.path.join(base, 'addresses.json'), json.dumps(_reserve_ports(names), sort_keys=True))
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(True))
    signal.signal(signal.SIGINT, lambda *_: stop.append(True))
    children = {name: subprocess.Popen(node_command(entry, name, config_path, base)) for name in names}
    announced = False
    while not stop:
        if not announced and all(os.path.exists(os.path.join(base, '_ready', n)) for n in names):
            _write(os.path.join(base, '_ready', 'ALL'), '')
            announced = True
        dead = [n for n, p in children.items() if p.poll() is not None]
        if dead:
            print('node %s exited with %d' % (dead[0], children[dead[0]].returncode), file=sys.stderr)
            break
        time.sleep(0.05)
    for p in children.values():
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
    codes = []
    for p in children.values():
        try:
            codes.append(p.wait(timeout=15))
        except subprocess.TimeoutExpired:
            p.kill()
            codes.append(p.wait())
    return 0 if stop and all(c == 0 for c in codes) else 1


def run_node(name: str, config_path: str, base: str) -> int:
    """The process of node `name` of the configuration at `config_path`, its files under `base`: start its runtime on
    the reserved port, build its component, mark it ready and run until SIGTERM or SIGINT; an ingester then leaves its
    ring, given 10 seconds."""
    with open(config_path, encoding='utf-8') as f:
        cfg = json.load(f)
    with open(os.path.join(base, 'addresses.json'), encoding='utf-8') as f:
        book = {k: tuple(v) for k, v in json.load(f).items()}
    node = cfg['nodes'][name]

    async def main() -> None:
        rt = RealRuntime(name, node.get('zone', 'z0'), base, cfg.get('seed', 1), book, Telemetry(base))
        await rt.start(book[name][1])
        component = real_version(cfg).start(rt, name, cfg)
        _write(os.path.join(base, '_pids', name), str(os.getpid()))
        _write(os.path.join(base, '_ready', name), '')
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, done.set)
        loop.add_signal_handler(signal.SIGINT, done.set)
        await done.wait()
        if hasattr(component, 'shutdown'):  # an ingester leaves its ring before it stops
            try:
                await asyncio.wait_for(component.shutdown(), 10.0)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001 - stopping anyway; the ring entry times out
                pass
        await rt.stop()

    asyncio.run(main())
    return 0


def main(argv: list[str], entry: str) -> int:
    """The command line `argv` of the script `entry`: `CONFIG BASE` supervises a deployment, `--node NAME CONFIG BASE`
    runs one node of it. Anything else prints the usage and returns 2, as does a version that runs in the simulation
    only."""
    if len(argv) == 4 and argv[0] == '--node':
        return run_node(argv[1], argv[2], argv[3])
    if len(argv) == 2 and not any(a.startswith('-') for a in argv):
        try:
            return supervise(argv[0], argv[1], entry)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
    print(USAGE, file=sys.stderr)
    return 2
