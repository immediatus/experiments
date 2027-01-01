"""Build the stored facts of Grafana Mimir 3.2.7 that Part 1's extraction reads:

    python3 data/fetch_mimir.py                  clone the pinned tag and write data/mimir_modules.json, mimir_workloads.json,
                                                 mimir_changelog.json
    python3 data/fetch_mimir.py --repo PATH      use an existing checkout (its HEAD must be the pinned commit)
    python3 data/fetch_mimir.py --check          rebuild into a temporary directory and compare with the stored files
    python3 data/fetch_mimir.py --pins           check the role table's citations against the checkout, and that
                                                 each limit's getter is named in the files the table records
    python3 data/fetch_mimir.py --out DIR        write elsewhere

The module graph comes from `pkg/mimir/modules.go` (AGPL-3.0): only module names and dependency edges are stored,
with the file's SHA-256. The workloads come from the rendered jsonnet manifest under `operations/mimir-tests/`
(Apache-2.0, see `operations/LICENSE_APACHE2`): per Deployment and StatefulSet its kind, name, replicas, target
and flags. The census of default changes of Part 2 comes from `CHANGELOG.md` and the per-tenant limits from
`pkg/util/validation/limits.go` (both AGPL-3.0): per census entry only its release, section, pull requests,
the flags it names, the medium kind each flag's prefix gives, and the SHA-256 of its text; and the limit flag
names. Needs `git` when cloning; reproduce.py never calls this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', 'model'), os.path.join(HERE, '..', '..', 'tools')]

from cli import write_text  # noqa: E402
from incidence.changelog import census, flags_named, limit_flags, parse, prefix_medium  # noqa: E402
from incidence.modules import parse_deps, parse_module_names, ruler_deps  # noqa: E402
from incidence.workloads import EVAL_LOCAL, WRITES_LOCAL, WRITES_REMOTE, parse_manifest  # noqa: E402
from pins import check_pins, file_sha256, files_naming  # noqa: E402

REPO_URL = 'https://github.com/grafana/mimir.git'
TAG = 'mimir-3.2.7'
COMMIT = '8ee7c07863ad0692dea3cc149d2a0d2279e5a330'
MODULES = 'pkg/mimir/modules.go'
CHANGELOG = 'CHANGELOG.md'
LIMITS = 'pkg/util/validation/limits.go'
MANIFEST = 'operations/mimir-tests/test-ingest-storage-migration-step-final-generated.yaml'
CONDITIONS = (EVAL_LOCAL, WRITES_LOCAL, WRITES_REMOTE)


def head(repo: str) -> str:
    return subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'], check=True, capture_output=True,
                          text=True).stdout.strip()


def clone(dest: str) -> str:
    subprocess.run(['git', 'clone', '--quiet', '--depth', '1', '--branch', TAG, REPO_URL, dest], check=True)
    return dest


def build(repo: str) -> dict[str, dict]:
    """The stored files' contents, derived from a checkout at the pinned commit."""
    if head(repo) != COMMIT:
        raise SystemExit(f'{repo}: HEAD {head(repo)} is not {TAG} ({COMMIT})')
    with open(os.path.join(repo, MODULES), encoding='utf-8') as f:
        go = f.read()
    variants = {}
    for bits in range(2 ** len(CONDITIONS)):
        cond = {c: bool(bits >> i & 1) for i, c in enumerate(CONDITIONS)}
        key = ','.join('1' if cond[c] else '0' for c in CONDITIONS)
        variants[key] = ruler_deps(go, cond)
    modules = {'tag': TAG, 'commit': COMMIT, 'source': MODULES, 'sha256': file_sha256(repo, MODULES),
               'names': parse_module_names(go), 'deps': parse_deps(go),
               'ruler_conditions': list(CONDITIONS), 'ruler_deps': variants}
    with open(os.path.join(repo, MANIFEST), encoding='utf-8') as f:
        workloads = {'tag': TAG, 'commit': COMMIT, 'source': MANIFEST, 'sha256': file_sha256(repo, MANIFEST),
                     'workloads': parse_manifest(f.read())}
    return {'mimir_modules.json': modules, 'mimir_workloads.json': workloads,
            'mimir_changelog.json': changelog_facts(repo)}


def changelog_facts(repo: str) -> dict:
    """The census population of default changes of Part 2, as facts, with the limit flags the prefix rule uses."""
    with open(os.path.join(repo, LIMITS), encoding='utf-8') as f:
        limits = limit_flags(f.read())
    with open(os.path.join(repo, CHANGELOG), encoding='utf-8') as f:
        population = census(parse(f.read()), upto=TAG.split('-')[1])
    entries, seen = [], {}
    for e in population:
        key = (e['release'], e['section'])
        seen[key] = seen.get(key, 0) + 1
        flags = list(dict.fromkeys(flags_named(e['text'])))
        entries.append({'id': f"{e['release']}/{'M' if e['section'] == 'Grafana Mimir' else 'J'}/{seen[key]}",
                        'release': e['release'], 'section': e['section'], 'prs': e['prs'], 'flags': flags,
                        'prefix_media': sorted({m for m in (prefix_medium(x, limits) for x in flags) if m}),
                        'text_sha256': hashlib.sha256(e['text'].encode('utf-8')).hexdigest()})
    return {'tag': TAG, 'commit': COMMIT, 'sources': {CHANGELOG: file_sha256(repo, CHANGELOG),
                                                      LIMITS: file_sha256(repo, LIMITS)},
            'limit_flags': sorted(limits), 'entries': entries}


def dump(obj: dict) -> str:
    return json.dumps(obj, indent=1, sort_keys=True) + '\n'


def stale(files: dict[str, dict]) -> list[str]:
    """The names, of the files a rebuild produced, whose stored copy in data/ differs from that rebuild."""
    bad = []
    for name, obj in files.items():
        with open(os.path.join(HERE, name), encoding='utf-8') as f:
            if f.read() != dump(obj):
                bad.append(name)
    return bad


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--repo')
    ap.add_argument('--out', default=HERE)
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--pins', action='store_true')
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        repo = a.repo or clone(os.path.join(tmp, 'mimir'))
        if a.pins:
            with open(os.path.join(HERE, 'mimir_roles.json'), encoding='utf-8') as f:
                roles = json.load(f)
            failures = check_pins(repo, roles['pins'], roles['file_sha256'])
            for r in roles.get('limit_readers', []):
                getter = r['cite'][0]['token'].rsplit('.', 1)[-1]
                found = files_naming(repo, getter)
                if found != r['named_in']:
                    failures.append(f'{getter}: named in {found}, the role table records {r["named_in"]}')
            print('\n'.join(failures) or f'{len(roles["pins"])} pins hold at {TAG}')
            return 1 if failures else 0
        files = build(repo)
        if a.check:
            bad = stale(files)
            print('\n'.join(f'{n}: differs from a rebuild' for n in bad) or 'stored files match a rebuild')
            return 1 if bad else 0
        for name, obj in files.items():
            print('wrote', write_text(os.path.join(a.out, name), dump(obj)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
