"""The cache medium: memcached servers and the sharding client Mimir uses, as components over rt.

The inside of this medium is what its parties (store-gateways, queriers, rulers) share through it, and it
comes from the two programs' real mechanisms, read from their source:

**The server, memcached 1.6** (`settings_init`, `slabs.c`, `items.c`, `slab_automove.c`,
`slabs_mover.c`):
- *Memory in slab classes.* Memory (`-m`, 64 MiB by default) is cut into 1 MiB pages. A page is claimed
  by one slab class when that class runs out of chunks. Chunk sizes start at 96 bytes (a 48-byte item
  header plus `-n 48`) and grow by `-f 1.25`, aligned to 8 bytes, up to half a page. A class that has
  no page always gets its first, even past the limit. An item occupies the smallest chunk that holds its
  header, CAS, key and value; an item larger than half a page takes several chunks of the largest class.
  An item larger than `-I` (1 MiB, header included) is refused.
- *A segmented LRU per class.* New items enter HOT. The first hit marks an item fetched, the second
  active. HOT is held to 20% of the class's item bytes and WARM to 40%: an item leaving HOT goes to WARM
  if active and to COLD if not, and an active item reaching WARM's tail is kept in WARM. A hit that makes
  a COLD item active moves it to WARM. Evictions take COLD's tail, then HOT's. So one burst of new keys
  evicts what was read once, not what was read twice.
- *Expiry on a whole-second clock.* The server's clock ticks once a second from its start, and an item
  set with a TTL of `t` seconds expires when the clock reaches the tick it was set at plus `t`: its real
  lifetime is between `t - 1` and `t`. A TTL of 0 never expires. An expired item is gone at its next
  read, and its memory is reclaimed before any live item is evicted (the LRU crawler).
- *Slab automove* (mode 1, the default). Once a second the server samples each class: whether it
  evicted, and the age of its COLD tail. Over a window of 10 samples, a page moves from the class with
  the oldest items (more than 2 pages) to a class that evicted in more than half the window, if the
  latter's age is under 0.8 of the former's. A page moves to the global pool instead when a class holds
  more than 2.5 pages of free chunks, memory is at its limit and the class was quiet for the window.
  The moved page is the class's first (oldest); its live items are copied into free chunks of the same
  class, and items at the class's COLD tail are evicted to make room when there are none.

**The client, dskit's memcached client as Mimir configures it** (`-*.memcached.*` flags):
- keys go to servers by jump consistent hash over the naturally sorted server list (so `cache-10`
  sorts after `cache-9`, and adding a server moves only its share of keys);
- a get of more than `max-get-multi-batch-size` (100) keys is split into batches, at most
  `max-get-multi-concurrency` (100) in flight per client; each server call has the socket `timeout`
  (200 ms); a failed or timed-out call returns its keys as misses;
- a set goes into a queue of `max-async-buffer-size` (25,000) served by `max-async-concurrency` (50)
  workers; when every worker is busy and the queue is full the set is dropped and counted as skipped;
- a value over `max-item-size` (1 MiB) is skipped without a request;
- TTLs are sent in whole seconds, as the client converts them.

Values cross RPC as base64 in JSON. Not modelled: the server's
CPU and process memory, connection set-up, and the age limits of the HOT and WARM segments.
"""
from __future__ import annotations

import base64
import collections
import hashlib
import heapq
import math
import re
from typing import Any

from cairn.media.sync import Gate
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable

PAGE = 1024 * 1024                   # settings.slab_page_size
CHUNK_MAX = PAGE // 2                # settings.slab_chunk_size_max
HEADER = 48                          # sizeof(item) on a 64-bit build
CAS = 8                              # the CAS value every item carries by default
ALIGN = 8                            # CHUNK_ALIGN_BYTES
MAX_CLASSES = 64                     # MAX_NUMBER_OF_SLAB_CLASSES
HOT_PCT, WARM_PCT = 20, 40           # settings.hot_lru_pct, settings.warm_lru_pct
WINDOW = 10                          # settings.slab_automove_window
AGE_RATIO = 0.8                      # settings.slab_automove_ratio
MIN_PAGES_FOR_SOURCE = 2
MIN_PAGES_FOR_RECLAIM = 2.5
CLOCK_START = 62                     # the clock starts at ITEM_UPDATE_INTERVAL + 2 seconds
MAX_KEY = 250                        # KEY_MAX_LENGTH
HOT, WARM, COLD = 'hot', 'warm', 'cold'


def slab_sizes(factor: float = 1.25, chunk_size: int = 48) -> list[int]:
    """Chunk sizes of the slab classes, as `slabs_init` computes them from the growth `factor` and the smallest
    `chunk_size`."""
    sizes = []
    size = HEADER + chunk_size
    while len(sizes) + 1 < MAX_CLASSES - 1:
        if size >= CHUNK_MAX / factor:
            break
        if size % ALIGN:
            size += ALIGN - size % ALIGN
        sizes.append(size)
        size = int(size * factor)  # an unsigned int multiplied by a double
    sizes.append(CHUNK_MAX)
    return sizes


def item_size(key: str, nbytes: int) -> int:
    """The bytes an item takes: header, CAS, `key` and its terminator, the `nbytes` of value and its "\r\n"."""
    return HEADER + CAS + len(key.encode('utf-8')) + 1 + nbytes + 2


class _Page:
    __slots__ = ('free', 'items')

    def __init__(self, chunks: int):
        self.free = chunks
        self.items: list[str] = []  # one entry per chunk an item holds on this page


class _Item:
    __slots__ = ('key', 'value', 'size', 'cls', 'pages', 'exptime', 'time', 'fetched', 'active', 'seg')

    def __init__(self, key: str, value: bytes, size: int, cls: int, exptime: int, time: int):
        self.key, self.value, self.size, self.cls = key, value, size, cls
        self.pages: list[_Page] = []
        self.exptime, self.time = exptime, time
        self.fetched = self.active = False
        self.seg = HOT


class _Class:
    def __init__(self, size: int):
        self.size = size
        self.perslab = PAGE // size
        self.pages: list[_Page] = []
        self.lru = {HOT: collections.OrderedDict(), WARM: collections.OrderedDict(),
                    COLD: collections.OrderedDict()}  # key -> None; the head is the end
        self.bytes = {HOT: 0, WARM: 0, COLD: 0}
        self.expiries: list[tuple[int, str]] = []  # (exptime, key); stale entries are skipped
        self.evictions = 0
        self.window: collections.deque = collections.deque(maxlen=WINDOW)  # (evicted, dirty, age)
        self.seen_evictions = 0
        self.seen_pages = 0

    def free(self) -> int:
        return sum(p.free for p in self.pages)  # integer sum


class CacheServer:
    """One memcached process. Serves `get_multi` ({keys}) -> {hits: {key: base64}}, `set` and `add`
    ({key, value, ttl}) -> {stored}, and `delete` ({key}) -> {deleted}."""

    def __init__(self, rt: Any, memory: int = 64 * 1024 * 1024, item_size_max: int = PAGE,
                 factor: float = 1.25):
        self.rt = rt
        self.limit_pages = memory // PAGE
        self.item_size_max = item_size_max
        self.classes = [_Class(size) for size in slab_sizes(factor)]
        self.items: dict[str, _Item] = {}
        self.malloced = 0     # pages taken from memory, including the global pool's
        self.pool = 0         # pages in the global pool
        self.start = rt.monotonic()
        self.checked = self._clock()
        self.automove_runs = 0
        self.counts = collections.Counter()
        self.bytes = 0  # memcached's `bytes` stat: the size of every linked item
        rt.serve('get_multi', self._serve_get)
        rt.serve('set', self._serve_set)
        rt.serve('add', self._serve_add)
        rt.serve('delete', self._serve_delete)

    # --- the clock and automove ---------------------------------------------------------------

    def _clock(self) -> int:
        return CLOCK_START + int(self.rt.monotonic() - self.start)

    def _catch_up(self) -> None:
        """Run the once-a-second automove checks that fell due since the last request. Nothing reads
        the cache between requests, so running them late gives the state they would have produced."""
        now = self._clock()
        while self.checked < now:
            self.checked += 1
            if not self._automove(self.checked) and all(
                    len(c.window) == WINDOW and not any(s[1] for s in c.window) for c in self.classes):
                # every window holds only idle samples and nothing moved: until the next request
                # changes something, every later check decides the same
                self.checked = now
                break

    def _sample(self, cls: _Class, now: int) -> None:
        evicted = cls.evictions - cls.seen_evictions
        grew = len(cls.pages) > cls.seen_pages
        cls.seen_evictions, cls.seen_pages = cls.evictions, len(cls.pages)
        tail = next(iter(cls.lru[COLD]), None)
        age = now - self.items[tail].time if tail is not None else 0
        cls.window.append((evicted > 0, evicted > 0 or grew, age))

    def _automove(self, now: int) -> bool:
        self.automove_runs += 1
        for cls in self.classes:
            self._sample(cls, now)
        at_limit = self.malloced >= self.limit_pages
        oldest = youngest = None
        oldest_age, youngest_age = 0.0, math.inf
        for i, cls in enumerate(self.classes):
            dirty = sum(s[1] for s in cls.window)  # integer sum
            if cls.free() > cls.perslab * MIN_PAGES_FOR_RECLAIM and at_limit and dirty == 0:
                self._move_page(i, None)
                return True
            age = sum(s[2] for s in cls.window) / WINDOW  # integer sum
            if age > oldest_age and len(cls.pages) > MIN_PAGES_FOR_SOURCE:
                oldest, oldest_age = i, age
            evicted_seen = sum(s[0] for s in cls.window)  # integer sum
            if age < youngest_age and evicted_seen > WINDOW / 2:
                youngest, youngest_age = i, age
        if youngest is not None and oldest is not None and youngest != oldest \
                and self.automove_runs > WINDOW and youngest_age < oldest_age * AGE_RATIO \
                and self.classes[youngest].window[-1][0]:
            self._move_page(oldest, youngest)
            return True
        return False

    def _move_page(self, src: int, dst: int | None) -> None:
        """Move the first page of class `src` to class `dst`, or to the global pool."""
        cls = self.classes[src]
        page = cls.pages[0]
        now = self._clock()
        for key in list(page.items):
            item = self.items.get(key)
            if item is None or page not in item.pages:
                continue
            if self._expired(item, now):
                self._unlink(item)
                self.counts['reclaimed'] += 1
                continue
            while page in item.pages:
                target = next((p for p in cls.pages[1:] if p.free > 0), None)
                if target is None:
                    victim = self._evict(cls, src)
                    if victim is None:
                        self._unlink(item)  # no chunk to copy it to: it is lost with the page
                        break
                    if key not in self.items:
                        break  # the item itself was the victim
                    continue
                k = item.pages.index(page)
                item.pages[k] = target
                page.items.remove(key)
                page.free += 1
                target.items.append(key)
                target.free -= 1
        cls.pages.pop(0)
        if dst is None:
            self.pool += 1
        else:
            self.classes[dst].pages.append(_Page(self.classes[dst].perslab))
        self.counts['slabs_moved'] += 1

    # --- memory -------------------------------------------------------------------------------

    def class_of(self, size: int) -> int:
        for i, cls in enumerate(self.classes):
            if size <= cls.size:
                return i
        return len(self.classes) - 1  # a large item: several chunks of the largest class

    def class_pages(self, i: int) -> int:
        return len(self.classes[i].pages)

    def _new_page(self, i: int) -> _Page | None:
        cls = self.classes[i]
        if self.pool > 0:
            self.pool -= 1
        elif self.malloced + 1 > self.limit_pages and cls.pages:
            return None
        else:
            self.malloced += 1
        page = _Page(cls.perslab)
        cls.pages.append(page)
        return page

    def _chunk(self, i: int, exclude: _Item | None = None) -> _Page | None:
        cls = self.classes[i]
        for _ in range(8):
            page = next((p for p in cls.pages if p.free > 0), None)
            if page is not None:
                return page
            if self._reclaim(cls) or self._new_page(i) is not None:
                continue
            if self._evict(cls, i, exclude) is None:
                return None
        return None

    def _reclaim(self, cls: _Class) -> bool:
        """Free one expired item of the class, as the LRU crawler would have."""
        now = self._clock()
        while cls.expiries and cls.expiries[0][0] <= now:
            exptime, key = heapq.heappop(cls.expiries)
            item = self.items.get(key)
            if item is not None and item.exptime == exptime and self.classes.index(cls) == item.cls:
                self._unlink(item)
                self.counts['reclaimed'] += 1
                return True
        return False

    def _evict(self, cls: _Class, i: int, exclude: _Item | None = None) -> str | None:
        for seg in (COLD, HOT):
            for key in cls.lru[seg]:
                if exclude is not None and key == exclude.key:
                    continue
                self._unlink(self.items[key])
                cls.evictions += 1
                self.counts['evictions'] += 1
                return key
        return None

    # --- the LRU ------------------------------------------------------------------------------

    def _relink(self, item: _Item, seg: str) -> None:
        cls = self.classes[item.cls]
        del cls.lru[item.seg][item.key]
        cls.bytes[item.seg] -= item.size
        item.seg = seg
        cls.lru[seg][item.key] = None
        cls.bytes[seg] += item.size

    def _juggle(self, cls: _Class) -> None:
        total = sum(cls.bytes.values())  # integer sum
        while cls.lru[HOT] and cls.bytes[HOT] > total * HOT_PCT / 100:
            item = self.items[next(iter(cls.lru[HOT]))]
            if item.active:
                item.active = False
                self._relink(item, WARM)
            else:
                self._relink(item, COLD)
        for _ in range(len(cls.lru[WARM])):
            if cls.bytes[WARM] <= total * WARM_PCT / 100:
                break
            item = self.items[next(iter(cls.lru[WARM]))]
            if item.active:
                item.active = False
                self._relink(item, WARM)
            else:
                self._relink(item, COLD)

    def _unlink(self, item: _Item) -> None:
        cls = self.classes[item.cls]
        del cls.lru[item.seg][item.key]
        cls.bytes[item.seg] -= item.size
        for page in item.pages:
            page.items.remove(item.key)
            page.free += 1
        item.pages = []
        del self.items[item.key]
        self.bytes -= item.size

    @staticmethod
    def _expired(item: _Item, now: int) -> bool:
        return item.exptime != 0 and item.exptime <= now

    # --- commands -----------------------------------------------------------------------------

    def store(self, key: str, value: bytes, ttl: int) -> bool:
        """memcached `set`: True if stored, False if refused (too large, or out of memory)."""
        self._catch_up()
        size = item_size(key, len(value))
        if size > self.item_size_max:
            self.counts['too_large'] += 1
            return False
        old = self.items.get(key)
        if old is not None:
            self._unlink(old)
        i = self.class_of(size)
        cls = self.classes[i]
        now = self._clock()
        item = _Item(key, bytes(value), size, i, now + int(ttl) if ttl else 0, now)
        chunks = max(1, math.ceil(size / CHUNK_MAX)) if size > CHUNK_MAX else 1
        for _ in range(chunks):
            page = self._chunk(i, item)
            if page is None:
                for p in item.pages:
                    p.items.remove(key)
                    p.free += 1
                self.counts['outofmemory'] += 1
                return False
            page.free -= 1
            page.items.append(key)
            item.pages.append(page)
        self.items[key] = item
        self.bytes += size
        cls.lru[HOT][key] = None
        cls.bytes[HOT] += size
        if item.exptime:
            heapq.heappush(cls.expiries, (item.exptime, key))
        self._juggle(cls)
        return True

    def _live(self, key: str, now: int) -> '_Item | None':
        """The item under key, unlinking it if it has expired (memcached's `do_item_get`)."""
        item = self.items.get(key)
        if item is not None and self._expired(item, now):
            self._unlink(item)
            self.counts['expired'] += 1
            item = None
        return item

    def add(self, key: str, value: bytes, ttl: int) -> bool:
        """memcached `add`: store only if no live item has the key. A refused add leaves the value and,
        as `do_item_update` does, refreshes the item's time (memcached 1.6 `do_store_item`, NREAD_ADD)."""
        return self._add(key, value, ttl) == 'stored'

    def _add(self, key: str, value: bytes, ttl: int) -> str:
        """'stored', 'exists', or 'error' (too large or out of memory). The size check comes first, as
        `process_update_command` allocates the item before `do_store_item` looks for the key."""
        self._catch_up()
        if item_size(key, len(value)) > self.item_size_max:
            self.counts['too_large'] += 1
            return 'error'
        now = self._clock()
        item = self._live(key, now)
        if item is not None:
            item.time = now
            return 'exists'
        return 'stored' if self.store(key, value, ttl) else 'error'

    def delete(self, key: str) -> bool:
        """memcached `delete`: True (DELETED) if a live item was removed, False (NOT_FOUND) if none."""
        self._catch_up()
        item = self._live(key, self._clock())
        if item is None:
            self.counts['delete_misses'] += 1
            return False
        self._unlink(item)
        self.counts['delete_hits'] += 1
        return True

    def fetch(self, keys: list[str]) -> dict[str, bytes]:
        """memcached `get` of several keys: the values of those present and unexpired."""
        self._catch_up()
        now = self._clock()
        hits = {}
        for key in keys:
            item = self._live(key, now)
            if item is None:
                self.counts['misses'] += 1
                continue
            self.counts['hits'] += 1
            hits[key] = item.value
            if not item.fetched:
                item.fetched = True
            elif not item.active:
                item.active = True
                item.time = now
                if item.seg == COLD:
                    item.active = False
                    self._relink(item, WARM)
        return hits

    def stats(self) -> dict[str, int]:
        out = {k: self.counts[k] for k in ('hits', 'misses', 'evictions', 'expired', 'reclaimed',
                                           'slabs_moved', 'outofmemory', 'too_large', 'requests')}
        out['items'] = len(self.items)
        out['bytes'] = sum(item.size for item in self.items.values())  # integer sum
        out['pages'] = self.malloced
        return out

    def check(self) -> None:
        """Assert the accounting is consistent (for tests)."""
        for i, cls in enumerate(self.classes):
            assert sum(len(p.items) + p.free for p in cls.pages) == len(cls.pages) * cls.perslab, i  # integer sum
            for seg in (HOT, WARM, COLD):
                assert cls.bytes[seg] == sum(self.items[k].size for k in cls.lru[seg]), (i, seg)  # integer sum
        held = collections.Counter(k for cls in self.classes for p in cls.pages for k in p.items)
        assert held == collections.Counter({k: len(it.pages) for k, it in self.items.items()})
        assert sum(len(c.pages) for c in self.classes) + self.pool <= self.malloced + len(self.classes)  # integer sum
        assert self.bytes == sum(it.size for it in self.items.values())  # integer sum

    # --- RPC ----------------------------------------------------------------------------------

    def _metrics(self, op: str) -> None:
        self.counts['requests'] += 1
        self.rt.metric('memcached_commands', 1, command=op)
        self.rt.metric('memcached_items', len(self.items))
        self.rt.metric('memcached_bytes', self.bytes)
        self.rt.metric('memcached_evictions', self.counts['evictions'])

    async def _serve_get(self, caller: str, payload: dict) -> dict:
        hits = self.fetch(list(payload['keys']))
        self._metrics('get')
        return {'hits': {k: base64.b64encode(v).decode('ascii') for k, v in hits.items()}}

    async def _serve_set(self, caller: str, payload: dict) -> dict:
        stored = self.store(payload['key'], base64.b64decode(payload['value']), int(payload['ttl']))
        self._metrics('set')
        if not stored:
            raise ValueError('SERVER_ERROR object too large for cache or out of memory')
        return {'stored': True}

    async def _serve_add(self, caller: str, payload: dict) -> dict:
        status = self._add(payload['key'], base64.b64decode(payload['value']), int(payload['ttl']))
        self._metrics('set')  # memcached counts an add as cmd_set
        if status == 'error':
            raise ValueError('SERVER_ERROR object too large for cache or out of memory')
        return {'stored': status == 'stored'}

    async def _serve_delete(self, caller: str, payload: dict) -> dict:
        deleted = self.delete(payload['key'])
        self._metrics('delete')
        return {'deleted': deleted}


# --- the client -------------------------------------------------------------------------------

MAX_TTL = 30 * 24 * 3600  # dskit maxTTL: memcached reads a longer expiry as a UNIX time


def ttl_seconds(ttl: float) -> int | None:
    """dskit `toSeconds`: `ttl` in whole seconds, truncated. None (ErrInvalidTTL) for a TTL over 30 days, or a non-zero
    TTL under one second, which would truncate to memcached's 0, "never expire"."""
    if ttl > MAX_TTL:
        return None
    secs = int(ttl)
    if ttl != 0 and secs <= 0:
        return None
    return secs


class CacheError(Exception):
    """A synchronous cache operation failed: the server timed out or erred, or the TTL was invalid."""


def key_hash(key: str) -> int:
    """A 64-bit hash of the key. dskit uses xxhash64; the standard library has none, and jump hash
    needs only a uniform 64-bit value, so the first 8 bytes of SHA-256 stand in (Ruling in the plan)."""
    return int.from_bytes(hashlib.sha256(key.encode('utf-8')).digest()[:8], 'big')


def jump_hash(key: int, buckets: int) -> int:
    """Jump consistent hash (Lamport and Veach, 2014): the bucket of `key` among `buckets`."""
    b, j = -1, 0
    while j < buckets:
        b = j
        key = (key * 2862933555777941757 + 1) & 0xFFFFFFFFFFFFFFFF
        j = int((b + 1) * (float(1 << 31) / float((key >> 33) + 1)))
    return b


def natural_key(name: str) -> list:
    """Sort key for `name` that orders digit runs by value, so `cache-10` follows `cache-9`."""
    return [(0, int(part), '') if part.isdigit() else (1, 0, part) for part in re.split(r'(\d+)', name)]


class CacheClient:
    """The memcached client a Mimir component holds for one cache."""

    def __init__(self, rt: Any, servers: list[str], timeout: float = 0.2,
                 max_item_size: int = PAGE,                # -*.memcached.max-item-size
                 max_async_concurrency: int = 50,          # -*.memcached.max-async-concurrency
                 max_async_buffer_size: int = 25000,       # -*.memcached.max-async-buffer-size
                 max_get_multi_concurrency: int = 100,     # -*.memcached.max-get-multi-concurrency
                 max_get_multi_batch_size: int = 100):     # -*.memcached.max-get-multi-batch-size
        self.rt, self.timeout = rt, timeout
        self.max_item_size = max_item_size
        self.max_async_concurrency, self.max_async_buffer_size = max_async_concurrency, max_async_buffer_size
        self.batch_size = max_get_multi_batch_size
        self.gate = Gate(rt, max_get_multi_concurrency)
        self.queue: collections.deque = collections.deque()
        self.workers = 0
        self.skipped: collections.Counter = collections.Counter()
        self.failures: collections.Counter = collections.Counter()
        self.servers: list[str] = []
        self.set_servers(servers)

    def set_servers(self, servers: list[str]) -> None:
        self.servers = sorted(servers, key=natural_key)

    def server_for(self, key: str) -> str:
        if len(self.servers) == 1:
            return self.servers[0]
        return self.servers[jump_hash(key_hash(key), len(self.servers))]

    def _skip(self, reason: str) -> None:
        self.skipped[reason] += 1
        self.rt.metric('cache_client_skipped', 1, reason=reason)

    @staticmethod
    def _legal(key: str) -> bool:
        return 0 < len(key.encode('utf-8')) <= MAX_KEY and not any(c <= ' ' or c == '\x7f' for c in key)

    # --- get ----------------------------------------------------------------------------------

    async def get_multi(self, keys: list[str]) -> dict[str, bytes]:
        """The values found; a key on a failed or slow server is a miss."""
        keys = [k for k in keys if self._legal(k)]
        if not self.servers or not keys:
            return {}
        hits = await self._get_batched(keys)
        self.rt.metric('cache_requests_total', len(keys))  # dskit's instrumented cache counts keys
        self.rt.metric('cache_hits_total', len(hits))
        return hits

    async def _get_batched(self, keys: list[str]) -> dict[str, bytes]:
        if self.batch_size <= 0 or len(keys) <= self.batch_size:
            return await self._get_servers(keys)
        index = {s: n for n, s in enumerate(self.servers)}
        ordered = sorted(keys, key=lambda k: index[self.server_for(k)])
        batches = [ordered[n:n + self.batch_size] for n in range(0, len(ordered), self.batch_size)]
        tasks = [self.rt.spawn(self._gated(batch), 'cache-batch') for batch in batches]
        hits: dict[str, bytes] = {}
        for task in tasks:
            hits.update(await task)
        return hits

    async def _gated(self, batch: list[str]) -> dict[str, bytes]:
        await self.gate.acquire()
        try:
            return await self._get_servers(batch)
        finally:
            self.gate.release()

    async def _get_servers(self, keys: list[str]) -> dict[str, bytes]:
        by_server: dict[str, list[str]] = {}
        for k in keys:
            by_server.setdefault(self.server_for(k), []).append(k)
        tasks = [self.rt.spawn(self._get_one(s, ks), 'cache-get') for s, ks in by_server.items()]
        hits: dict[str, bytes] = {}
        for task in tasks:
            hits.update(await task)
        return hits

    async def _get_one(self, server: str, keys: list[str]) -> dict[str, bytes]:
        try:
            out = await self.rt.rpc(server, 'get_multi', {'keys': keys}, self.timeout)
        except (RpcError, RpcTimeout, RpcUnavailable) as e:
            self.failures[type(e).__name__] += 1
            self.rt.metric('cache_client_failures', 1, op='get', reason=type(e).__name__)
            return {}
        return {k: base64.b64decode(v) for k, v in out['hits'].items()}

    # --- set ----------------------------------------------------------------------------------

    def _invalid_ttl(self, op: str) -> None:
        self.failures['ErrInvalidTTL'] += 1
        self.rt.metric('cache_client_failures', 1, op=op, reason='ErrInvalidTTL')

    def set_async(self, key: str, value: bytes, ttl: float) -> None:
        """Queue a set; it is dropped (and counted) if the queue is full, the value too large or the TTL
        invalid."""
        if self.max_item_size > 0 and len(value) > self.max_item_size:
            self._skip('max_item_size')
            return
        if not self._legal(key) or not self.servers:
            self._skip('malformed_key')
            return
        secs = ttl_seconds(ttl)
        if secs is None:
            self._invalid_ttl('set')
            return
        job = (key, bytes(value), secs)
        if self.workers < self.max_async_concurrency:
            self.workers += 1
            self.rt.spawn(self._worker(job), 'cache-set')
        elif len(self.queue) < self.max_async_buffer_size:
            self.queue.append(job)
        else:
            self._skip('async_buffer_full')

    async def _worker(self, job: tuple[str, bytes, int]) -> None:
        try:
            while True:
                key, value, ttl = job
                try:
                    await self.rt.rpc(self.server_for(key), 'set',
                                      {'key': key, 'value': base64.b64encode(value).decode('ascii'),
                                       'ttl': ttl}, self.timeout)
                except (RpcError, RpcTimeout, RpcUnavailable) as e:
                    self.failures[type(e).__name__] += 1
                    self.rt.metric('cache_client_failures', 1, op='set', reason=type(e).__name__)
                if not self.queue:
                    return
                job = self.queue.popleft()
        finally:
            self.workers -= 1

    # --- synchronous set, add and delete ------------------------------------------------------

    async def _call(self, op: str, key: str, payload: dict) -> dict:
        if not self._legal(key) or not self.servers:
            raise CacheError('malformed key %r' % key)
        try:
            return await self.rt.rpc(self.server_for(key), op, payload, self.timeout)
        except (RpcError, RpcTimeout, RpcUnavailable) as e:
            self.failures[type(e).__name__] += 1
            self.rt.metric('cache_client_failures', 1, op=op, reason=type(e).__name__)
            raise CacheError('%s %s: %s' % (op, key, e)) from None

    async def _store(self, op: str, key: str, value: bytes, ttl: float) -> bool:
        """dskit `storeOperation`: a value over the max item size is skipped and reported as done."""
        if self.max_item_size > 0 and len(value) > self.max_item_size:
            self._skip('max_item_size')
            return True
        secs = ttl_seconds(ttl)
        if secs is None:
            self._invalid_ttl(op)
            raise CacheError('invalid TTL %r for %s on %s' % (ttl, op, key))
        out = await self._call(op, key, {'key': key, 'value': base64.b64encode(value).decode('ascii'),
                                         'ttl': secs})
        return bool(out['stored'])

    async def set(self, key: str, value: bytes, ttl: float) -> None:
        """A set that waits for the server; CacheError if it fails or times out."""
        await self._store('set', key, value, ttl)

    async def add(self, key: str, value: bytes, ttl: float) -> bool:
        """memcached `add`: True if stored, False if the key exists (dskit's ErrNotStored)."""
        return await self._store('add', key, value, ttl)

    async def delete(self, key: str) -> bool:
        """True if deleted, False if the key was absent (dskit's ErrCacheMiss)."""
        return bool((await self._call('delete', key, {'key': key}))['deleted'])


class LRUCache:
    """dskit's `WrapWithLRUCache` (cache/lru.go): a bounded in-process LRU (hashicorp's, `max_items`) in
    front of a cache client.
    - Lookups answer unexpired local items, drop expired ones, and ask the backend for the rest. Backend
      hits are kept locally for `default_ttl`, since the backend does not say how long they have left.
      The LRU's mutex is held across that backend request, so concurrent lookups wait for it.
    - `set` and `set_async` write both. `add` keeps the item locally only when the backend stored it.
      `delete` removes it from both.
    """

    def __init__(self, rt: Any, backend: Any, max_items: int, default_ttl: float):
        self.rt, self.backend, self.max_items, self.default_ttl = rt, backend, max_items, default_ttl
        self.items: collections.OrderedDict[str, tuple[bytes, float]] = collections.OrderedDict()
        self.mutex = Gate(rt, 1)

    def _put(self, key: str, value: bytes, ttl: float) -> None:
        self.items[key] = (value, self.rt.monotonic() + ttl)
        self.items.move_to_end(key)
        while len(self.items) > self.max_items:
            self.items.popitem(last=False)

    async def get_multi(self, keys: list[str]) -> dict[str, bytes]:
        """Look `keys` up in the in-process LRU first, then fetch the misses from the backend cache in one call.
        Fetched items enter the LRU with the default TTL, evicting the least recently used past `max_items`. Returns
        the keys found, with their values."""
        await self.mutex.acquire()
        try:
            now = self.rt.monotonic()
            found: dict[str, bytes] = {}
            miss = []
            for k in keys:
                item = self.items.get(k)
                if item is not None and item[1] > now:
                    self.items.move_to_end(k)
                    found[k] = item[0]
                    continue
                self.items.pop(k, None)
                miss.append(k)
            self.rt.metric('cache_lru_requests_total', len(keys))
            self.rt.metric('cache_lru_hits_total', len(found))
            if miss:
                for k, v in (await self.backend.get_multi(miss)).items():
                    self.items[k] = (v, now + self.default_ttl)
                    self.items.move_to_end(k)
                    while len(self.items) > self.max_items:
                        self.items.popitem(last=False)
                    found[k] = v
            return found
        finally:
            self.mutex.release()

    def set_async(self, key: str, value: bytes, ttl: float) -> None:
        self.backend.set_async(key, value, ttl)
        self._put(key, value, ttl)

    async def set(self, key: str, value: bytes, ttl: float) -> None:
        try:
            await self.backend.set(key, value, ttl)
        finally:
            self._put(key, value, ttl)

    async def add(self, key: str, value: bytes, ttl: float) -> bool:
        stored = await self.backend.add(key, value, ttl)
        if stored:
            self._put(key, value, ttl)
        return stored

    async def delete(self, key: str) -> bool:
        self.items.pop(key, None)
        return await self.backend.delete(key)
