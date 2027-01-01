"""Lint the repository: ruff with the rules of pyproject.toml when it is installed, otherwise a fallback.

    python3 tools/lint.py [path ...]     # the repository root when no path is given

The fallback needs only the standard library and checks the rules most likely to rot in research code: an
imported name that is never used (ruff's F401), a name imported from another module that the module keeps
private by a leading underscore (PLC2701), an import inside a function (PLC0415), a text-mode open(), io.open() or
Path(...).open(), read_text() or write_text() without an explicit encoding (PLW1514), and an open() whose file no
with statement closes (SIM115). An import on a line marked ``# noqa`` or ``# noqa: ...`` with F401 among its codes
re-exports on purpose and is skipped. Float sums and the docstrings of model functions are the conventions check's
(tools/conventions.py).
Prints one line per problem and exits 1 on any, 2 for a path that does not exist.
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys

import cli

SKIP = {'.git', '__pycache__', '.venv', 'venv', '.ruff_cache', 'PGenerated', 'PCheckerOutput'}
NOQA = re.compile(r'#\s*noqa\b(?::\s*(?P<codes>[A-Z]+[0-9]+(?:[\s,]+[A-Z]+[0-9]+)*))?')
PATH_TEXT = {'open', 'read_text', 'write_text'}  # Path methods that take an encoding


def _noqa(line: str, code: str) -> bool:
    """Whether the line carries a bare noqa or one whose codes include `code`."""
    m = NOQA.search(line)
    return bool(m) and (m.group('codes') is None or code in re.split(r'[\s,]+', m.group('codes')))


def python_files(paths: list[str]) -> list[str]:
    """Every .py file under the paths, skipping caches and generated output."""
    out = []
    for p in paths:
        if os.path.isfile(p):
            out.append(p)
            continue
        for root, dirs, files in os.walk(p):
            dirs[:] = sorted(d for d in dirs if d not in SKIP)
            out += [os.path.join(root, f) for f in sorted(files) if f.endswith('.py')]
    return out


def _used_names(tree: ast.AST) -> set[str]:
    """Every name a module reads, including the base names of attribute chains and names quoted in string
    annotations."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):  # an assignment rebinds, it reads nothing
            names.add(node.id)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):  # x += 1 reads x first
            names.add(node.target.id)
        elif isinstance(node, ast.Attribute):
            base = node
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                names.add(base.id)
    annotations = [n.annotation for n in ast.walk(tree) if isinstance(n, (ast.arg, ast.AnnAssign)) and n.annotation]
    annotations += [n.returns for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.returns]
    for ann in annotations:
        for node in ast.walk(ann):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value.replace('[', ' ').replace(']', ' ').replace(',', ' ').replace('|', ' ')
                names.update(part.split('.')[0] for part in text.split())
    return names


def fallback(files: list[str]) -> list[str]:
    """Unused imports, private imports, imports inside a function and open() without an encoding in the files, one
    message each."""
    problems = []
    for path in files:
        with open(path, encoding='utf-8') as f:
            source = f.read()
        lines = source.splitlines()
        tree = ast.parse(source, filename=path)
        used = _used_names(tree)
        exported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '__all__' for t in node.targets):
                exported |= {e.value for e in getattr(node.value, 'elts', []) if isinstance(e, ast.Constant)}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if _noqa(lines[node.lineno - 1], 'F401'):
                continue
            for alias in node.names:
                name = (alias.asname or alias.name).split('.')[0]
                if name == '*' or (isinstance(node, ast.ImportFrom) and node.module == '__future__'):
                    continue
                if name not in used and name not in exported:
                    problems.append('%s:%d: unused import %s' % (path, node.lineno, name))
                if (isinstance(node, ast.ImportFrom) and alias.name.startswith('_')
                        and not alias.name.startswith('__') and not _noqa(lines[node.lineno - 1], 'PLC2701')):
                    problems.append('%s:%d: imports private name %s from %s' % (path, node.lineno, alias.name, node.module))
        seen_func_imports = set()
        for func in ast.walk(tree):
            if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(func):
                    if isinstance(node, (ast.Import, ast.ImportFrom)) and node.lineno not in seen_func_imports and not _noqa(lines[node.lineno - 1], 'PLC0415'):
                        seen_func_imports.add(node.lineno)
                        problems.append('%s:%d: import inside a function (%s)' % (path, node.lineno, func.name))
        for node in ast.walk(tree):
            what = _opens_text(node)
            if what:
                problems.append('%s:%d: %s without an encoding' % (path, node.lineno, what))
        managed = _managed_opens(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'open' and id(node) not in managed:
                problems.append('%s:%d: open() outside a with statement' % (path, node.lineno))
    return problems


def _is_path(node: ast.AST) -> bool:
    """Whether `node` builds a Path: Path(...) or pathlib.Path(...)."""
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return (isinstance(f, ast.Name) and f.id == 'Path') or (
        isinstance(f, ast.Attribute) and f.attr == 'Path' and isinstance(f.value, ast.Name) and f.value.id == 'pathlib')


def _opens_text(node: ast.AST) -> str | None:
    """The call's name when `node` opens a file in text mode without an encoding: open(), io.open(), or Path(...)'s
    open(), read_text() or write_text(); None otherwise."""
    if not isinstance(node, ast.Call) or any(k.arg == 'encoding' for k in node.keywords):
        return None
    f, mode_at = node.func, None
    if isinstance(f, ast.Name) and f.id == 'open':
        name, mode_at = 'open()', 1
    elif isinstance(f, ast.Attribute) and f.attr == 'open' and isinstance(f.value, ast.Name) and f.value.id == 'io':
        name, mode_at = 'io.open()', 1
    elif isinstance(f, ast.Attribute) and f.attr in PATH_TEXT and _is_path(f.value):
        name, mode_at = 'Path.%s()' % f.attr, (0 if f.attr == 'open' else None)
    else:
        return None
    if mode_at is not None:
        mode = node.args[mode_at] if len(node.args) > mode_at else next((k.value for k in node.keywords if k.arg == 'mode'), None)
        if isinstance(mode, ast.Constant) and 'b' in str(mode.value):
            return None
    return name


def _managed_opens(tree: ast.AST) -> set[int]:
    """The ids of the open() calls whose file is closed for certain, as ruff's SIM115 counts them: the context of a
    with statement, either branch of a conditional that is one, or a file closed at once by open(...).close()."""
    managed = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                expr = item.context_expr
                managed |= {id(e) for e in ((expr.body, expr.orelse) if isinstance(expr, ast.IfExp) else (expr,))}
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'close'
              and isinstance(node.func.value, ast.Call)):
            managed.add(id(node.func.value))
    return managed


def main(argv: list[str]) -> int:
    """Lints the given paths (the repository by default) with ruff, or with the standard-library fallback when ruff
    is absent."""
    code = cli.screen(argv, __doc__)
    if code is not None:
        return code
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    paths = argv or [root]
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        print('no such path: %s' % ', '.join(missing), file=sys.stderr)
        return 2
    ruff = shutil.which('ruff')
    if ruff:  # ruff finds pyproject.toml from each path, so the paths stay relative to where the command was given
        return subprocess.run([ruff, 'check', *paths]).returncode
    problems = fallback(python_files(paths))
    for p in problems:
        print(p)
    print('lint clean (fallback; install ruff for the full rules)' if not problems else '%d problems' % len(problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
