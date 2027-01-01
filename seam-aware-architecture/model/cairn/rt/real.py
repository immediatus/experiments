"""The real runtime: asyncio, TCP and files.

Real mode exists for artifacts (configuration, traces, history, process maps), never for numbers. A
RealRuntime is one node. Nodes call each other over TCP, one connection per call, each message a JSON
document behind a four-byte length, and send datagrams over UDP, one JSON document each. They find each
other through address books (one per transport): in a deployment each process gets the book from its configuration, and in
tests a RealCluster runs several nodes on one event loop over loopback TCP, through the same code path.

Spans and metrics go to JSON-lines files under <base>/_telemetry/, which instruments may read. Every
call is also written to <base>/_truth/calls.jsonl, the ground truth that instruments may never read.

Spans, metrics and the call log carry wall-clock seconds, so records from different processes share
one axis; durations use the monotonic clock. Span and trace ids carry
a per-process salt, so they stay unique across processes and restarts.

Divergences from simulation, kept deliberately small:
- a crash in a RealCluster is emulated inside one process: the node's tasks are cancelled (so their
  finally blocks do run, unlike a killed process, though they can start nothing new) and its directory
  is rolled back by the disk ledger, with the same seeded rules as the simulated disk. Deployments kill
  real processes instead;
- a node that is down keeps its addresses, so a call to it is refused (RpcUnavailable) as in
  simulation, and a datagram to it vanishes. A crashed node's handlers are cancelled, which closes
  their connections, so its callers are reset, as in simulation;
- loss, latency, bandwidth and partitions are not emulated: real mode produces no timings.
"""
from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import os
import random
import struct
import time
from typing import Any, Callable, Coroutine
from urllib.parse import quote, unquote

from .api import Cancelled, CloseConnection, DiskError, RpcError, RpcTimeout, RpcUnavailable
from .sim import Network, SimDisk

_MAX_FRAME = 64 * 1024 * 1024
_CONTEXT: contextvars.ContextVar[tuple[tuple[str, str], ...]] = contextvars.ContextVar('cairn_span_context', default=())
_CALLER_GONE: contextvars.ContextVar[asyncio.Event | None] = contextvars.ContextVar('cairn_caller_gone', default=None)


class Telemetry:
    """Shared sinks of one base directory: span and metric exports and the ground-truth call log."""

    def __init__(self, base: str):
        self.base = base
        os.makedirs(os.path.join(base, '_telemetry'), exist_ok=True)
        os.makedirs(os.path.join(base, '_truth'), exist_ok=True)

    def _append(self, rel: str, row: Any) -> None:
        with open(os.path.join(self.base, rel), 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, sort_keys=True) + '\n')

    def span(self, span: dict) -> None:
        self._append(os.path.join('_telemetry', 'spans.jsonl'), span)

    def metric(self, row: list) -> None:
        self._append(os.path.join('_telemetry', 'metrics.jsonl'), row)

    def call(self, row: list) -> None:
        self._append(os.path.join('_truth', 'calls.jsonl'), row)

    def touch(self, row: list) -> None:
        self._append(os.path.join('_truth', 'touches.jsonl'), row)

    def read(self, rel: str) -> list:
        path = os.path.join(self.base, rel)
        if not os.path.exists(path):
            return []
        with open(path, encoding='utf-8') as f:
            return [json.loads(line) for line in f if line.strip()]


def _frame(obj: Any) -> bytes:
    body = json.dumps(obj).encode('utf-8')
    return struct.pack('>I', len(body)) + body


async def _read_frame(reader: asyncio.StreamReader) -> Any:
    """One message, or EOFError/ValueError for a peer that closed early or sent garbage."""
    (size,) = struct.unpack('>I', await reader.readexactly(4))
    if size > _MAX_FRAME:
        raise ValueError('frame of %d bytes exceeds the limit' % size)
    return json.loads(await reader.readexactly(size))


class _RealDisk:
    """Files in the node's own directory, one flat namespace (a '/' in a name is escaped), with a ledger
    that follows the simulated disk's rules so a crash can be emulated in tests."""

    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)
        self.ledger = SimDisk()
        for name in sorted(os.listdir(root)):
            with open(os.path.join(root, name), 'rb') as f:
                data = f.read()
            path = unquote(name)
            self.ledger.write(path, data)
            self.ledger.fsync(path)
        self.ledger.fsync_dir()

    def _file(self, path: str) -> str:
        return os.path.join(self.root, quote(path, safe=''))

    async def write(self, path: str, data: bytes) -> None:
        data = bytes(data)
        with open(self._file(path), 'wb') as f:
            f.write(data)
        self.ledger.write(path, data)

    async def append(self, path: str, data: bytes) -> None:
        data = bytes(data)
        with open(self._file(path), 'ab') as f:
            f.write(data)
        self.ledger.append(path, data)

    async def read(self, path: str, offset: int = 0, length: int | None = None) -> bytes:
        try:
            with open(self._file(path), 'rb') as f:
                f.seek(offset)
                return f.read() if length is None else f.read(length)
        except FileNotFoundError:
            raise DiskError('no such file: %s' % path) from None

    async def fsync(self, path: str) -> None:
        """fsync the file at `path` through the operating system and record the sync in the ledger the crash emulation
        reads."""
        try:
            fd = os.open(self._file(path), os.O_RDONLY)
        except FileNotFoundError:
            raise DiskError('no such file: %s' % path) from None
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        self.ledger.fsync(path)

    async def fsync_dir(self) -> None:
        fd = os.open(self.root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        self.ledger.fsync_dir()

    async def rename(self, src: str, dst: str) -> None:
        try:
            os.replace(self._file(src), self._file(dst))
        except FileNotFoundError:
            raise DiskError('no such file: %s' % src) from None
        self.ledger.rename(src, dst)

    async def delete(self, path: str) -> None:
        try:
            os.remove(self._file(path))
        except FileNotFoundError:
            raise DiskError('no such file: %s' % path) from None
        self.ledger.delete(path)

    async def exists(self, path: str) -> bool:
        return os.path.exists(self._file(path))

    async def list(self, prefix: str) -> list[str]:
        return sorted(p for p in (unquote(n) for n in os.listdir(self.root)) if p.startswith(prefix))

    def emulate_crash(self, rng: random.Random) -> None:
        """Roll the directory back to what a real crash would leave, by the ledger's seeded rules."""
        self.ledger.crash(rng)
        keep = {quote(p, safe=''): p for p in self.ledger.list('')}
        for name in os.listdir(self.root):
            if name not in keep:
                os.remove(os.path.join(self.root, name))
        for name, path in sorted(keep.items()):
            with open(os.path.join(self.root, name), 'wb') as f:
                f.write(self.ledger.read(path))


class _SpanScope:
    def __init__(self, rt: 'RealRuntime', name: str, attrs: dict):
        self._rt, self._name, self._attrs = rt, name, attrs

    def __enter__(self) -> dict:
        stack = _CONTEXT.get()
        self._span = self._rt._open_span(self._name, 'internal', stack[-1] if stack else None, self._attrs)
        self._token = _CONTEXT.set(stack + ((self._span['trace'], self._span['span']),))
        return self._span

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None and not issubclass(exc_type, Cancelled):
            self._span['attrs']['error'] = exc_type.__name__
        _CONTEXT.reset(self._token)
        self._rt._close_span(self._span)
        return False


class _HttpPool:
    """The sim's HTTP/1.1 pool, in real mode: each call dials `pick()` inside its own deadline."""

    def __init__(self, rt: 'RealRuntime', idle_timeout: float):
        self.rt, self.idle_timeout = rt, idle_timeout
        self.stats = {'dials': 0, 'reuses': 0}

    async def rpc(self, pick: Callable[[], str], method: str, payload: Any, timeout: float) -> Any:
        self.stats['dials'] += 1
        return await self.rt.rpc(pick(), method, payload, timeout, connect_timeout=timeout)


class RealRuntime:
    """One node in real mode. Same methods as SimRuntime."""

    def __init__(self, name: str, zone: str, base: str, seed: int, addresses: dict[str, tuple[str, int]],
                 telemetry: Telemetry, incarnation: int = 0, failed: list[asyncio.Task] | None = None,
                 datagram_addresses: dict[str, tuple[str, int]] | None = None):
        self.name, self.zone, self.seed, self.incarnation = name, zone, seed, incarnation
        self.alive = True
        self._addresses, self._tel = addresses, telemetry
        self._dgram_addresses = datagram_addresses if datagram_addresses is not None else {}
        self._handlers: dict[str, Callable[[str, Any], Coroutine]] = {}
        self._dgram_handlers: dict[str, Callable[[str, Any], Coroutine]] = {}
        self._udp: asyncio.DatagramTransport | None = None
        self._rngs: dict[str, random.Random] = {}
        self._tasks: dict[int, asyncio.Task] = {}
        self._task_ids = 0
        self.failed = failed if failed is not None else []  # tasks that raised; reported if never retrieved
        salt = '%s/%d/%d/%d' % (name, incarnation, os.getpid(), time.time_ns())
        self._salt = hashlib.sha256(salt.encode('utf-8')).hexdigest()[:6]
        self._ids = 0
        self._server: asyncio.base_events.Server | None = None
        self.disk = _RealDisk(os.path.join(base, name))

    # time, tasks, randomness

    def monotonic(self) -> float:
        return time.monotonic()

    def wall(self) -> float:
        return time.time()

    async def sleep(self, delay: float) -> None:
        if delay < 0:
            raise ValueError('negative sleep %r' % delay)
        await asyncio.sleep(delay)

    def event(self) -> asyncio.Event:
        """A flag this process's tasks can wait on."""
        return asyncio.Event()

    def spawn(self, coro: Coroutine, name: str) -> asyncio.Future:
        """Run `coro` as a task of this node, recording it if it fails with an exception so that no failure goes
        unseen. On a stopped node the coroutine is closed and a cancelled future is returned."""
        loop = asyncio.get_running_loop()
        if not self.alive:
            coro.close()
            dead = loop.create_future()
            dead.cancel()
            return dead
        failed = self.failed

        async def guarded() -> Any:
            try:
                return await coro
            except Exception:
                failed.append(asyncio.current_task())
                raise
        return self._track(loop.create_task(guarded(), name='%s/%s' % (self.name, name)))

    def _track(self, task: asyncio.Task) -> asyncio.Task:
        self._task_ids += 1
        key = self._task_ids
        self._tasks[key] = task
        task.add_done_callback(lambda t: self._tasks.pop(key, None))
        return task

    async def compute(self, cpu_seconds: float, alloc: float = 0.0) -> None:
        """Real mode measures nothing, so work only yields to other tasks; its cost is simulation's."""
        if cpu_seconds < 0 or alloc < 0:
            raise ValueError('negative work %r or allocation %r' % (cpu_seconds, alloc))
        await asyncio.sleep(0)

    def retain(self, n: float) -> None:
        """Memory is simulation's to account; real mode only checks the call."""
        if n < 0:
            raise ValueError('negative size %r' % n)

    def release(self, n: float) -> None:
        if n < 0:
            raise ValueError('negative size %r' % n)

    def rng(self, name: str) -> random.Random:
        if name not in self._rngs:
            who = self.name if self.incarnation == 0 else '%s#%d' % (self.name, self.incarnation)
            digest = hashlib.sha256(('%d/%s/%s' % (self.seed, who, name)).encode('utf-8')).digest()
            self._rngs[name] = random.Random(int.from_bytes(digest[:8], 'big'))
        return self._rngs[name]

    # spans and metrics

    def _new_id(self) -> str:
        self._ids += 1
        return '%s%010x' % (self._salt, self._ids)

    def _open_span(self, name: str, kind: str, parent: tuple[str, str] | None, attrs: dict) -> dict:
        return {'trace': parent[0] if parent else self._new_id(), 'span': self._new_id(),
                'parent': parent[1] if parent else None, 'node': self.name, 'name': name, 'kind': kind,
                'start': self.wall(), 'end': None, 'attrs': dict(attrs)}

    def _close_span(self, span: dict) -> None:
        if span['end'] is None:
            span['end'] = self.wall()
            self._tel.span(span)

    def span(self, name: str, **attrs: Any) -> _SpanScope:
        return _SpanScope(self, name, attrs)

    def touch(self, medium: str, role: str) -> None:
        """The ground-truth tap: one row per touch, in _truth/touches.jsonl beside the calls."""
        self._tel.touch([self.name, medium, role])

    def metric(self, name: str, value: float, **labels: Any) -> None:
        self._tel.metric([self.wall(), self.name, name, dict(sorted(labels.items())), value])

    # RPC

    def serve(self, method: str, handler: Callable[[str, Any], Coroutine]) -> None:
        self._handlers[method] = handler

    def handler(self, method: str) -> Callable[[str, Any], Coroutine]:
        """The handler served for `method`, so that a scenario can wrap it with `serve` to observe the calls."""
        return self._handlers[method]

    def rpc(self, target: str, method: str, payload: Any, timeout: float,
            connect_timeout: float | None = None) -> Coroutine:
        body = json.loads(json.dumps(payload))  # TypeError here, in the caller, for a non-JSON payload
        return self._rpc(target, method, body, timeout, connect_timeout)

    async def _rpc(self, target: str, method: str, body: Any, timeout: float,
                   connect_timeout: float | None = None) -> Any:
        if not self.alive:
            raise RpcTimeout('%s is down' % self.name)
        self._tel.call([self.wall(), self.name, target, method])
        stack = _CONTEXT.get()
        span = self._open_span(method, 'client', stack[-1] if stack else None, {'peer': target, 'method': method})
        try:
            result = await asyncio.wait_for(self._exchange(target, method, body, span, connect_timeout), timeout)
        except asyncio.TimeoutError:
            span['attrs']['error'] = 'RpcTimeout'
            self._close_span(span)
            raise RpcTimeout('%s %s.%s after %ss' % (self.name, target, method, timeout)) from None
        except RpcTimeout:  # no such node: nothing answers
            span['attrs']['error'] = 'RpcTimeout'
            self._close_span(span)
            raise
        except (OSError, EOFError, ValueError) as e:  # refused, reset, truncated or garbled
            span['attrs']['error'] = 'RpcUnavailable'
            self._close_span(span)
            raise RpcUnavailable('%s %s.%s: %s' % (self.name, target, method, e)) from None
        except RpcError:
            span['attrs']['error'] = 'RpcError'
            self._close_span(span)
            raise
        self._close_span(span)
        return result

    async def _exchange(self, target: str, method: str, body: Any, span: dict,
                        connect_timeout: float | None = None) -> Any:
        if target not in self._addresses:
            raise RpcTimeout('unknown node %s' % target)
        host, port = self._addresses[target]
        try:  # every real call opens its own connection; connect_timeout bounds the dial
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), connect_timeout)
        except asyncio.TimeoutError:
            raise RpcTimeout('dial %s timed out after %ss' % (target, connect_timeout)) from None
        try:
            msg = {'caller': self.name, 'method': method, 'payload': body, 'trace': [span['trace'], span['span']]}
            writer.write(_frame(msg))
            await writer.drain()
            reply = await _read_frame(reader)
        finally:
            writer.close()
        if not reply['ok']:
            raise RpcError(reply['value'])
        return reply['value']

    def http_pool(self, idle_timeout: float) -> '_HttpPool':
        """HTTP/1.1 connections behind one name. Real mode dials per call: every real call opens its own
        connection, and a kept connection only saves a handshake."""
        return _HttpPool(self, idle_timeout)

    def push(self, target: str, method: str, payload: Any, connect_timeout: float) -> Coroutine:
        """Send `method` to `target` one way on a new connection; return once it is written."""
        body = json.loads(json.dumps(payload))
        return self._push(target, method, body, connect_timeout)

    async def _push(self, target: str, method: str, body: Any, connect_timeout: float) -> None:
        if not self.alive or target not in self._addresses:
            raise RpcTimeout('%s cannot reach %s' % (self.name, target))
        self._tel.call([self.wall(), self.name, target, method])
        stack = _CONTEXT.get()
        span = self._open_span(method, 'client', stack[-1] if stack else None,
                               {'peer': target, 'method': method, 'oneway': True})
        host, port = self._addresses[target]
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), connect_timeout)
        except asyncio.TimeoutError:
            span['attrs']['error'] = 'RpcTimeout'
            self._close_span(span)
            raise RpcTimeout('%s dial %s timed out after %ss' % (self.name, target, connect_timeout)) from None
        except OSError as e:
            span['attrs']['error'] = 'RpcUnavailable'
            self._close_span(span)
            raise RpcUnavailable('%s %s.%s: %s' % (self.name, target, method, e)) from None
        try:
            msg = {'caller': self.name, 'method': method, 'payload': body, 'oneway': True,
                   'trace': [span['trace'], span['span']]}
            writer.write(_frame(msg))
            await writer.drain()
        except OSError as e:
            span['attrs']['error'] = 'RpcUnavailable'
            raise RpcUnavailable('%s %s.%s: %s' % (self.name, target, method, e)) from None
        finally:
            writer.close()
            self._close_span(span)

    async def _on_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._track(asyncio.current_task())
        watcher = None
        try:
            msg = await _read_frame(reader)
            if msg.get('oneway'):
                await self._dispatch(msg)  # no reply: the sender has already closed its side
                return
            gone = asyncio.Event()

            async def watch() -> None:  # the caller sends nothing more: end of stream means its side closed
                try:
                    await reader.read(1)
                except OSError:
                    pass
                gone.set()
            watcher = asyncio.ensure_future(watch())
            token = _CALLER_GONE.set(gone)
            try:
                reply = await self._dispatch(msg)
            finally:
                _CALLER_GONE.reset(token)
            if reply is None:
                return  # CloseConnection: the socket closes with no frame, and the caller reads EOF
            writer.write(_frame(reply))
            await writer.drain()
        except (OSError, EOFError, ValueError):
            return  # the caller sees a reset or truncated connection
        finally:
            if watcher is not None:
                watcher.cancel()
            writer.close()

    def caller_gone(self) -> asyncio.Event:
        """Inside an RPC handler: an event set when the caller's side of the connection closes before the
        reply is sent (its process died, or it gave up)."""
        gone = _CALLER_GONE.get()
        if gone is None:
            raise RuntimeError('caller_gone is only available inside an RPC handler')
        return gone

    async def _dispatch(self, msg: dict) -> dict | None:
        handler = self._handlers.get(msg['method'])
        if handler is None:
            return {'ok': False, 'value': 'unknown method %s on %s' % (msg['method'], self.name)}
        parent = tuple(msg['trace'])
        span = self._open_span(msg['method'], 'server', parent, {'peer': msg['caller'], 'method': msg['method']})
        token = _CONTEXT.set(((span['trace'], span['span']),))
        try:
            result = await handler(msg['caller'], msg['payload'])
            out = json.loads(json.dumps(result))
        except CloseConnection:
            span['attrs']['error'] = 'CloseConnection'
            return None
        except Exception as e:  # noqa: BLE001 - becomes the caller's RpcError, as on a wire
            span['attrs']['error'] = type(e).__name__
            return {'ok': False, 'value': '%s: %s' % (type(e).__name__, e)}
        finally:
            _CONTEXT.reset(token)
            self._close_span(span)
        return {'ok': True, 'value': out}

    # datagrams

    def on(self, method: str, handler: Callable[[str, Any], Coroutine]) -> None:
        self._dgram_handlers[method] = handler

    def send(self, target: str, method: str, payload: Any) -> None:
        body = json.loads(json.dumps(payload))
        size = Network.wire_size(body)
        if size > Network.DATAGRAM_MAX:
            raise ValueError('datagram of %d bytes exceeds %d' % (size, Network.DATAGRAM_MAX))
        address = self._dgram_addresses.get(target)
        if not self.alive or self._udp is None or address is None:
            return
        self._udp.sendto(json.dumps({'caller': self.name, 'method': method, 'payload': body}).encode('utf-8'), address)

    def _on_datagram(self, data: bytes) -> None:
        if not self.alive:
            return
        try:
            msg = json.loads(data)
        except ValueError:
            return  # garbled: dropped, as a checksum failure would drop it
        handler = self._dgram_handlers.get(msg.get('method'))
        if handler is not None:
            self.spawn(handler(msg['caller'], msg['payload']), 'dgram:' + msg['method'])

    async def start(self, port: int = 0) -> None:
        """Listen on loopback, on `port` (a deployment's address book fixes it) or an ephemeral one, and
        publish the addresses in the address books."""
        self._server = await asyncio.start_server(self._on_connection, '127.0.0.1', port)
        self._addresses[self.name] = self._server.sockets[0].getsockname()[:2]
        rt = self

        class _Udp(asyncio.DatagramProtocol):
            def datagram_received(self, data: bytes, addr: Any) -> None:
                rt._on_datagram(data)
        self._udp, _ = await asyncio.get_running_loop().create_datagram_endpoint(_Udp, local_addr=('127.0.0.1', 0))
        self._dgram_addresses[self.name] = self._udp.get_extra_info('sockname')[:2]

    async def stop(self, emulate_crash: bool = False) -> None:
        """Stop the node: refuse new connections and datagrams, cancel every task but the caller's and wait for each to
        end. With `emulate_crash`, the disk then loses what a crash would lose."""
        self.alive = False
        if self._server is not None:
            self._server.close()  # the address stays in the book: callers are refused, as by a live host
        if self._udp is not None:
            self._udp.close()
        me = asyncio.current_task()
        while True:
            pending = [(k, t) for k, t in self._tasks.items() if t is not me]
            if not pending:
                break
            for _, task in pending:
                task.cancel()
            for key, task in pending:
                # cancelled until it ends: before Python 3.12, asyncio.wait_for drops a cancel that arrives as its call
                # completes, and a task that outlives one cancel must not keep a stopped node running
                while not task.done():
                    await asyncio.wait({task}, timeout=0.05)
                    task.cancel()
                if not task.cancelled():
                    task.exception()  # retrieved: the node is going away, so its tasks' outcomes no longer matter
                self._tasks.pop(key, None)
        if self._server is not None:
            await self._server.wait_closed()
        if emulate_crash:
            self.disk.emulate_crash(self.rng('_crash'))


class RealCluster:
    """Several real nodes on one event loop over loopback TCP: the test harness for real mode."""

    def __init__(self, base: str, seed: int):
        self.base, self.seed = base, seed
        self.loop = asyncio.new_event_loop()
        self.loop.set_exception_handler(self._on_loop_error)
        self.addresses: dict[str, tuple[str, int]] = {}
        self.datagram_addresses: dict[str, tuple[str, int]] = {}
        self._tel = Telemetry(base)
        self.nodes: dict[str, RealRuntime] = {}
        self.errors: list[tuple[str, BaseException]] = []
        self._failed: list[asyncio.Task] = []

    def _on_loop_error(self, loop, context) -> None:
        self.errors.append(('loop', context.get('exception') or RuntimeError(context.get('message'))))

    def node(self, name: str, zone: str = 'z0') -> RealRuntime:
        if name in self.nodes:
            raise ValueError('node %s exists' % name)
        rt = RealRuntime(name, zone, self.base, self.seed, self.addresses, self._tel, failed=self._failed,
                         datagram_addresses=self.datagram_addresses)
        self.loop.run_until_complete(rt.start())
        self.nodes[name] = rt
        return rt

    def spawn(self, rt: RealRuntime, coro: Coroutine, name: str) -> None:
        async def start() -> None:
            rt.spawn(coro, name)
        self.loop.run_until_complete(start())

    def run(self, seconds: float, until: Callable[[], Any] | None = None) -> bool:
        """Run the nodes for `seconds` of wall time, or until `until()` holds, checked every 10 ms. Returns whether it
        held; without a condition, False after the full `seconds`."""
        async def wait() -> bool:
            end = self.loop.time() + seconds
            while until is None or not until():
                left = end - self.loop.time()
                if left <= 0:
                    return False
                await asyncio.sleep(left if until is None else min(0.01, left))
            return True
        return self.loop.run_until_complete(wait())

    def end(self) -> None:
        """Every failure no task has retrieved becomes an error. asyncio marks a task's exception as
        retrieved when something awaits it or calls result() or exception(); that flag is read here."""
        for task in self._failed:
            if getattr(task, '_log_traceback', False):
                self.errors.append((task.get_name(), task.exception()))
        self._failed.clear()

    def crash(self, name: str, host: bool = False) -> None:
        """Kill a node's process. As in simulation, the host's page cache survives a process crash; with
        host=True the disk is rolled back to what a power loss leaves. Only the disk side of a host crash
        can be emulated here: the loopback address still refuses callers instead of going silent."""
        self.loop.run_until_complete(self.nodes[name].stop(emulate_crash=host))

    def restart(self, name: str, main: Callable[[RealRuntime], Coroutine]) -> RealRuntime:
        """Start a new incarnation of the stopped node `name` on its surviving directory, register its addresses and
        run `main(rt)` in it."""
        old = self.nodes[name]
        if old.alive:
            raise ValueError('node %s is running; crash it first' % name)
        rt = RealRuntime(name, old.zone, self.base, self.seed, self.addresses, self._tel,
                         incarnation=old.incarnation + 1, failed=self._failed,
                         datagram_addresses=self.datagram_addresses)
        self.loop.run_until_complete(rt.start())
        self.nodes[name] = rt
        self.spawn(rt, main(rt), 'main')
        return rt

    def spans(self) -> list[dict]:
        return self._tel.read(os.path.join('_telemetry', 'spans.jsonl'))

    def calls(self) -> list[list]:
        return self._tel.read(os.path.join('_truth', 'calls.jsonl'))

    def close(self) -> None:
        for rt in self.nodes.values():
            if rt.alive:
                self.loop.run_until_complete(rt.stop())
        self.end()
        self.loop.close()
