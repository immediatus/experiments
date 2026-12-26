"""Real mode: one OS process per node of a version's configuration, on loopback ports.

    python3 -m tally.supervisor CONFIG BASE

The supervisor reserves one loopback port per node, writes the address book to BASE/addresses.json,
starts every node as `python3 -m tally.supervisor --node NAME CONFIG BASE`, and marks BASE/_ready/ALL once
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

from .rt.real import RealRuntime, _Telemetry
from .versions import v1, v2, v3, v4, v5

VERSIONS = {1: v1, 2: v2, 3: v3, 4: v4, 5: v5}


def _version(cfg: dict):
    return VERSIONS[cfg['version']]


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


def supervise(config_path: str, base: str) -> int:
    """Run every node of the configuration at `config_path` as its own process under `base`, as the module describes.
    Returns 0 when stopped by a signal with every node exiting cleanly, 1 when a node exits on its own or any exit
    is unclean."""
    with open(config_path, encoding='utf-8') as f:
        cfg = json.load(f)
    os.makedirs(os.path.join(base, '_ready'), exist_ok=True)
    os.makedirs(os.path.join(base, '_pids'), exist_ok=True)
    names = sorted(cfg['nodes'])
    _write(os.path.join(base, 'addresses.json'), json.dumps(_reserve_ports(names), sort_keys=True))
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(True))
    signal.signal(signal.SIGINT, lambda *_: stop.append(True))
    children = {name: subprocess.Popen([sys.executable, '-m', 'tally.supervisor', '--node', name, config_path, base])
                for name in names}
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
    """The process of one node: start its runtime on the reserved port, build its component, mark it ready and run
    until SIGTERM or SIGINT; an ingester then leaves its ring, given 10 seconds."""
    with open(config_path, encoding='utf-8') as f:
        cfg = json.load(f)
    with open(os.path.join(base, 'addresses.json'), encoding='utf-8') as f:
        book = {k: tuple(v) for k, v in json.load(f).items()}
    node = cfg['nodes'][name]

    async def main() -> None:
        rt = RealRuntime(name, node.get('zone', 'z0'), base, cfg.get('seed', 1), book, _Telemetry(base))
        await rt.start(book[name][1])
        component = _version(cfg).start(rt, name, cfg)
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


if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] == ['--node']:
        sys.exit(run_node(args[1], args[2], args[3]))
    sys.exit(supervise(args[0], args[1]))
