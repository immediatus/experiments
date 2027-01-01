"""The key-value medium on a consensus store: a Consul-like server and dskit's Consul client, over rt.

v1 to v4 keep their hash rings here, one key per ring, so the medium's inside is what the ring's parties
share through it, from the two programs' documented and coded behaviour:

**The server, Consul as a single Raft node** (Consul's KV and blocking-query API pages):
- *Durable, ordered writes.* Every check-and-set is a Raft log entry, appended and synced before it
  applies; writes waiting together share one sync (Raft batches up to 64 entries). The entry's index is
  the key's ModifyIndex. A check-and-set with index 0 creates only; with any other index it applies only
  if that index is the key's ModifyIndex. A failed check-and-set still takes a log entry.
- *Blocking reads.* A read with an index and a wait returns once the key's index passes the caller's,
  or after the wait plus up to a sixteenth of it as random jitter; a timeout returns the same index.
- *Leadership.* A server that starts or restarts replays its log and answers "No cluster leader" until
  its election timer fires, after a random time in [T, 2T) of the heartbeat timeout T (5 s; to verify
  against Consul's `raft_multiplier`), and its first entry as leader, a no-op, is committed.

**The client, dskit's `kv/consul`** (flag defaults in comments):
- *CAS.* Up to 10 attempts; between attempts it sleeps one random delay under `cas-retry-delay` (1 s),
  drawn once per CAS. A failed read, a failed write or a conflict each use an attempt. The index sent is
  the last one read, and is not reset if the key disappears between attempts, as in dskit. A callback
  returning None writes nothing. After the last attempt, CasFailed.
- *Watch.* A loop of blocking reads with a 10 s wait, limited to `watch-rate-limit` (1 per second,
  burst 1). Errors back off from a [1 s, 2 s) window doubling up to 1 min. An unchanged index means
  nothing changed, so the callback is not called; a lower index resets to 0. The callback gets only the
  latest value: a watch may skip versions, and never goes back.
- *Timeouts.* Each request has the HTTP client timeout, `client-timeout` (20 s).

Not modelled, each a ruling in the plan: a cluster of several servers, Raft snapshots, and consistency
modes (with one server every read is consistent). Values are JSON values; the ring's codec is the
ring's own.
"""
from __future__ import annotations

import json
import math
from typing import Any, Callable

from cairn.rt.api import Cancelled, DiskError, RpcError, RpcTimeout, RpcUnavailable

LOG = 'raft.log'
MAX_BATCH = 64               # hashicorp/raft MaxAppendEntries
LONG_POLL = 10.0             # dskit longPollDuration


class CasFailed(Exception):
    """Every attempt of a check-and-set failed."""


class NoLeader(Exception):
    """The server has not elected itself leader yet."""


class ConsensusServer:
    """Serves `kv_get` ({key, index, wait}) -> {value, modify_index, last_index} and `kv_cas`
    ({key, value, index}) -> {ok}."""

    def __init__(self, rt: Any, election_timeout: float = 5.0):
        self.rt = rt
        self.election_timeout = election_timeout
        self.kv: dict[str, dict] = {}       # key -> {value, create_index, modify_index}
        self.raft_index = 0
        self.kvs_index = 0                  # index of the last change to the KV table
        self.leader = False
        self.pending: list[tuple[dict, Any, list]] = []
        self.writing = False
        self.waiters: dict[str, list] = {}
        self.stats = {'reads': 0, 'writes': 0, 'cas_failed': 0, 'syncs': 0}
        rt.serve('kv_get', self._get)
        rt.serve('kv_cas', self._cas)
        self.started = rt.spawn(self._start(), 'raft-start')

    async def _start(self) -> None:
        disk = self.rt.disk
        try:
            data = await disk.read(LOG)
        except DiskError:  # the first start: create the log, and make its name durable
            data = b''
            await disk.write(LOG, b'')
            await disk.fsync(LOG)
            await disk.fsync_dir()
        for line in data.split(b'\n'):
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # an entry torn by a crash was never acknowledged
            self._apply(entry)
        t = self.election_timeout
        await self.rt.sleep(self.rt.rng('raft').uniform(t, 2 * t))
        # a new leader's first entry is a no-op, committed before it serves (hashicorp/raft); so the
        # first write after an election never takes the index an empty table reported
        done, result = self.rt.event(), []
        self.pending.append(({'noop': True}, done, result))
        if not self.writing:
            self.rt.spawn(self._write(), 'raft-write')
        await done.wait()
        self.leader = True

    def _index_of(self, key: str) -> int:
        cur = self.kv.get(key)
        return cur['modify_index'] if cur is not None else max(self.kvs_index, 1)

    def _apply(self, entry: dict) -> bool:
        self.raft_index += 1
        if entry.get('noop'):
            return True
        key, cur = entry['key'], self.kv.get(entry['key'])
        if entry['index'] == 0:
            ok = cur is None
        else:
            ok = cur is not None and cur['modify_index'] == entry['index']
        if not ok:
            self.stats['cas_failed'] += 1
            return False
        self.kv[key] = {'value': entry['value'], 'modify_index': self.raft_index,
                        'create_index': cur['create_index'] if cur is not None else self.raft_index}
        self.kvs_index = self.raft_index
        self.stats['writes'] += 1
        for ev in self.waiters.pop(key, []):
            ev.set()
        return True

    async def _write(self) -> None:
        self.writing = True
        try:
            while self.pending:
                batch, self.pending = self.pending[:MAX_BATCH], self.pending[MAX_BATCH:]
                data = b''.join(json.dumps(entry, sort_keys=True).encode('utf-8') + b'\n'
                                for entry, _, _ in batch)
                await self.rt.disk.append(LOG, data)
                await self.rt.disk.fsync(LOG)
                self.stats['syncs'] += 1
                for entry, done, result in batch:
                    result.append(self._apply(entry))
                    done.set()
        finally:
            self.writing = False

    def _check_leader(self) -> None:
        if not self.leader:
            raise NoLeader('No cluster leader')

    async def _cas(self, caller: str, p: dict) -> dict:
        self._check_leader()
        done, result = self.rt.event(), []
        self.pending.append(({'key': p['key'], 'value': p['value'], 'index': int(p['index'])}, done, result))
        if not self.writing:
            self.rt.spawn(self._write(), 'raft-write')
        await done.wait()
        return {'ok': result[0]}

    async def _get(self, caller: str, p: dict) -> dict:
        self._check_leader()
        self.stats['reads'] += 1
        key, index, wait = p['key'], int(p.get('index', 0)), float(p.get('wait', 0))
        if index > 0 and wait > 0 and self._index_of(key) <= index:
            ev = self.rt.event()
            self.waiters.setdefault(key, []).append(ev)
            jitter = self.rt.rng('consul').uniform(0.0, wait / 16)

            async def timer() -> None:
                await self.rt.sleep(wait + jitter)
                ev.set()
            timeout = self.rt.spawn(timer(), 'blocking-query')
            try:
                await ev.wait()
            finally:
                timeout.cancel()
                if ev in self.waiters.get(key, []):
                    self.waiters[key].remove(ev)
            self._check_leader()
        cur = self.kv.get(key)
        return {'value': cur['value'] if cur is not None else None,
                'modify_index': cur['modify_index'] if cur is not None else 0,
                'last_index': self._index_of(key)}


# --- the client -------------------------------------------------------------------------------

async def instrumented(rt: Any, operation: str, coro: Any) -> Any:
    """dskit's KV metrics wrapper, around every backend: `coro`, a GET or CAS named by `operation`, is awaited and
    observed on `rt` in kv_request_duration_seconds with its operation and a status code, 200 on success and 500 on any
    error."""
    t0, code = rt.monotonic(), '500'
    try:
        out = await coro
        code = '200'
        return out
    finally:
        rt.metric('kv_request_duration_seconds', rt.monotonic() - t0, operation=operation, status_code=code)


class Backoff:
    """dskit's backoff: a delay drawn uniformly from a window that starts at [min, 2 min) and doubles,
    both ends, until its upper end reaches max."""

    def __init__(self, rng: Any, min_backoff: float, max_backoff: float):
        self.rng, self.min, self.max = rng, min_backoff, max_backoff
        self.reset()

    def reset(self) -> None:
        self.lo, self.hi = self.min, min(2 * self.min, self.max)

    def next_delay(self) -> float:
        if self.lo >= self.hi:
            return self.lo
        delay = self.rng.uniform(self.lo, self.hi)
        if self.hi < self.max:
            self.lo, self.hi = min(2 * self.lo, self.max), min(2 * self.hi, self.max)
        return delay


class _RateLimiter:
    """golang.org/x/time/rate's Wait: a token bucket that starts full; a caller takes a token at once
    and waits until the bucket would have held it."""

    def __init__(self, rt: Any, rate: float, burst: int):
        self.rt, self.rate, self.burst = rt, rate, max(1, burst)
        self.tokens, self.at = float(self.burst), rt.monotonic()

    async def wait(self) -> None:
        if self.rate <= 0:
            return
        now = self.rt.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.at) * self.rate)
        self.at = now
        self.tokens -= 1
        if self.tokens < 0:
            await self.rt.sleep(-self.tokens / self.rate)


class ConsensusClient:
    """dskit's Consul client, as each ring member and ring reader holds one."""

    def __init__(self, rt: Any, server: str,
                 client_timeout: float = 2 * LONG_POLL,  # -consul.client-timeout
                 cas_retry_delay: float = 1.0,           # -consul.cas-retry-delay
                 watch_rate_limit: float = 1.0,          # -consul.watch-rate-limit
                 watch_burst_size: int = 1,              # -consul.watch-burst-size
                 max_cas_retries: int = 10):
        self.rt, self.server = rt, server
        self.timeout = client_timeout
        self.cas_retry_delay = cas_retry_delay
        self.watch_rate_limit, self.watch_burst_size = watch_rate_limit, watch_burst_size
        self.max_cas_retries = max_cas_retries
        self.attempts = 0
        self.errors = 0

    async def _read(self, key: str, index: int = 0, wait: float = 0.0, deadline: float = math.inf) -> dict:
        return await self._call('kv_get', {'key': key, 'index': index, 'wait': wait}, deadline)

    async def _call(self, method: str, payload: dict, deadline: float) -> dict:
        """One request, ended by the client timeout or the caller's deadline; past the deadline none is sent."""
        left = deadline - self.rt.monotonic()
        if left <= 0:
            raise RpcTimeout('%s: deadline exceeded' % method)
        return await self.rt.rpc(self.server, method, payload, min(self.timeout, left))

    async def get(self, key: str) -> Any:
        """The key's value, or None."""
        self.rt.touch('ring:' + key, 'read')
        return (await instrumented(self.rt, 'GET', self._read(key)))['value']

    async def cas(self, key: str, fn: Callable[[Any], Any]) -> None:
        """Apply `fn` to the current value and write the result if the key has not changed meanwhile."""
        self.rt.touch('ring:' + key, 'write')
        await instrumented(self.rt, 'CAS', self._cas(key, fn))

    async def overwrite(self, key: str, value: Any, timeout: float) -> None:
        """A CAS that ignores what is there, under a deadline, as the multi client mirrors a write. The requests
        obey the deadline and the pauses between attempts do not (dskit calls time.Sleep), so a silent server
        holds the caller for the timeout plus up to nine pauses."""
        self.rt.touch('ring:' + key, 'write')
        await instrumented(self.rt, 'CAS', self._cas(key, lambda _: value, self.rt.monotonic() + timeout))

    async def _cas(self, key: str, fn: Callable[[Any], Any], deadline: float = math.inf) -> None:
        sleep = self.rt.rng('kv').uniform(0.0, self.cas_retry_delay) if self.cas_retry_delay > 0 else 0.0
        index = 0
        for attempt in range(self.max_cas_retries):
            if attempt > 0 and sleep > 0:
                await self.rt.sleep(sleep)
            self.attempts += 1
            try:
                current = await self._read(key, deadline=deadline)
            except (RpcError, RpcTimeout, RpcUnavailable):
                continue
            if current['value'] is not None:
                index = current['modify_index']
            new = fn(current['value'])
            if new is None:
                return
            try:
                out = await self._call('kv_cas', {'key': key, 'value': new, 'index': index}, deadline)
            except (RpcError, RpcTimeout, RpcUnavailable):
                continue
            if out['ok']:
                return
        raise CasFailed('failed to CAS %s' % key)

    async def watch_key(self, key: str, fn: Callable[[Any], bool]) -> None:
        """Call `fn` with each new value of the key until it returns False."""
        self.rt.touch('ring:' + key, 'read')
        backoff = Backoff(self.rt.rng('kv-backoff'), 1.0, 60.0)
        limiter = _RateLimiter(self.rt, self.watch_rate_limit, self.watch_burst_size)
        index = 0
        while True:
            await limiter.wait()
            try:
                out = await self._read(key, index, LONG_POLL)
            except (RpcError, RpcTimeout, RpcUnavailable):
                self.errors += 1
                await self.rt.sleep(backoff.next_delay())
                continue
            except Cancelled:
                raise
            backoff.reset()
            last = out['last_index']
            if last == 0:
                index, skip = 1, False
            elif last < index:
                index, skip = 0, False
            elif last == index:
                skip = True
            else:
                index, skip = last, False
            if skip or out['value'] is None:
                continue
            if not fn(out['value']):
                return
