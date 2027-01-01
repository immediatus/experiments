"""What a run did, kept by the world and never by a node.

`calls` is the ground truth of who called which method on whom: the incidence the instruments must
recover without reading it. `spans` and `metrics` are what an instrumented production system would
export; instruments may read those. `digest` folds all three, plus the run's errors, final clock and
number of events run, into one hash, so a test can assert that two runs were identical event for event.
`keys` logs, beside each call whose payload names a `key`, that key: it lets an extraction tell two media
held by one server apart (two rings in one KV store). It is derived from the calls' payloads and kept out of
the digest, so adding it changed no run's hash.
`touches` is the tap: the set of (node, medium, role) the media modules report for what no call shows, a ring key
read or written in a node's memberlist state and the runtime-config file reread. It is ground truth like `calls`,
kept out of the digest for the same reason, and a set, so a long run's memory does not grow with it.
Memory addresses in error messages are masked: they differ between processes, not between runs.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

_ADDRESS = re.compile(r'0x[0-9a-fA-F]+')


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[float, str, str, str]] = []
        self.spans: list[dict[str, Any]] = []
        self.metrics: list[tuple[float, str, str, dict[str, Any], float]] = []
        self.keys: list[tuple[float, str, str, str, str]] = []
        self.touches: set[tuple[str, str, str]] = set()
        # spans, metrics and keys are kept only with detail on; calls and touches always (a warm-up that needs only
        # who touched what turns it off). Turning it off changes nothing about the run: span ids still advance.
        self.detail = True
        # with detail on, a span that starts and a metric stamped before `since` (both on the node's wall clock) is
        # not kept: exactly what a reader that filters on that wall time would drop, so a long warm-up costs no memory
        self.since: float | None = None

    def keeps(self, wall: float) -> bool:
        """Whether a span starting, or a metric stamped, at the wall time `wall` is kept."""
        return self.detail and (self.since is None or wall >= self.since)

    def touch(self, node: str, medium: str, role: str) -> None:
        """Note that `node` touched `medium` as `role` ('read' or 'write')."""
        self.touches.add((node, medium, role))

    def note_key(self, now: float, src: str, target: str, method: str, body: Any) -> None:
        """Log (now, src, target, method, key) when the call's JSON body is an object with a string `key`."""
        if self.detail and isinstance(body, dict) and isinstance(body.get('key'), str):
            self.keys.append((now, src, target, method, body['key']))

    def digest(self, errors: list[tuple[str, BaseException]], now: float = 0.0, events: int = 0) -> str:
        h = hashlib.sha256()
        masked = [(name, type(e).__name__, _ADDRESS.sub('0x?', str(e))) for name, e in errors]
        for kind, rows in (('call', self.calls), ('span', self.spans), ('metric', self.metrics),
                           ('error', masked), ('clock', [[now, events]])):
            for row in rows:
                h.update(json.dumps([kind, row], sort_keys=True, separators=(',', ':')).encode('utf-8'))
                h.update(b'\n')
        return h.hexdigest()
