"""Mimir's CHANGELOG as data for the census of default changes (Part 2).

The census population: top-level `[CHANGE]` entries of released versions up to the pin, in the sections
for the binary ("Grafana Mimir") and its deployment ("Jsonnet"), whose text mentions a default. Tools,
the mixin, the documentation and the test programs are outside the request path and are left out.

`prefix_medium` is the mechanical half of the classification: it maps a flag to the kind of medium whose
inside the flag sets, by the flag's prefix, using the media kinds of Part 1's role table. A per-tenant limit
cannot be told by its prefix, so the caller passes the flags registered by Mimir's limits.

Shared parameters:
- `facts`: the census facts read mechanically from the CHANGELOG (data/mimir_changelog.json): per entry its id,
  release, section, flags and prefix media
- `review`: the hand reading of each entry (data/mimir_defaults_review.json), by entry id: the medium it sets,
  whether the drawing changed, and the rollout order and cross-component condition it states
"""
from __future__ import annotations

import re

from incidence.intervals import kappa

SECTIONS = ('Grafana Mimir', 'Jsonnet')
_RELEASE = re.compile(r'^## (\S+)')
_SECTION = re.compile(r'^### (.+?)\s*$')
_ENTRY = re.compile(r'^\* \[([A-Z]+)\]')
_PR = re.compile(r'#(\d+)\b')
_FLAG = re.compile(r'`(-[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+)')
_RING = re.compile(r'(^-|\.)[a-z-]*ring\.')
_CACHE = re.compile(r'(^-|\.)[a-z-]*cache\.|\.memcached\.|\.redis\.')


def _version(release: str) -> tuple[int, ...] | None:
    return tuple(int(x) for x in release.split('.')) if re.fullmatch(r'\d+\.\d+\.\d+', release) else None


def parse(text: str) -> list[dict]:
    """Every top-level bullet with its release, section, tag, joined text and pull requests."""
    entries: list[dict] = []
    release = section = None
    current = None
    for line in text.splitlines():
        if m := _RELEASE.match(line):
            release, section, current = m.group(1), None, None
        elif m := _SECTION.match(line):
            section, current = m.group(1), None
        elif m := _ENTRY.match(line):
            current = {'release': release, 'section': section, 'tag': m.group(1), 'text': line[2:].strip()}
            entries.append(current)
        elif current is not None and line.startswith(' ') and line.strip():
            current['text'] += ' ' + line.strip()
        elif not line.strip():
            current = None
    for e in entries:
        e['prs'] = [int(n) for n in _PR.findall(e['text'])]
    return entries


def census(entries: list[dict], upto: str) -> list[dict]:
    """The census population of `entries`, the parsed CHANGELOG, up to the release `upto`, in CHANGELOG order."""
    pin = _version(upto)
    return [e for e in entries
            if e['tag'] == 'CHANGE' and e['section'] in SECTIONS and _version(e['release'] or '') is not None
            and _version(e['release']) <= pin and re.search('default', e['text'], re.I)]


def flags_named(text: str) -> list[str]:
    """The flags the entry `text` names in backquotes, without values, in order."""
    return _FLAG.findall(text)


def prefix_medium(flag: str, limit_flags: frozenset[str]) -> str | None:
    """The kind of medium whose inside `flag` sets, by its prefix, a per-tenant limit being one of `limit_flags`;
    None for a component's own setting."""
    if flag in limit_flags or flag.startswith('-runtime-config.'):
        return 'overrides'
    if _CACHE.search(flag):
        return 'cache'
    if flag.startswith('-memberlist.'):
        return 'gossip'
    if _RING.search(flag):
        return 'ring'
    if flag.startswith('-ingest-storage.'):
        return 'topic'
    if flag.startswith('-query-scheduler.'):
        return 'queue'
    if flag.startswith('-blocks-storage.tsdb.'):
        return 'bucket' if flag.startswith('-blocks-storage.tsdb.ship-') else None
    if flag.startswith(('-blocks-storage.', '-compactor.', '-common.storage.', '-store-gateway.')):
        return 'bucket'
    return None


_CONST = re.compile(r'\b([A-Z]\w*)\s*=\s*"([a-z0-9][a-z0-9.-]*)"')
_LIMIT_VAR = re.compile(r'\bf\.\w*Var\(&l\.\w+,\s*(?:"([^"]+)"|([A-Z]\w*))')


def limit_flags(go: str) -> frozenset[str]:
    """The flags registered on the per-tenant limits struct (`&l.`) in the Go source `go`, with named constants
    resolved."""
    consts = dict(_CONST.findall(go))
    names = {literal or consts.get(ident, '') for literal, ident in _LIMIT_VAR.findall(go)}
    return frozenset('-' + n for n in names if n)


MEDIA = ('ring', 'bucket', 'cache', 'queue', 'topic', 'gossip', 'kv', 'overrides', 'substrate')
OTHER = ('interface', 'component', 'tooling')


def tally(facts: dict, review: dict) -> dict:
    """The census counts: entries setting a shared medium's inside, with the drawing unchanged or changed;
    stated rollout orders and cross-component conditions, overall, on media and on media with the drawing unchanged;
    per medium; per release (entries, media)."""
    rows = [(e, review['entries'][e['id']]) for e in facts['entries']]
    media = [(e, r) for e, r in rows if r['medium'] in MEDIA]
    by_release: dict[str, tuple[int, int]] = {}
    for e, r in rows:
        n, m = by_release.get(e['release'], (0, 0))
        by_release[e['release']] = (n + 1, m + (r['medium'] in MEDIA))
    by_medium: dict[str, int] = {}
    for _, r in media:
        by_medium[r['medium']] = by_medium.get(r['medium'], 0) + 1
    return {'entries': len(rows), 'media': len(media),
            'inside_b_fixed': sum(not r['b_change'] for _, r in media),  # integer sum
            'b_changed': sum(bool(r['b_change']) for _, r in media),  # integer sum
            'order': sum(bool(r['order']) for _, r in rows), 'cond': sum(bool(r['cond']) for _, r in rows),  # integer sum
            'cond_media': sum(bool(r['cond']) for _, r in media),  # integer sum
            'cond_inherited': sum(bool(r['cond']) and not r['b_change'] for _, r in media),  # integer sum
            'by_medium': dict(sorted(by_medium.items())), 'by_release': by_release,
            'by_other': {k: sum(r['medium'] == k for _, r in rows) for k in OTHER}}


def flag_pairs(facts: dict, review: dict) -> list[tuple[bool, bool]]:
    """Per entry that names a flag: (does the prefix rule call it a medium, does the reading)."""
    return [(bool(e['prefix_media']), review['entries'][e['id']]['medium'] in MEDIA)
            for e in facts['entries'] if e['flags']]


def agreement(facts: dict, review: dict) -> dict:
    """The prefix rule against the reading, on entries that name a flag: does the entry set a medium (observed
    agreement and Cohen's kappa), and, where both say yes, is the read medium among the prefix's."""
    pairs = flag_pairs(facts, review)
    both = [(review['entries'][e['id']]['medium'], e['prefix_media']) for e in facts['entries']
            if e['flags'] and e['prefix_media'] and review['entries'][e['id']]['medium'] in MEDIA]
    return {'n': len(pairs), 'observed': sum(a == b for a, b in pairs) / len(pairs), 'kappa': kappa(pairs),
            'kind_agree': (sum(m in pm for m, pm in both), len(both))}
