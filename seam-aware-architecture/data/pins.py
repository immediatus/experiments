"""Check that cited source locations still say what the series says they say.

A pin is a file path relative to a checkout, a 1-based line and a token that must occur in that line. The stored
SHA-256 of every cited file is compared first, so a changed file is reported as changed before any token is read.
"""
from __future__ import annotations

import hashlib
import os


def file_sha256(repo: str, path: str) -> str:
    """The SHA-256 of a file of the checkout, hex."""
    with open(os.path.join(repo, path), 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def check_pins(repo: str, pins: list[dict], file_hashes: dict[str, str]) -> list[str]:
    """One message per failure: a changed or missing file, a line past the end, or a token not on its line."""
    failures = []
    changed = set()
    for path in sorted({p['path'] for p in pins}):
        full = os.path.join(repo, path)
        if not os.path.exists(full):
            failures.append(f'{path}: missing from the checkout')
            changed.add(path)
            continue
        want = file_hashes.get(path)
        got = file_sha256(repo, path)
        if want != got:
            failures.append(f'{path}: sha256 {got} differs from the stored {want}')
            changed.add(path)
    for pin in pins:
        path, line, token = pin['path'], pin['line'], pin['token']
        if path in changed:
            continue
        with open(os.path.join(repo, path), encoding='utf-8') as f:
            lines = f.read().split('\n')
        if not 1 <= line <= len(lines):
            failures.append(f'{path}:{line}: past the end of a {len(lines)}-line file')
        elif token not in lines[line - 1]:
            failures.append(f'{path}:{line}: token {token!r} not on the line')
    return failures


def files_naming(repo: str, token: str) -> list[str]:
    """Every Go file under pkg/ of the checkout, tests excluded, whose text contains the token, sorted."""
    out = []
    for root, _, names in os.walk(os.path.join(repo, 'pkg')):
        for n in names:
            if n.endswith('.go') and not n.endswith('_test.go'):
                full = os.path.join(root, n)
                with open(full, encoding='utf-8', errors='replace') as f:
                    if token in f.read():
                        out.append(os.path.relpath(full, repo).replace(os.sep, '/'))
    return sorted(out)
