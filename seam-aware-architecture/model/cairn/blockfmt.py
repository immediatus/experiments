"""A block's index and chunks objects, laid out so that range reads return bytes that parse.

The layout is Prometheus TSDB's, as Mimir 3.2.7's store-gateway reads it (`pkg/storage/indexheader`,
`pkg/storegateway/bucket_index_reader.go`, `bucket_chunk_reader.go`, `series_refs.go`):

- **Index.** A 5-byte header; the symbols; the series entries, each 16-byte aligned so that a series'
  reference is its offset; one postings list per label pair, and the all-postings list under the empty
  pair; the postings offset table; and at the end a fixed table of contents, six 8-byte offsets and a
  4-byte checksum. An index-header is built from the header, the TOC, the symbols and the offset table.
- **Chunks.** An 8-byte segment header, then one record per chunk of at most 120 samples, in series order.

Each record is compact JSON preceded by its total length in ten digits (where Prometheus writes a uvarint)
and padded with spaces to an estimate of its encoded size. A record whose JSON is
longer than its estimate keeps its JSON length. The estimates, per real series:
- chunk: 1.5 bytes per sample (Prometheus's 1 to 2) plus 7 (length, encoding, checksum);
- series entry: 16 + 4 per label pair + 12 per chunk;
- postings list: 12 (length, count, checksum) + 4 per series;
- symbols: 12 + each symbol and a length byte; offset table: 12 + per pair its strings and 7.
A stripe of n series is one record standing for n contiguous ones: its estimates are n times a series'.
Chunk records also carry their stripe's labels, so the readers that take a chunks object whole (the
ingester's replay, the v1 querier, the compactor) need nothing else.
"""
from __future__ import annotations

import json
import struct

HEADER = b'TIDX\x02'                  # magic and format version: index.HeaderLen is 5
HEADER_LEN = 5
TOC_LEN = 6 * 8 + 4                   # six offsets and a CRC32
SEGMENT_HEADER = b'TCHK\x01\x00\x00\x00'  # chunks segment: magic, version, padding
ALL_POSTINGS = ('', '')               # index.AllPostingsKey
CHUNK_SAMPLES = 120                   # samples per chunk (the head's chunk cut)
MAX_SERIES_SIZE = 17 * 1024           # tsdb.MaxSeriesSize: the store-gateway's read per series ref
EST_MAX_CHUNK = 16000                 # tsdb.EstimatedMaxChunkSize
BYTES_PER_SAMPLE = 1.5
PREFIX = 10                           # the length prefix's digits
_SEP = (',', ':')


def _record(obj: object, estimate: int) -> bytes:
    body = json.dumps(obj, separators=_SEP, sort_keys=True).encode()
    length = max(int(estimate), PREFIX + len(body))
    return b'%010d' % length + body + b' ' * (length - PREFIX - len(body))


def _padded(obj: object, estimate: int) -> bytes:
    body = json.dumps(obj, separators=_SEP).encode()
    return body + b' ' * max(0, int(estimate) - len(body))


def _align(buf: bytearray, to: int = 16) -> None:
    buf.extend(b' ' * (-len(buf) % to))


def chunks_in_range(ts: list[int], start: int, end: int, window: int | None = None) -> int:
    """The chunks of one series that hold a sample in [start, end]. A chunk is cut every CHUNK_SAMPLES
    samples, and, with `window` (the head's 2-hour block range), at every multiple of it as well; without
    it `ts` is one block's samples, cut from its first."""
    chunks = set()
    ordinal: dict[int, int] = {}
    for t in ts:
        w = t // window if window else 0
        k = ordinal.get(w, 0)
        ordinal[w] = k + 1
        if start <= t <= end:
            chunks.add((w, k // CHUNK_SAMPLES))
    return len(chunks)


def write(series: list) -> tuple[bytes, bytes]:
    """The index and chunks objects of a block holding `series`: [labels, n, timestamps] stripes."""
    stripes = sorted(series, key=lambda s: s[0])  # the order the ingester and compactor sort a block in
    chunks = bytearray(SEGMENT_HEADER)
    metas = []
    for labels, n, ts in stripes:
        own = []
        for k in range(0, len(ts), CHUNK_SAMPLES):
            part = list(ts[k:k + CHUNK_SAMPLES])
            own.append([len(chunks), part[0], part[-1]])
            estimate = n * (int(len(part) * BYTES_PER_SAMPLE) + 7)
            chunks.extend(_record({'l': labels, 'n': n, 't': part}, estimate))
        metas.append(own)
    index = bytearray(HEADER)
    symbols = sorted({s for labels, _, _ in stripes for pair in labels for s in pair})
    sym_at = len(index)
    index.extend(_padded(symbols, 12 + sum(len(s.encode()) + 1 for s in symbols)))  # integer sum
    _align(index)
    series_at = len(index)
    refs, postings = [], {ALL_POSTINGS: []}
    for (labels, n, _), own in zip(stripes, metas, strict=True):
        _align(index)
        ref = len(index)
        refs.append(ref)
        estimate = n * (16 + 4 * len(labels) + 12 * len(own))
        index.extend(_record({'l': labels, 'n': n, 'c': own}, estimate))
        postings[ALL_POSTINGS].append((ref, n))
        for name, value in labels:
            postings.setdefault((name, value), []).append((ref, n))
    postings_at = len(index)
    table = []
    for key in sorted(postings):
        entries = postings[key]
        off = len(index)
        index.extend(_padded([ref for ref, _ in entries], 12 + 4 * sum(n for _, n in entries)))  # integer sum
        table.append([key[0], key[1], off, len(index) - off])
    table_at = len(index)
    index.extend(_padded(table, 12 + sum(len(a.encode()) + len(b.encode()) + 7 for a, b, _, _ in table)))  # integer sum
    index.extend(struct.pack('>6Q', sym_at, series_at, 0, 0, postings_at, table_at) + b'\0' * 4)
    return bytes(index), bytes(chunks)


def toc(tail: bytes) -> dict:
    """The table of contents, from `tail`, the index's last TOC_LEN bytes."""
    sym, series, _, _, postings_at, table = struct.unpack('>6Q', tail[-TOC_LEN:][:48])
    return {'symbols': sym, 'series': series, 'postings': postings_at, 'postings_table': table}


def symbols(section: bytes) -> list[str]:
    """The symbol table, from the index's symbols `section`."""
    return json.loads(section)


def postings_table(section: bytes) -> dict[tuple[str, str], tuple[int, int]]:
    """Label pair -> (offset, length) of its postings list, from the postings-table `section`."""
    return {(a, b): (off, length) for a, b, off, length in json.loads(section)}


def postings(data: bytes) -> list[int]:
    """The series references of one postings list, from its bytes `data`."""
    return json.loads(data)


def _prefixed(data: bytes) -> tuple[dict | None, int]:
    if len(data) < PREFIX:
        return None, 0
    length = int(data[:PREFIX])
    if len(data) < length:
        return None, length
    return json.loads(data[PREFIX:length]), length


def series_entry(data: bytes) -> tuple[dict | None, int]:
    """The entry at the start of data and its length; (None, length) when data holds only part of it."""
    obj, length = _prefixed(data)
    if obj is None:
        return None, length
    return {'labels': obj['l'], 'n': obj['n'], 'chunks': obj['c']}, length


def chunk(data: bytes) -> tuple[dict | None, int]:
    """The chunk record at the start of data and its length; (None, length) when data holds part of it."""
    obj, length = _prefixed(data)
    if obj is None:
        return None, length
    return {'labels': obj['l'], 'n': obj['n'], 'ts': obj['t']}, length


def chunk_range(entry: dict, k: int) -> tuple[int, int]:
    """Where the store-gateway reads chunk k of a series entry (`series_refs.go`): up to the next chunk,
    capped at EstimatedMaxChunkSize, or that estimate for the last chunk; per series of the stripe."""
    cap = entry['n'] * EST_MAX_CHUNK
    start = entry['chunks'][k][0]
    if k + 1 < len(entry['chunks']):
        return start, min(entry['chunks'][k + 1][0] - start, cap)
    return start, cap


def read_chunks(data: bytes) -> list:
    """Every stripe in `data`, a whole chunks object, as [labels, n, timestamps], in the order written."""
    if data[:len(SEGMENT_HEADER)] != SEGMENT_HEADER:
        raise ValueError('not a chunks segment')
    out: list = []
    at = len(SEGMENT_HEADER)
    while at < len(data):
        record, length = chunk(data[at:])
        if record is None:
            raise ValueError('truncated chunk record at %d' % at)
        if out and out[-1][0] == record['labels']:
            out[-1][2].extend(record['ts'])
        else:
            out.append([record['labels'], record['n'], list(record['ts'])])
        at += length
    return out
