"""Build the stored record of Rust RFCs from GitHub's public API:

    python3 data/fetch_rust_rfcs.py              -> data/rust_rfcs.json
    python3 data/fetch_rust_rfcs.py --check      refetch and compare the proposals opened up to 2024 with the stored ones
    python3 data/fetch_rust_rfcs.py --out PATH   write elsewhere, for example to rerun the sections on it

The Rust project decides changes to its language, libraries and tools through Requests for Comments, each a pull
request to github.com/rust-lang/rfcs that the responsible teams review in public. A proposal is accepted when the
pull request is merged. A team records a decision by a final comment period, whose labels stay on the pull request
after it ends (the close disposition label does not, the merge one does), by the older label closed, or by the label
postponed. A proposal closed unmerged after such a decision was rejected, or postponed; one closed unmerged after a
decision to merge is set apart (fate other), as merged elsewhere or superseded. A proposal closed with no recorded
decision was withdrawn, superseded or abandoned: it died without a recorded no. The T- labels name the teams the proposal was routed to.

For each pull request that is a proposal (not labelled not-rfc or april-1st) this script stores one row: the year
it was opened, the number of teams it was routed to, its number of comments, its fate (accepted, rejected,
postponed, died, open, other) and the days from opening to closing. It stores no number, title, text or person.
reproduce.py never calls this script; it reads the stored file.

The script pages through the repository's issues with a pause between requests and a generic user agent; the
unauthenticated limit of 60 requests an hour covers the whole repository.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', '..', 'tools')]

from cli import options, write_text

OUT = os.path.join(HERE, 'rust_rfcs.json')
FIRST = 'https://api.github.com/repos/rust-lang/rfcs/issues?state=all&per_page=100&direction=asc'
SKIP = ('not-rfc', 'april-1st')
POSTPONED = {'postponed', 'disposition-postpone'}
DECIDED = {'final-comment-period', 'finished-final-comment-period', 'disposition-close', 'closed'}


def _days(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() / 86400.0


def rfc_rows(issues: list[dict]) -> list[dict]:
    """The stored rows from the repository's issues: one per pull request that is a proposal, in the order given."""
    rows = []
    for i in issues:
        labels = {lab['name'] for lab in i.get('labels') or []}
        if 'pull_request' not in i or labels & set(SKIP):
            continue
        merged = bool((i['pull_request'] or {}).get('merged_at'))
        if merged:
            fate = 'accepted'
        elif i['state'] == 'open':
            fate = 'open'
        elif labels & POSTPONED:
            fate = 'postponed'
        elif 'disposition-merge' in labels:
            fate = 'other'
        elif labels & DECIDED:
            fate = 'rejected'
        else:
            fate = 'died'
        days = round(_days(i['closed_at']) - _days(i['created_at']), 2) if i.get('closed_at') else None
        rows.append({'year': int(i['created_at'][:4]), 'teams': sum(1 for n in labels if n.startswith('T-')),
                     'comments': i.get('comments', 0), 'fate': fate, 'days': days})
    return rows


def _get(url: str) -> tuple[list, str | None]:
    req = urllib.request.Request(url, headers={'User-Agent': 'research-fetch/1.0', 'Accept': 'application/vnd.github+json'})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                link = r.headers.get('Link') or ''
                m = re.search(r'<([^>]+)>;\s*rel="next"', link)
                return json.load(r), (m.group(1) if m else None)
        except OSError:
            time.sleep(10 * (attempt + 1))
    raise RuntimeError('could not read %s' % url)


def pull() -> list[dict]:
    """Every issue and pull request of the repository, oldest first, following the pages."""
    url, out = FIRST, []
    while url:
        page, url = _get(url)
        out += page
        time.sleep(1.0)
    return out


def compare_rows(stored: list[dict], fresh: list[dict], last_year: int) -> tuple[int, int, int]:
    """Compare two lists of rows opened up to `last_year`, as multisets: (in both, only stored, only fresh)."""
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
    """Fetch the repository and write the stored record; --out PATH writes elsewhere, and --check compares the
    proposals opened up to 2024 with the stored record. Returns 1 when --check finds a difference."""
    opts = options(argv, __doc__, flags=('--check',), values=('--out',))
    record = {'source': 'GitHub REST API, issues of github.com/rust-lang/rfcs (state all), pull requests only',
              'terms': 'public repository; derived facts only: no number, title, text or person',
              'retrieved': datetime.now(timezone.utc).strftime('%Y-%m-%d'), 'rows': rfc_rows(pull())}
    if opts['--check']:
        with open(OUT, encoding='utf-8') as f:
            both, gone, new = compare_rows(json.load(f)['rows'], record['rows'], 2024)
        print('proposals up to 2024: %d agree, %d only in the stored record, %d only in the refetch' % (both, gone, new))
        return 0 if gone == new == 0 else 1
    out = opts['--out'] or OUT
    write_text(out, json.dumps(record, separators=(',', ':'), sort_keys=True))
    print('wrote %s: %d proposals' % (out, len(record['rows'])))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
