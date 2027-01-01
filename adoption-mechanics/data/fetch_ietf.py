"""Build the stored record of IESG ballots from the IETF Datatracker's public API:

    python3 data/fetch_ietf.py              -> data/ietf_iesg_ballots.json
    python3 data/fetch_ietf.py --check      refetch and compare the ballots up to 2024 with the stored ones
    python3 data/fetch_ietf.py --out PATH   write elsewhere, for example to rerun the sections on it

The Datatracker keeps changing as ballots are opened and positions move, so --check compares the ballots created up
to 2024, the years the sections use, as multisets of stored rows, and reports how many agree.

The Internet Engineering Steering Group (IESG) reviews every Internet-Draft before it is approved for publication.
Each Area Director records a ballot position; a DISCUSS blocks the document until the director who holds it is
satisfied, and the IESG has no position that rejects a document outright. The Datatracker records every position
change with its time. The IETF states that it "operates in an open and transparent fashion" and that
contributions and statements "will be made public" (IETF/IRTF/IAB Privacy Statement), and it points readers to
the Datatracker API for programmatic access (ietf.org/about/open-records).

For every "Approve" ballot on a draft (ballot type 4) this script stores one row: the year the ballot was created;
the number of distinct directors who held a DISCUSS on it; for each DISCUSS, the days until the director moved to
Yes, No Objection, Abstain or Recuse (cleared), how many of those cleared by Abstain (which drops the block but,
at the IESG, often keeps the disagreement), and the number that ended in No Record instead (left, as when a
director's term ends) or were still held when the record ends (open); whether the document was approved by the
IESG before any later ballot on it, and the days from the ballot to that approval. It stores no person, no
document name and no comment text. reproduce.py never calls this script; it reads the stored file.

The script pages through three API resources with a pause between requests and a generic user agent.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', '..', 'tools')]

from cli import options, write_text

BASE = 'https://datatracker.ietf.org'
OUT = os.path.join(HERE, 'ietf_iesg_ballots.json')
CLEARED = ('yes', 'noobj', 'abstain', 'recuse')
APPROVE_DRAFT = '/api/v1/doc/ballottype/4/'


def _get(url: str) -> dict:
    """One API page as JSON, retried with a growing pause."""
    req = urllib.request.Request(url, headers={'User-Agent': 'research-fetch/1.0', 'Accept': 'application/json'})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except OSError:
            time.sleep(5 * (attempt + 1))
    raise RuntimeError('could not read %s' % url)


def pull(path: str, fields: tuple[str, ...]) -> list[dict]:
    """Every object of one API resource, keeping only `fields`, following the pages."""
    url, rows = BASE + path, []
    while url:
        page = _get(url)
        rows += [{k: o.get(k) for k in fields} for o in page['objects']]
        nxt = page['meta'].get('next')
        url = BASE + nxt if nxt else None
        time.sleep(0.3)
    return rows


def _days(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() / 86400.0


def _tail(uri: str) -> str:
    return uri.rstrip('/').split('/')[-1]


def ballot_rows(ballots: list[dict], approvals: list[dict], positions: list[dict]) -> list[dict]:
    """The stored rows from the three resources, one per Approve ballot on a draft, sorted by creation time.
    ballots: ballot events (id, ballot_type, doc, time, type); approvals: iesg_approved events (doc, time);
    positions: position changes (ballot, balloter, pos, time). Times are reported in days, to two decimals."""
    created = sorted((b for b in ballots if b['ballot_type'] == APPROVE_DRAFT and b['type'] == 'created_ballot'),
                     key=lambda b: (b['time'], b['id']))
    by_doc = defaultdict(list)
    for b in created:
        by_doc[b['doc']].append(_days(b['time']))
    approved = defaultdict(list)
    for a in approvals:
        approved[a['doc']].append(_days(a['time']))
    changes = defaultdict(list)
    for p in positions:
        if p['ballot']:
            changes[_tail(p['ballot'])].append((_days(p['time']), _tail(p['balloter']), _tail(p['pos'])))
    rows = []
    for b in created:
        t0 = _days(b['time'])
        later = [t for t in by_doc[b['doc']] if t > t0]
        until = min(later) if later else float('inf')
        hits = [t for t in approved[b['doc']] if t0 <= t < until]
        held, cleared, left, abstained = {}, [], 0, 0
        for t, who, pos in sorted(changes.get(str(b['id']), [])):
            if pos == 'discuss':
                held.setdefault(who, t)
            elif who in held:
                start = held.pop(who)
                if pos in CLEARED:
                    cleared.append(round(t - start, 2))
                    abstained += pos == 'abstain'
                else:
                    left += 1
        objectors = {who for _, who, pos in changes.get(str(b['id']), []) if pos == 'discuss'}
        rows.append({'year': int(b['time'][:4]), 'objections': len(objectors), 'approved': bool(hits),
                     'days_to_approval': round(min(hits) - t0, 2) if hits else None,
                     'cleared': sorted(cleared), 'abstained': abstained, 'left': left, 'open': len(held)})
    return rows


def compare_rows(stored: list[dict], fresh: list[dict], last_year: int) -> tuple[int, int, int]:
    """Compare two lists of rows created up to `last_year`, as multisets: returns (rows in both, rows only in the
    stored list, rows only in the fresh one)."""
    def bag(rows):
        out: dict[str, int] = defaultdict(int)
        for r in rows:
            if r['year'] <= last_year:
                out[json.dumps(r, sort_keys=True)] += 1
        return out
    a, b = bag(stored), bag(fresh)
    both = sum(min(n, b.get(k, 0)) for k, n in a.items())  # integer sum
    return both, sum(a.values()) - both, sum(b.values()) - both  # integer sum


def main(argv: list[str]) -> int:
    """Fetch the three resources and write the stored record; --out PATH writes elsewhere, and --check compares the
    ballots up to 2024 with the stored record instead of writing it. Returns the exit status: 1 when --check finds a
    difference."""
    opts = options(argv, __doc__, flags=('--check',), values=('--out',))
    ballots = pull('/api/v1/doc/ballotdocevent/?format=json&limit=1000', ('id', 'ballot_type', 'doc', 'time', 'type'))
    approvals = pull('/api/v1/doc/docevent/?format=json&limit=1000&type=iesg_approved', ('doc', 'time'))
    positions = pull('/api/v1/doc/ballotpositiondocevent/?format=json&limit=1000', ('ballot', 'balloter', 'pos', 'time'))
    record = {'source': 'IETF Datatracker API (datatracker.ietf.org/api/v1), resources doc/ballotdocevent, '
                        'doc/docevent (type iesg_approved) and doc/ballotpositiondocevent',
              'terms': 'IETF records are public by policy (IETF/IRTF/IAB Privacy Statement; ietf.org/about/open-records); '
                       'derived facts only: no person, no document name, no comment text',
              'retrieved': datetime.now(timezone.utc).strftime('%Y-%m-%d'),
              'rows': ballot_rows(ballots, approvals, positions)}
    if opts['--check']:
        with open(OUT, encoding='utf-8') as f:
            both, gone, new = compare_rows(json.load(f)['rows'], record['rows'], 2024)
        print('ballots up to 2024: %d agree, %d only in the stored record, %d only in the refetch' % (both, gone, new))
        return 0 if gone == new == 0 else 1
    out = opts['--out'] or OUT
    write_text(out, json.dumps(record, separators=(',', ':'), sort_keys=True))
    print('wrote %s: %d ballots' % (out, len(record['rows'])))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
