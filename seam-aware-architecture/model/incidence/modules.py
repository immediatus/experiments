"""The module graph of Mimir's single binary, read from the source of `pkg/mimir/modules.go`.

Each target (`-target=querier`) runs its module and every module that module depends on. The dependency map is a
Go map literal; the ruler's entry is a variable whose contents depend on whether rules are evaluated remotely.

Shared parameters:
- `go_src`: the Go source of Mimir's modules.go at the pin
"""
from __future__ import annotations

import re

_NAME = re.compile(r'^\s*([A-Z][A-Za-z0-9]*)\s+string\s*=\s*"([a-z0-9-]+)"', re.M)
_ENTRY = re.compile(r'^\s*([A-Z][A-Za-z0-9]*)\s*:\s*\{([^}]*)\}\s*,', re.M)
_IDENT = re.compile(r'[A-Z][A-Za-z0-9]*')


def parse_module_names(go_src: str) -> dict[str, str]:
    """Go identifier to module name, for every `X string = "x"` constant except the `All` target."""
    return {ident: name for ident, name in _NAME.findall(go_src) if ident != 'All'}


def _block(go_src: str, start: str) -> str:
    i = go_src.index(start)
    depth, j = 0, go_src.index('{', i)
    for k in range(j, len(go_src)):
        if go_src[k] == '{':
            depth += 1
        elif go_src[k] == '}':
            depth -= 1
            if depth == 0:
                return go_src[j + 1:k]
    raise ValueError(f'unterminated block after {start!r}')


def parse_deps(go_src: str) -> dict[str, list[str]]:
    """The static dependency map, by module name. `All` and entries that are variables (the ruler's) are skipped."""
    names = parse_module_names(go_src)
    body = _block(go_src, 'deps := map[string][]string{')
    deps = {}
    for ident, items in _ENTRY.findall(body):
        if ident == 'All':
            continue
        deps[names[ident]] = [names[d] for d in _IDENT.findall(items)]
    return deps


def ruler_deps(go_src: str, conditions: dict[str, bool]) -> list[str]:
    """The ruler's dependencies. Each `if <condition> { addRulerDep(...) }` block adds its modules when the caller
    says its condition holds. A condition the caller does not decide is a KeyError, so a new one cannot pass unseen.
    `conditions` decides each condition by name."""
    names = parse_module_names(go_src)
    base = re.search(r'rulerDeps := \[\]string\{([^}]*)\}', go_src).group(1)
    out = [names[d] for d in _IDENT.findall(base)]
    start = go_src.index('rulerDeps := ')
    end = go_src.index('deps := map[string][]string{', start)
    for cond, body in re.findall(r'\n\tif (.+?) \{\n((?:\t\t.*\n)+?)\t\}', go_src[start:end]):
        added = re.findall(r'addRulerDep\(([A-Za-z0-9]+)\)', body)
        if not added:
            continue
        if conditions[cond]:
            for ident in added:
                if names[ident] not in out:
                    out.append(names[ident])
    return out


def closure(deps: dict[str, list[str]], target: str) -> set[str]:
    """The `target` and every module it depends on in `deps`, transitively."""
    seen, stack = set(), [target]
    while stack:
        mod = stack.pop()
        if mod in seen:
            continue
        seen.add(mod)
        stack.extend(deps.get(mod, []))
    return seen


GROUPS = ('backend', 'read', 'write')


def parse_groups(go_src: str) -> dict[str, list[str]]:
    """The read-write deployment mode's three targets (Mimir up to 2.17) and the targets each one runs. A source
    without them, such as 3.x, is a KeyError."""
    deps = parse_deps(go_src)
    return {g: deps[g] for g in GROUPS}
