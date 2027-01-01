"""Build the stored grouping of Mimir's read-write deployment mode, which Part 1 uses as a coarser drawing:

    python3 data/fetch_readwrite.py               download the pinned file and write data/mimir_readwrite.json
    python3 data/fetch_readwrite.py --file PATH   use a copy already downloaded (its SHA-256 must be the pinned one)
    python3 data/fetch_readwrite.py --check       rebuild and compare with the stored file

Mimir grouped its targets into three processes, read, write and backend, in its read-write mode. Its support in the Jsonnet
and the monitoring mixin was removed in 2.17.0 and the targets in 3.0.0, so the grouping is read from `pkg/mimir/modules.go` at
mimir-2.17.0 (AGPL-3.0): only the three group names, the targets each runs and the file's SHA-256 are stored.
Needs network access unless --file is given; reproduce.py never calls this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'model'), os.path.join(HERE, '..', '..', 'tools')]

from cli import write_text  # noqa: E402
from incidence.modules import parse_groups  # noqa: E402

TAG = 'mimir-2.17.0'
COMMIT = 'e150acbc8f6061b1995bff5105f786843c6a5277'
SOURCE = 'pkg/mimir/modules.go'
SHA256 = '2254fbe1233af815e9379323c7195613a1767d70fa336405a4f30ca850f85f0a'
URL = f'https://raw.githubusercontent.com/grafana/mimir/{COMMIT}/{SOURCE}'
NAME = 'mimir_readwrite.json'


def read_source(file: str | None) -> bytes:
    if file:
        with open(file, 'rb') as f:
            blob = f.read()
    else:
        req = urllib.request.Request(URL, headers={'User-Agent': 'research-client'})
        with urllib.request.urlopen(req, timeout=60) as r:
            blob = r.read()
    got = hashlib.sha256(blob).hexdigest()
    if got != SHA256:
        raise SystemExit(f'{SOURCE} at {TAG}: SHA-256 {got} is not the pinned {SHA256}')
    return blob


def build(blob: bytes) -> dict:
    return {'tag': TAG, 'commit': COMMIT, 'source': SOURCE, 'sha256': SHA256,
            'groups': parse_groups(blob.decode('utf-8'))}


def dump(obj: dict) -> str:
    return json.dumps(obj, indent=1, sort_keys=True) + '\n'


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--file')
    ap.add_argument('--out', default=HERE)
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    text = dump(build(read_source(a.file)))
    if a.check:
        with open(os.path.join(HERE, NAME), encoding='utf-8') as f:
            same = f.read() == text
        print('stored file matches a rebuild' if same else f'{NAME}: differs from a rebuild')
        return 0 if same else 1
    print('wrote', write_text(os.path.join(a.out, NAME), text))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
