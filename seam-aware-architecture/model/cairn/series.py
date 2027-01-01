"""Series identity and the write protocol shared by writers, distributors and ingesters.

- `series_token` is Mimir's `mimirpb.ShardByAllLabelAdapters`, which the distributor's `tokenForLabels`
  calls: 32-bit FNV-1 (multiply by the prime, then xor the byte) over the tenant ID, then each label name
  and value in the order given, with no separators. Prometheus sorts labels by name, so writers send them
  sorted.
- A write request is `{'tenant': str, 'series': [{'labels': [[name, value], ...], 'n': int, 't': int}]}`.
  An entry stands for `n` series that share one label set and one token, each with one sample at `t`
  milliseconds (series as label sets with counts). A stripe of `n` series lands on
  one replica set, so per-ingester spread gets lumpier as stripes get fewer; the stripe count is stated
  with every run. FNV-1 xors the last byte in last, so label sets that differ only at their end get
  neighbouring tokens: writers vary a label in the middle, as real targets do (see `workload`).
- `HttpError` carries an HTTP status across RPC: its message is the status code, so a caller reads the
  status from the remote error's text ("HttpError: 429").
"""
from __future__ import annotations

OFFSET32 = 2166136261
PRIME32 = 16777619


def _add(h: int, s: str) -> int:
    for b in s.encode():
        h = (h * PRIME32) & 0xFFFFFFFF
        h ^= b
    return h


def series_token(tenant: str, labels: list) -> int:
    """The series' token on the ring: Mimir's ShardByAllLabelAdapters, 32-bit FNV-1 over `tenant`, then each name and
    value of `labels` (see the module docstring)."""
    h = _add(OFFSET32, tenant)
    for name, value in labels:
        h = _add(_add(h, name), value)
    return h


class HttpError(Exception):
    def __init__(self, status: int, detail: str = ''):
        super().__init__(str(status) if not detail else '%d %s' % (status, detail))
        self.status = status


def http_status(err: Exception) -> int | None:
    """The status a remote HttpError carried, read from the text of `err`, an RpcError, or None."""
    name, _, msg = str(err).partition(': ')
    if name != 'HttpError':
        return None
    head = msg.split(' ', 1)[0]
    return int(head) if head.isdigit() else None
