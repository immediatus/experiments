"""The object store: one bucket, S3 semantics as Amazon documents them, as a component over rt.

The inside of this medium is what the family's components share through it:
- **Consistency.** Reads and listings are strongly consistent; an object is visible once its write is
  acknowledged, and gone once its delete is. Every staleness the system shows is its own,
  from sync intervals, index rebuilds and cache TTLs, never from storage.
- **Conditional writes.** `if_none_match` (create only) and `if_match` (replace only the version with
  this entity tag). Of concurrent conditional writes to one key, the first to finish succeeds and the
  rest get PreconditionFailed (412). A delete that completes while a conditional write is in flight
  makes that write fail with Conflict (409); `if_match` on a missing key is NotFound (404).
- **Request limits per partitioned prefix.** A token bucket per prefix and class, 3,500 writes (PUT,
  DELETE) and 5,500 reads (GET, HEAD, LIST) per second by default, answering SlowDown (503) past it.
  AWS pages disagree on the read figure (5,500 on most, 11,000 on one); LIST is counted as a read, which
  is an assumption. A prefix is the first `prefix_depth` segments of the key. AWS publishes the rates
  but not the burst (`burst`, seconds of rate held as tokens) nor how fast a prefix scales: with
  `scaling`, a prefix throttled for `after` seconds without a quiet second has its rate multiplied by
  `factor` after `delay` seconds, as AWS describes partitions scaling under sustained load. Both are
  assumptions, so every bucket result is reported over a sweep of them (assumptions audit, E1).
- **Service time** comes from the scenario (`service_time(rng, op, size)`), with the size each
  operation transfers: the body of a PUT or a GET, nothing for the others.
- **Durability.** An object is written to a temporary file, synced, renamed into place and the
  directory synced before the write is acknowledged, so a crash leaves it whole or absent.

Entity tags are the MD5 of the contents, as S3 gives for single-part uploads. Data crosses RPC as base64
in JSON.
"""
from __future__ import annotations

import base64
import bisect
import hashlib
import struct
from typing import Any, Callable

from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable

WRITE, READ = 'write', 'read'
_CLASS = {'put': WRITE, 'delete': WRITE, 'get': READ, 'head': READ, 'list': READ}


class BucketError(Exception):
    """A documented error response of the object store."""


class NotFound(BucketError):
    pass


class PreconditionFailed(BucketError):
    pass


class Conflict(BucketError):
    pass


class SlowDown(BucketError):
    pass


class InvalidRange(BucketError):
    """416: the range's first byte is past the end of the object."""


_ERRORS = {cls.__name__: cls for cls in (NotFound, PreconditionFailed, Conflict, SlowDown, InvalidRange)}


class _TokenBucket:
    __slots__ = ('rate', 'burst', 'tokens', 'at', 'hot_since', 'last_throttle', 'scaling')

    def __init__(self, rate: float, now: float, burst: float = 1.0):
        self.rate, self.burst, self.at = float(rate), float(burst), now
        self.tokens = self.capacity()
        self.hot_since: float | None = None
        self.last_throttle = -1.0
        self.scaling = False

    def capacity(self) -> float:
        return self.rate * self.burst

    def level(self, now: float) -> float:
        return min(self.capacity(), self.tokens + (now - self.at) * self.rate)

    def take(self, now: float) -> bool:
        self.tokens = self.level(now)
        self.at = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


class BucketServer:
    """The bucket service on one node. Construct inside the node; `start(rt)` is a restart's main."""

    def __init__(self, rt: Any, *, rate_limits: tuple[float, float] = (3500, 5500), prefix_depth: int = 1,
                 service_time: Callable[[Any, str, int], float] | None = None, burst: float = 1.0,
                 scaling: dict[str, float] | None = None):
        if burst <= 0:
            raise ValueError('burst must be positive')
        if scaling is not None and (scaling['after'] < 0 or scaling['delay'] < 0 or scaling['factor'] <= 1):
            raise ValueError('scaling needs after >= 0, delay >= 0 and factor > 1')
        self.rt = rt
        self.burst, self.scaling = float(burst), scaling
        self.rate_limits = {WRITE: rate_limits[0], READ: rate_limits[1]}
        self.prefix_depth = prefix_depth
        self.service_time = service_time or (lambda rng, op, size: 0.0)
        self._index: dict[str, tuple[str, int, float]] = {}  # key -> (etag, size, last_modified)
        self._keys: list[str] = []  # sorted
        self._generation: dict[str, int] = {}  # deletes per key, for the 409 rule
        self._tails: dict[str, Any] = {}  # key -> last commit task, so commits to one key are serial
        self._limits: dict[tuple[str, str], _TokenBucket] = {}
        self._tmp = 0
        self.ready = False
        for op in _CLASS:
            rt.serve(op, getattr(self, '_' + op))
        rt.serve('get_range', self._get_range)  # a GET with a Range header: admitted and metered as a get
        self.recovered = rt.spawn(self._recover(), 'bucket-recover')

    @staticmethod
    async def start(rt: Any, **kwargs: Any) -> 'BucketServer':
        server = BucketServer(rt, **kwargs)
        await server.recovered
        return server

    # recovery and bookkeeping

    async def _recover(self) -> None:
        disk = self.rt.disk
        for name in await disk.list('tmp/'):
            await disk.delete(name)
        await disk.fsync_dir()
        for name in await disk.list('obj/'):
            stamp, data = self._unframe(await disk.read(name))
            self._install(name[4:], hashlib.md5(data).hexdigest(), len(data), stamp)
        self.ready = True
        self._gauges()

    def _install(self, key: str, etag: str, size: int, last_modified: float) -> None:
        if key not in self._index:
            bisect.insort(self._keys, key)
        self._index[key] = (etag, size, last_modified)

    # An object's file carries its Last-Modified in an 8-byte header, so the rename that commits the
    # object commits its time with it, and a restart reports the same time.
    @staticmethod
    def _frame(stamp: float, data: bytes) -> bytes:
        return struct.pack('>d', stamp) + data

    @staticmethod
    def _unframe(raw: bytes) -> tuple[float, bytes]:
        return struct.unpack('>d', raw[:8])[0], raw[8:]

    def _remove(self, key: str) -> None:
        if key in self._index:
            del self._index[key]
            del self._keys[bisect.bisect_left(self._keys, key)]

    def _gauges(self) -> None:
        self.rt.metric('bucket_objects', len(self._index))
        self.rt.metric('bucket_bytes', sum(size for _, size, _ in self._index.values()))  # integer sum

    def prefix(self, key: str) -> str:
        return '/'.join(key.split('/')[:self.prefix_depth])

    def tokens(self) -> dict[tuple[str, str], float]:
        """Remaining capacity per (prefix, class), refreshed to now: the medium's own margin."""
        now = self.rt.monotonic()
        return {k: b.level(now) for k, b in sorted(self._limits.items())}

    def rates(self) -> dict[tuple[str, str], float]:
        """The current request rate per (prefix, class), after any scaling."""
        return {k: b.rate for k, b in sorted(self._limits.items())}

    def _throttled(self, bucket: _TokenBucket) -> None:
        """Sustained throttling (no quiet second) for `after` seconds schedules a scale-up."""
        if self.scaling is None:
            return
        now = self.rt.monotonic()
        if bucket.hot_since is None or now - bucket.last_throttle > 1.0:
            bucket.hot_since = now
        bucket.last_throttle = now
        if not bucket.scaling and now - bucket.hot_since >= self.scaling['after']:
            bucket.scaling = True

            async def scale() -> None:
                await self.rt.sleep(self.scaling['delay'])
                bucket.tokens = bucket.level(self.rt.monotonic())
                bucket.at = self.rt.monotonic()
                bucket.rate *= self.scaling['factor']
                bucket.scaling, bucket.hot_since = False, None
            self.rt.spawn(scale(), 'bucket-scale')

    async def _admit(self, op: str, key: str, size: int = 0) -> None:
        if not self.ready:
            raise SlowDown('starting')
        cls = _CLASS[op]
        slot = (self.prefix(key), cls)
        if slot not in self._limits:
            self._limits[slot] = _TokenBucket(self.rate_limits[cls], self.rt.monotonic(), self.burst)
        if not self._limits[slot].take(self.rt.monotonic()):
            self._throttled(self._limits[slot])
            self.rt.metric('bucket_requests', 1, op=op, code='503')
            raise SlowDown('%s %s' % (cls, slot[0]))
        delay = float(self.service_time(self.rt.rng('service'), op, size))
        if delay > 0:
            await self.rt.sleep(delay)

    async def _serial(self, key: str, fn: Callable[[], Any]) -> Any:
        prev = self._tails.get(key)

        async def run() -> Any:
            if prev is not None:
                try:
                    await prev
                except BucketError:
                    pass
            return await fn()
        task = self.rt.spawn(run(), 'commit')
        self._tails[key] = task
        try:
            return await task
        finally:
            if self._tails.get(key) is task:
                del self._tails[key]

    # handlers

    async def _put(self, caller: str, p: dict) -> dict:
        key, data = p['key'], base64.b64decode(p['data'])
        generation = self._generation.get(key, 0)
        await self._admit('put', key, len(data))
        disk = self.rt.disk
        self._tmp += 1
        tmp = 'tmp/%d' % self._tmp
        # Last-Modified: the server's clock when it starts the write (S3 documents the initiation date
        # for multipart uploads; a single PUT is one write)
        stamp = self.rt.wall()
        await disk.write(tmp, self._frame(stamp, data))
        await disk.fsync(tmp)
        etag = hashlib.md5(data).hexdigest()

        async def commit() -> dict:
            conditional = p.get('if_none_match') or p.get('if_match') is not None
            if conditional and self._generation.get(key, 0) != generation:
                await disk.delete(tmp)
                raise Conflict('%s was deleted while this conditional write was in flight' % key)
            current = self._index.get(key)
            if p.get('if_none_match') and current is not None:
                await disk.delete(tmp)
                raise PreconditionFailed('%s exists' % key)
            if p.get('if_match') is not None:
                if current is None:
                    await disk.delete(tmp)
                    raise NotFound(key)
                if current[0] != p['if_match']:
                    await disk.delete(tmp)
                    raise PreconditionFailed('%s has etag %s' % (key, current[0]))
            await disk.rename(tmp, 'obj/' + key)
            await disk.fsync_dir()
            self._install(key, etag, len(data), stamp)
            return {'etag': etag}
        out = await self._serial(key, commit)
        self.rt.metric('bucket_requests', 1, op='put', code='200')
        self._gauges()
        return out

    async def _delete(self, caller: str, p: dict) -> dict:
        key = p['key']
        await self._admit('delete', key)

        async def commit() -> dict:
            if key in self._index:
                await self.rt.disk.delete('obj/' + key)
                await self.rt.disk.fsync_dir()
                self._remove(key)
            self._generation[key] = self._generation.get(key, 0) + 1
            return {}
        out = await self._serial(key, commit)
        self.rt.metric('bucket_requests', 1, op='delete', code='204')
        self._gauges()
        return out

    async def _get(self, caller: str, p: dict) -> dict:
        key = p['key']
        await self._admit('get', key, self._index[key][1] if key in self._index else 0)
        if key not in self._index:
            raise NotFound(key)
        try:
            _, data = self._unframe(await self.rt.disk.read('obj/' + key))
        except Exception:  # noqa: BLE001 - deleted between the lookup and the read
            raise NotFound(key) from None
        self.rt.metric('bucket_requests', 1, op='get', code='200')
        # the tag of the bytes actually read, which stays right if an overwrite landed after the lookup
        return {'data': base64.b64encode(data).decode('ascii'), 'etag': hashlib.md5(data).hexdigest()}

    async def _get_range(self, caller: str, p: dict) -> dict:
        """GetObject with `Range: bytes=offset-(offset+length-1)`: a GET that transfers the bytes in range,
        clipped at the object's end; InvalidRange (416) when the first byte is past it."""
        key, offset, length = p['key'], int(p['offset']), int(p['length'])
        if offset < 0 or length <= 0:
            raise InvalidRange('bytes=%d-%d' % (offset, offset + length - 1))
        size = self._index[key][1] if key in self._index else 0
        await self._admit('get', key, max(0, min(length, size - offset)))
        if key not in self._index:
            raise NotFound(key)
        try:
            _, data = self._unframe(await self.rt.disk.read('obj/' + key))
        except Exception:  # noqa: BLE001 - deleted between the lookup and the read
            raise NotFound(key) from None
        if offset >= len(data):
            self.rt.metric('bucket_requests', 1, op='get', code='416')
            raise InvalidRange('bytes=%d- of %d' % (offset, len(data)))
        self.rt.metric('bucket_requests', 1, op='get', code='206')
        return {'data': base64.b64encode(data[offset:offset + length]).decode('ascii'),
                'etag': hashlib.md5(data).hexdigest()}

    async def _head(self, caller: str, p: dict) -> dict:
        key = p['key']
        await self._admit('head', key)
        self.rt.metric('bucket_requests', 1, op='head', code='200')
        found = self._index.get(key)
        if p.get('attributes'):
            return {'attributes': {'etag': found[0], 'size': found[1], 'last_modified': found[2]} if found else None}
        return {'etag': found[0] if found else None}

    async def _list(self, caller: str, p: dict) -> dict:
        prefix, after, limit = p['prefix'], p.get('start_after', ''), min(int(p.get('max_keys', 1000)), 1000)
        delim = p.get('delimiter', '')
        await self._admit('list', prefix)

        def past(item: str) -> int:
            # the first key after item, and after everything a common prefix item rolls up
            if delim and item.endswith(delim):
                return bisect.bisect_left(self._keys, item[:-1] + chr(ord(delim) + 1))
            return bisect.bisect_right(self._keys, item)
        start = past(after) if after >= prefix else bisect.bisect_left(self._keys, prefix)
        keys = []
        i = start
        while i < len(self._keys) and self._keys[i].startswith(prefix) and len(keys) < limit:
            key = self._keys[i]
            cut = key.find(delim, len(prefix)) if delim else -1
            if cut >= 0:  # a common prefix: counts once toward max_keys
                keys.append(key[:cut + 1])
                i = past(key[:cut + 1])
            else:
                keys.append(key)
                i += 1
        more = i < len(self._keys) and self._keys[i].startswith(prefix)
        self.rt.metric('bucket_requests', 1, op='list', code='200')
        return {'keys': keys, 'next': keys[-1] if more and keys else None}


class BucketClient:
    """Calls one bucket server; documented error responses come back as BucketError subclasses.

    `attempts` is minio-go's retry (`retry.go`), which Mimir's S3 client runs with `MaxRetries` unset, so
    10 attempts: a SlowDown, a server error or a network error (no answer, a refused or reset connection)
    is tried again after a full-jitter wait, uniform up to min(1 s, 200 ms x 2^i). Other answers are
    final. 1, minio-go's way to disable retries, is the default here: the bare wire, which the bucket's
    own tests observe."""

    RETRY_UNIT, RETRY_CAP = 0.2, 1.0  # minio-go DefaultRetryUnit, DefaultRetryCap

    def __init__(self, rt: Any, server: str, timeout: float, attempts: int = 1):
        self.rt, self.server, self.timeout, self.attempts = rt, server, timeout, attempts
        self.rng = rt.rng('s3.retry')
        self.stats = {'attempts': 0}

    async def _call(self, op: str, payload: dict) -> dict:
        for i in range(self.attempts):
            self.stats['attempts'] += 1
            try:
                return await self._once(op, payload)
            except (SlowDown, RpcError, RpcTimeout, RpcUnavailable):
                if i == self.attempts - 1:
                    raise
            cap = min(self.RETRY_CAP, self.RETRY_UNIT * (1 << i))
            await self.rt.sleep(cap - self.rng.random() * cap)
        raise AssertionError('unreachable')

    async def _once(self, op: str, payload: dict) -> dict:
        try:
            return await self.rt.rpc(self.server, op, payload, self.timeout)
        except RpcError as e:
            name, _, msg = str(e).partition(': ')
            if name in _ERRORS:
                raise _ERRORS[name](msg) from None
            raise

    async def put(self, key: str, data: bytes, if_none_match: bool = False, if_match: str | None = None) -> str:
        payload = {'key': key, 'data': base64.b64encode(bytes(data)).decode('ascii')}
        if if_none_match:
            payload['if_none_match'] = True
        if if_match is not None:
            payload['if_match'] = if_match
        return (await self._call('put', payload))['etag']

    async def get(self, key: str) -> tuple[bytes, str]:
        out = await self._call('get', {'key': key})
        return base64.b64decode(out['data']), out['etag']

    async def get_range(self, key: str, offset: int, length: int) -> bytes:
        """objstore's GetRange: at most `length` bytes from `offset`."""
        out = await self._call('get_range', {'key': key, 'offset': offset, 'length': length})
        return base64.b64decode(out['data'])

    async def head(self, key: str) -> str | None:
        return (await self._call('head', {'key': key}))['etag']

    async def attributes(self, key: str) -> dict | None:
        """HeadObject: {'etag', 'size', 'last_modified'} (server wall seconds at commit), or None."""
        return (await self._call('head', {'key': key, 'attributes': True}))['attributes']

    async def list(self, prefix: str, start_after: str = '', max_keys: int = 1000,
                   delimiter: str = '') -> tuple[list[str], str | None]:
        """One ListObjectsV2 page: keys, and with a delimiter the common prefixes among them, in order."""
        payload = {'prefix': prefix, 'start_after': start_after, 'max_keys': max_keys}
        if delimiter:
            payload['delimiter'] = delimiter
        out = await self._call('list', payload)
        return out['keys'], out['next']

    async def iter(self, prefix: str) -> list[str]:
        """objstore's Iter: the objects and the 'directories' (common prefixes) one level below prefix."""
        keys, token = await self.list(prefix, delimiter='/')
        while token is not None:
            page, token = await self.list(prefix, start_after=token, delimiter='/')
            keys.extend(page)
        return keys

    async def list_all(self, prefix: str) -> list[str]:
        keys, token = await self.list(prefix)
        while token is not None:
            page, token = await self.list(prefix, start_after=token)
            keys.extend(page)
        return keys

    async def delete(self, key: str) -> None:
        await self._call('delete', {'key': key})
