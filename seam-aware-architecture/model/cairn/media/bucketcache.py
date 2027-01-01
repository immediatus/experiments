"""The caching bucket: Mimir 3.2.7's `pkg/storage/tsdb/bucketcache`, an object-store client that looks
operations up in memcached first.

What it shares through the caches is the subject of v4: the keys carry no component, so every
component that builds its caching bucket with the same ID (the querier and the store-gateway both use
the empty ID) reads and writes the same entries. Mechanisms, from `caching_bucket.go`:

- **Keys** are `[bucketID:]op:name[:extra]`; a name longer than 43 characters is replaced by the
  base64url of its BLAKE2b-256 (`maybeHashName`).
- **Iter** is cached for its TTL less the time the listing took. It is never invalidated.
- **Exists** stores the bucket's answer for the exists or doesn't-exist TTL, less the time the request
  took.
- **Get** looks up the content and the exists key together, and a cached "does not exist" wins. On a
  miss it stores the existence, then the content if it is within the config's maximum size, for the
  content TTL less the time since the read began.
- **Attributes** are stored for their whole TTL.
- **The lock.** Exists, Get and Attributes store only after a successful memcached `add` of a lock key
  that lives 15 s. A write through the caching bucket sets the locks, writes, and then deletes the
  entries but leaves the locks. So for 15 s after a write, and after any store, nothing is stored
  for that object.
- **GetRange** reads the object's attributes through the attributes config, then the 16,000-byte
  subranges covering the range. Missing subranges are merged when adjacent, then across ever wider
  gaps until at most `max_sub_requests` remain, and are fetched in parallel and stored without a lock.
- **Errors.** A cache error is a miss, a failed lock is "do not store", and a failed invalidation is
  logged (counted) while the write's result stands. Invalidation retries three times with dskit's
  backoff from 10 to 200 ms.
- A write that does not go through a caching bucket, such as the compactor's, invalidates nothing.

The Iter codec is JSON without Snappy (Mimir compresses it), so a cached listing is larger here.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from typing import Any, Callable

from cairn.media.bucket import NotFound
from cairn.media.cache import CacheError
from cairn.media.kv import Backoff

LOCK_TTL = 15.0              # invalidationLockTTL
_HASH_ABOVE = 43             # base64.RawURLEncoding.EncodedLen(blake2b.Size256)
REQUESTS = 'thanos_store_bucket_cache_operation_requests_total'
HITS = 'thanos_store_bucket_cache_operation_hits_total'


def cache_key(op: str, bucket_id: str, name: str, *extra: str) -> str:
    """The cache key of operation `op` on object `name` of the bucket `bucket_id`, with `extra` parts (a lock, a
    subrange, the recursive flag of a listing); a long name is hashed."""
    if len(name) > _HASH_ABOVE:
        digest = hashlib.blake2b(name.encode(), digest_size=32).digest()
        name = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
    return ':'.join(([bucket_id] if bucket_id else []) + [op, name] + list(extra))


class _Op:
    __slots__ = ('name', 'cache', 'match', 'args')

    def __init__(self, name: str, cache: Any, match: Callable[[str], bool], **args: Any):
        self.name, self.cache, self.match, self.args = name, cache, match, args

    def __getattr__(self, item: str) -> Any:
        try:
            return self.args[item]
        except KeyError:
            raise AttributeError(item) from None


class CachingBucketConfig:
    """`caching_bucket_config.go`. Configs are tried in the order they were added; Mimir's are disjoint,
    so its map order never matters."""

    def __init__(self) -> None:
        self.ops: dict[str, list[_Op]] = {k: [] for k in ('get', 'exists', 'iter', 'attributes', 'get_range')}

    def cache_get(self, name: str, cache: Any, match: Callable[[str], bool], max_size: int, content_ttl: float,
                  exists_ttl: float, doesnt_exist_ttl: float) -> None:
        self.ops['get'].append(_Op(name, cache, match, max_size=max_size, content_ttl=content_ttl,
                                   exists_ttl=exists_ttl, doesnt_exist_ttl=doesnt_exist_ttl))

    def cache_exists(self, name: str, cache: Any, match: Callable[[str], bool], exists_ttl: float,
                     doesnt_exist_ttl: float) -> None:
        self.ops['exists'].append(_Op(name, cache, match, exists_ttl=exists_ttl, doesnt_exist_ttl=doesnt_exist_ttl))

    def cache_iter(self, name: str, cache: Any, match: Callable[[str], bool], ttl: float) -> None:
        self.ops['iter'].append(_Op(name, cache, match, ttl=ttl))

    def cache_attributes(self, name: str, cache: Any, match: Callable[[str], bool], ttl: float) -> None:
        self.ops['attributes'].append(_Op(name, cache, match, ttl=ttl))

    def cache_get_range(self, name: str, cache: Any, match: Callable[[str], bool], subrange_size: int,
                        attributes_cache: Any, attributes_ttl: float, subrange_ttl: float,
                        max_sub_requests: int) -> None:
        attrs = _Op(name, attributes_cache, lambda _: True, ttl=attributes_ttl)
        self.ops['get_range'].append(_Op(name, cache, match, subrange_size=subrange_size, subrange_ttl=subrange_ttl,
                                         max_sub_requests=max_sub_requests, attributes=attrs))

    def find(self, op: str, name: str) -> _Op | None:
        for cfg in self.ops[op]:
            if cfg.match(name):
                return cfg
        return None


class CachingBucket:
    """A `BucketClient` whose reads go through the configured caches."""

    def __init__(self, rt: Any, bucket: Any, bucket_id: str, config: CachingBucketConfig):
        self.rt, self.bucket, self.bucket_id, self.cfg = rt, bucket, bucket_id, config
        self.rng = rt.rng('bucketcache.invalidation')
        self.stats = {'invalidation_failures': 0}

    def _key(self, op: str, name: str, *extra: str) -> str:
        return cache_key(op, self.bucket_id, name, *extra)

    def _count(self, op: str, cfg: _Op, hits: float = 0.0) -> None:
        self.rt.metric(REQUESTS, 1, operation=op, config=cfg.name)
        if hits:
            self.rt.metric(HITS, hits, operation=op, config=cfg.name)

    @staticmethod
    async def _lock(cache: Any, key: str) -> bool:
        try:
            return await cache.add(key, b'', LOCK_TTL)
        except CacheError:
            return False

    async def _store_exists(self, cfg: _Op, name: str, exists: bool, started: float) -> None:
        ttl = (cfg.exists_ttl if exists else cfg.doesnt_exist_ttl) - (self.rt.monotonic() - started)
        if ttl > 0 and await self._lock(cfg.cache, self._key('exists', name, 'lock')):
            cfg.cache.set_async(self._key('exists', name), b'true' if exists else b'false', ttl)

    # --- reads --------------------------------------------------------------------------------------

    async def get(self, name: str) -> tuple[bytes, str]:
        """Read object `name` through the cache configured for it. A cached 'does not exist' raises NotFound and cached
        content is returned without touching the bucket. On a miss the object is read from the bucket, its existence
        cached when the configuration asks for it, and content up to the size limit stored under a lock for what
        remains of its TTL."""
        cfg = self.cfg.find('get', name)
        if cfg is None:
            return await self.bucket.get(name)
        content, exists = self._key('content', name), self._key('exists', name)
        hits = await cfg.cache.get_multi([content, exists])
        if hits.get(exists) == b'false':
            self._count('get', cfg, 1)
            raise NotFound(name)
        if content in hits:
            self._count('get', cfg, 1)
            return hits[content], hashlib.md5(hits[content]).hexdigest()
        self._count('get', cfg)
        started = self.rt.monotonic()
        try:
            data, etag = await self.bucket.get(name)
        except NotFound:
            if cfg.exists_ttl or cfg.doesnt_exist_ttl:
                await self._store_exists(cfg, name, False, started)
            raise
        if cfg.exists_ttl or cfg.doesnt_exist_ttl:
            await self._store_exists(cfg, name, True, started)
        if len(data) <= cfg.max_size:
            ttl = cfg.content_ttl - (self.rt.monotonic() - started)
            if ttl > 0 and await self._lock(cfg.cache, self._key('content', name, 'lock')):
                cfg.cache.set_async(content, data, ttl)
        return data, etag

    async def exists(self, name: str) -> bool:
        """Whether object `name` exists, from the cached answer when there is one, otherwise from the bucket, with the
        answer then cached."""
        cfg = self.cfg.find('exists', name)
        if cfg is None:
            return await self.bucket.head(name) is not None
        key = self._key('exists', name)
        hit = (await cfg.cache.get_multi([key])).get(key)
        if hit in (b'true', b'false'):
            self._count('exists', cfg, 1)
            return hit == b'true'
        self._count('exists', cfg)
        started = self.rt.monotonic()
        found = await self.bucket.head(name) is not None
        await self._store_exists(cfg, name, found, started)
        return found

    async def head(self, name: str) -> str | None:
        return await self.bucket.head(name)

    async def attributes(self, name: str) -> dict | None:
        cfg = self.cfg.find('attributes', name)
        if cfg is None:
            return await self.bucket.attributes(name)
        return await self._attributes(name, cfg, 'attributes', cfg)

    async def _attributes(self, name: str, cfg: _Op, op: str, counted: _Op) -> dict | None:
        key = self._key('attrs', name)
        hit = (await cfg.cache.get_multi([key])).get(key)
        if hit is not None:
            try:
                attrs = json.loads(hit)
            except ValueError:
                attrs = None
            if attrs is not None:
                self._count(op, counted, 1)
                return attrs
        self._count(op, counted)
        attrs = await self.bucket.attributes(name)
        if attrs is not None and await self._lock(cfg.cache, self._key('attrs', name, 'lock')):
            cfg.cache.set_async(key, json.dumps(attrs, sort_keys=True).encode(), cfg.ttl)
        return attrs

    async def iter(self, prefix: str, lookup: bool = True) -> list[str]:
        return await self._iter(prefix, False, lookup)

    async def list_all(self, prefix: str, lookup: bool = True) -> list[str]:
        return await self._iter(prefix, True, lookup)

    async def _iter(self, prefix: str, recursive: bool, lookup: bool = True) -> list[str]:
        """Iter. With `lookup` off (WithCacheLookupEnabled false) the cache is not read, and the listing
        is stored all the same."""
        call = self.bucket.list_all if recursive else self.bucket.iter
        cfg = self.cfg.find('iter', prefix)
        if cfg is None:
            return await call(prefix)
        key = self._key('iter', prefix, *(['recursive'] if recursive else []))
        hit = (await cfg.cache.get_multi([key])).get(key) if lookup else None
        if hit is not None:
            try:
                listing = json.loads(hit)
            except ValueError:
                listing = None
            if listing is not None:
                self._count('iter', cfg, 1)
                return listing
        self._count('iter', cfg)
        started = self.rt.monotonic()
        listing = await call(prefix)
        ttl = cfg.ttl - (self.rt.monotonic() - started)
        if ttl > 0:
            cfg.cache.set_async(key, json.dumps(listing).encode(), ttl)
        return listing

    async def get_range(self, name: str, offset: int, length: int) -> bytes:
        """Read `length` bytes of `name` from `offset` in aligned subranges of the configured size, each cached on its
        own; the object's size comes from its cached attributes. Missing subranges are fetched from the bucket, and
        a read past the end returns what lies before it, as Mimir's subrange reader does."""
        cfg = self.cfg.find('get_range', name) if offset >= 0 and length > 0 else None
        if cfg is None:
            return await self.bucket.get_range(name, offset, length)
        attrs = await self._attributes(name, cfg.attributes, 'attributes', cfg)
        if attrs is None:
            raise NotFound(name)
        size, sub = attrs['size'], cfg.subrange_size
        length = min(length, size - offset)
        if length <= 0:
            return b''  # Mimir's subrange reader returns nothing past the end
        start = offset // sub * sub
        end = -(-(offset + length) // sub) * sub
        keys = {off: self._key('subrange', name, str(off), str(min(off + sub, size))) for off in range(start, end, sub)}
        self.rt.metric('thanos_store_bucket_cache_getrange_requested_bytes_total', length, config=cfg.name)
        hits = await cfg.cache.get_multi(list(keys.values()))
        self._count('get_range', cfg, len(hits) / len(keys))
        if len(hits) < len(keys):
            await self._fetch_missing(name, cfg, keys, hits, size)
        data = b''.join(hits[keys[off]] for off in range(start, end, sub))
        return data[offset - start:offset - start + length]

    async def _fetch_missing(self, name: str, cfg: _Op, keys: dict[int, str], hits: dict[str, bytes],
                             size: int) -> None:
        sub = cfg.subrange_size
        missing = _merge([[off, off + sub] for off in sorted(keys) if keys[off] not in hits], 0)
        limit = sub
        while cfg.max_sub_requests > 0 and len(missing) > cfg.max_sub_requests:
            missing = _merge(missing, limit)
            limit *= 2
        tasks = [self.rt.spawn(self.bucket.get_range(name, s, e - s), 'cache-fetch') for s, e in missing]
        failed: BaseException | None = None
        for (s, e), task in zip(missing, tasks, strict=True):
            try:
                data = await task
            except BaseException as err:  # noqa: BLE001 - errgroup: wait for every fetch, return the first error
                failed = failed or err
                continue
            for off in range(s, min(e, size), sub):
                key, piece = keys[off], data[off - s:off - s + sub]
                if key not in hits:
                    hits[key] = piece
                    cfg.cache.set_async(key, piece, cfg.subrange_ttl)
        if failed is not None:
            raise failed

    # --- writes ---------------------------------------------------------------------------------------

    def _invalidated(self, name: str) -> list[tuple[Any, str]]:
        """(cache, key prefix op) for every entry a write to `name` must invalidate."""
        attrs, exists, get = (self.cfg.find(op, name) for op in ('attributes', 'exists', 'get'))
        out = []
        if attrs is not None:
            out.append((attrs.cache, 'attrs'))
        if get is not None:
            out.append((get.cache, 'content'))
        if exists is None and get is not None:
            exists = get
        if exists is not None:
            out.append((exists.cache, 'exists'))
        return out

    async def _with_retries(self, step: Callable[[], Any]) -> bool:
        backoff = Backoff(self.rng, 0.010, 0.200)
        for attempt in range(1, 4):  # dskit backoff, MaxRetries 3
            try:
                await step()
                return True
            except CacheError:
                pass
            delay = backoff.next_delay()  # Wait draws the delay, then sleeps only while retries remain
            if attempt < 3:
                await self.rt.sleep(delay)
        self.stats['invalidation_failures'] += 1
        return False

    async def _start(self, name: str) -> None:
        targets = self._invalidated(name)
        if not targets:
            return

        async def lock() -> None:
            failed = None
            for cache, op in targets:
                try:
                    await cache.set(self._key(op, name, 'lock'), b'', LOCK_TTL)
                except CacheError as e:
                    failed = e
            if failed is not None:
                raise failed
        await self._with_retries(lock)

    async def _finish(self, name: str) -> None:
        targets = self._invalidated(name)
        if not targets:
            return

        async def remove() -> None:
            failed = None
            for cache, op in targets:
                try:
                    await cache.delete(self._key(op, name))  # a miss is not an error
                except CacheError as e:
                    failed = e
            if failed is not None:
                raise failed
        await self._with_retries(remove)

    async def put(self, name: str, data: bytes, **kw: Any) -> str:
        await self._start(name)
        etag = await self.bucket.put(name, data, **kw)
        await self._finish(name)
        return etag

    async def delete(self, name: str) -> None:
        await self._start(name)
        await self.bucket.delete(name)
        await self._finish(name)


def _merge(ranges: list[list[int]], limit: int) -> list[list[int]]:
    """`mergeRanges`: join ranges whose gap is at most `limit`."""
    out: list[list[int]] = []
    for r in ranges:
        if out and r[0] - out[-1][1] <= limit:
            out[-1][1] = r[1]
        else:
            out.append(list(r))
    return out



# --- Mimir's caching-bucket configurations (`pkg/storage/tsdb/caching_config.go`) -------------------

MiB = 1024 * 1024
SUBRANGE_SIZE = 16000
METADATA_TTLS = {                       # -blocks-storage.bucket-store.metadata-cache.*
    'tenants_list': 15 * 60.0, 'tenant_blocks_list': 5 * 60.0, 'chunks_list': 24 * 3600.0,
    'metafile_exists': 2 * 3600.0, 'metafile_doesnt_exist': 5 * 60.0, 'metafile_content': 24 * 3600.0,
    'metafile_attributes': 168 * 3600.0, 'block_index_attributes': 168 * 3600.0, 'bucket_index_content': 5 * 60.0,
}
_BLOCK_ID = re.compile(r'^[0-9A-Z]{26,32}$')  # a ULID; the model's block IDs are 26 to 32 of these characters
_TENANT_DIR = re.compile(r'^[^/]+/?$')
_CHUNK_FILE = re.compile(r'^.*/chunks/\d+$')


def is_meta_file(name: str) -> bool:
    """Whether `name` is a block's meta.json, a deletion mark or a tenant deletion mark."""
    return name.endswith(('/meta.json', '/deletion-mark.json', '/markers/tenant-deletion-mark.json'))


def is_block_index_file(name: str) -> bool:
    """Whether `name` is a block's index file."""
    parts = name.split('/')
    return len(parts) >= 2 and parts[-1] == 'index' and bool(_BLOCK_ID.match(parts[-2]))


def is_chunk_file(name: str) -> bool:
    """Whether `name` is one of a block's chunks segment files."""
    return bool(_CHUNK_FILE.match(name))


def configure_metadata(cfg: CachingBucketConfig, cache: Any, ttls: dict | None = None) -> CachingBucketConfig:
    """`configureMetadataCaching`: in `cfg`, metafiles, block-index attributes, the bucket index and three listings go
    to `cache`, with the default TTLs or those in `ttls`."""
    t = dict(METADATA_TTLS, **(ttls or {}))
    cfg.cache_exists('metafile', cache, is_meta_file, t['metafile_exists'], t['metafile_doesnt_exist'])
    cfg.cache_get('metafile', cache, is_meta_file, MiB, t['metafile_content'], t['metafile_exists'],
                  t['metafile_doesnt_exist'])
    cfg.cache_attributes('metafile', cache, is_meta_file, t['metafile_attributes'])
    cfg.cache_attributes('block-index', cache, is_block_index_file, t['block_index_attributes'])
    cfg.cache_get('bucket-index', cache, lambda n: n.endswith('/bucket-index.json.gz'), MiB,
                  t['bucket_index_content'], 0, 0)  # existence never cached
    cfg.cache_iter('tenants-iter', cache, lambda d: d == '', t['tenants_list'])
    cfg.cache_iter('tenant-blocks-iter', cache, lambda d: bool(_TENANT_DIR.match(d)), t['tenant_blocks_list'])
    cfg.cache_iter('chunks-iter', cache, lambda d: d.endswith('/chunks'), t['chunks_list'])
    return cfg
