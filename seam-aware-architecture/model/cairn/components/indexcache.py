"""The store-gateway's index cache: Mimir 3.2.7's `pkg/storage/tsdb/indexcache` on its memcached backend.

Keys (`remote.go`):
- postings `P2:<tenant>:<block>:<b64url(name:value)>`, or of that label's BLAKE2b-256 when `name:value`
  is longer than 32 bytes;
- series `S:<tenant>:<block>:<ref>`;
- expanded postings `E2:<tenant>:<block>:<b64url(BLAKE2b-256(matchers key))>:<strategy>`, where the
  matchers key is each matcher as `name` `=` `value` NUL, sorted (`CanonicalLabelMatchersKey`).

TTLs (`cache.go`): postings and series live for `BlockTTL`, the block's span rounded up to the hour, at
least an hour, and 7 days once the span is a day or more. Expanded postings live 7 days. Every store is
asynchronous; a failed or slow lookup is a miss.

Values: postings and series are the bytes read from the index. Mimir stores postings diff-varint
encoded and Snappy-compressed, so a cached postings list here is several times larger than Mimir's.
Expanded postings are compact JSON of the refs and the matchers left pending.
Series-for-postings entries serve only label-only requests, which the model does not make, so they are
left out.
"""
from __future__ import annotations

import base64
import hashlib
import math
from typing import Any

DEFAULT_TTL = 7 * 24 * 3600.0
STRATEGY = 'worst-case0.8'  # worstCaseFetchedDataStrategy.name(): '%0.1f' of series-fetch-preference 0.75
REQUESTS, HITS = 'thanos_store_index_cache_requests_total', 'thanos_store_index_cache_hits_total'


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _blake(raw: bytes) -> bytes:
    return hashlib.blake2b(raw, digest_size=32).digest()


def postings_key(tenant: str, block: str, name: str, value: str) -> str:
    """The cache key of the postings of label `name`=`value` in `block` of `tenant`; a label longer than 32 bytes is
    hashed."""
    label = ('%s:%s' % (name, value)).encode()
    return 'P2:%s:%s:%s' % (tenant, block, _b64(label if len(label) <= 32 else _blake(label)))


def series_key(tenant: str, block: str, ref: int) -> str:
    """The cache key of series `ref` in `block` of `tenant`."""
    return 'S:%s:%s:%d' % (tenant, block, ref)


def matchers_key(matchers: dict) -> str:
    """The canonical text of `matchers`, sorted by name, that expanded-postings keys hash."""
    return ''.join('%s=%s\0' % (name, value) for name, value in sorted(matchers.items()))


def expanded_postings_key(tenant: str, block: str, mkey: str, strategy: str = STRATEGY) -> str:
    """The cache key of the expanded postings of the matchers text `mkey` in `block` of `tenant`, under the postings
    `strategy`."""
    return 'E2:%s:%s:%s:%s' % (tenant, block, _b64(_blake(mkey.encode())), strategy)


def block_ttl(min_t: int, max_t: int) -> float:
    """`BlockTTL`, from a block's time range [`min_t`, `max_t`] in milliseconds."""
    hours = max(1, math.ceil((max_t - min_t) / 3600000))
    return float(hours * 3600) if hours < 24 else DEFAULT_TTL


class IndexCache:
    """`RemoteIndexCache` over a cache client."""

    def __init__(self, rt: Any, client: Any):
        self.rt, self.client = rt, client

    async def _fetch(self, kind: str, keys: list[str]) -> dict[str, bytes]:
        hits = await self.client.get_multi(keys) if keys else {}
        self.rt.metric(REQUESTS, len(keys), item_type=kind)
        if hits:
            self.rt.metric(HITS, len(hits), item_type=kind)
        return hits

    async def fetch_postings(self, tenant: str, block: str, pairs: list[tuple[str, str]]) -> dict[tuple, bytes]:
        keys = {pair: postings_key(tenant, block, *pair) for pair in pairs}
        hits = await self._fetch('Postings', list(keys.values()))
        return {pair: hits[k] for pair, k in keys.items() if k in hits}

    def store_postings(self, tenant: str, block: str, pair: tuple[str, str], data: bytes, ttl: float) -> None:
        self.client.set_async(postings_key(tenant, block, *pair), data, ttl)

    async def fetch_series_for_refs(self, tenant: str, block: str, refs: list[int]) -> tuple[dict[int, bytes], list[int]]:
        keys = {ref: series_key(tenant, block, ref) for ref in refs}
        hits = await self._fetch('Series', list(keys.values()))
        return {r: hits[k] for r, k in keys.items() if k in hits}, [r for r, k in keys.items() if k not in hits]

    def store_series_for_ref(self, tenant: str, block: str, ref: int, data: bytes, ttl: float) -> None:
        self.client.set_async(series_key(tenant, block, ref), data, ttl)

    async def fetch_expanded_postings(self, tenant: str, block: str, mkey: str) -> bytes | None:
        key = expanded_postings_key(tenant, block, mkey)
        return (await self._fetch('ExpandedPostings', [key])).get(key)

    def store_expanded_postings(self, tenant: str, block: str, mkey: str, data: bytes) -> None:
        self.client.set_async(expanded_postings_key(tenant, block, mkey), data, DEFAULT_TTL)
