"""Line coverage of an experiment's model/ by its own tests, with the standard library only.

    python3 tools/coverage.py <experiment-folder> [--floor PERCENT]

Runs the experiment's tests under the standard library's ``trace`` and reports, for every file in
``model/`` and its packages, the executable lines the tests ran; a failing test stops it. A line is executable when a statement starts on it,
docstrings excluded. With ``--floor`` the command exits 1 when the total falls below that percentage.
Tracing slows the tests several times over, so this runs on demand, not in ``check_all.py``.
"""
from __future__ import annotations

import ast
import io
import os
import sys
import trace
import unittest

import cli


def executable_lines(source: str) -> set[int]:
    """The lines on which a statement starts, docstrings excluded."""
    lines = set()
    for node in ast.walk(ast.parse(source)):
        body = getattr(node, 'body', None)
        doc = None
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                doc = first
        if isinstance(node, (ast.stmt, ast.Module, ast.ExceptHandler, ast.match_case)):
            for child in (body or []):
                if child is not doc:
                    lines.add(child.lineno)
            for field in ('orelse', 'finalbody', 'handlers'):
                for child in getattr(node, field, None) or []:
                    lines.add(child.lineno)
            for case in getattr(node, 'cases', None) or []:  # a case has no line of its own: its pattern's
                lines.add(case.pattern.lineno)
    return lines


def measure(folder: str) -> dict[str, tuple[int, int]]:
    """For each model file, packages included, relative to folder: (executable lines the tests ran, executable
    lines). RuntimeError when a test fails, since coverage of a model its own tests reject means nothing. The
    experiment's modules are dropped from sys.modules afterwards, so another folder can be measured next."""
    folder = os.path.abspath(folder)
    model, tests = os.path.join(folder, 'model'), os.path.join(folder, 'tests')
    tracer = trace.Trace(count=1, trace=0, ignoredirs=[sys.prefix, sys.exec_prefix])
    modules, path = set(sys.modules), list(sys.path)
    report_text = io.StringIO()

    def run_tests() -> unittest.TestResult:
        # Discovery imports the model, so it runs under the tracer too: import-time lines count.
        suite = unittest.defaultTestLoader.discover(tests, top_level_dir=tests)
        return unittest.TextTestRunner(stream=report_text, verbosity=0).run(suite)

    try:
        result = tracer.runfunc(run_tests)
    finally:
        for name in set(sys.modules) - modules:
            del sys.modules[name]
        sys.path[:] = path
    if not result.wasSuccessful():
        raise RuntimeError('the tests of %s fail:\n%s' % (folder, report_text.getvalue()))
    ran: dict[str, set[int]] = {}
    for (file, line), _ in tracer.results().counts.items():
        ran.setdefault(os.path.abspath(file), set()).add(line)
    report = {}
    for base, dirs, names in os.walk(model):
        dirs[:] = sorted(d for d in dirs if d != '__pycache__' and not d.startswith('.'))
        for name in sorted(n for n in names if n.endswith('.py')):
            file = os.path.join(base, name)
            with open(file, encoding='utf-8') as f:
                lines = executable_lines(f.read())
            report[os.path.relpath(file, folder).replace(os.sep, '/')] = (len(lines & ran.get(file, set())), len(lines))
    return dict(sorted(report.items()))


def main(argv: list[str]) -> int:
    """Prints each model file's line coverage and the total; exits 1 when --floor is given and the total is below
    it."""
    code = cli.screen(argv, __doc__, known=('--floor',))
    if code is not None:
        return code
    if not argv or len(argv) not in (1, 3) or (len(argv) == 3 and argv[1] != '--floor'):
        print(cli.usage(__doc__), file=sys.stderr)
        return 2
    floor = None
    if len(argv) == 3:
        try:
            floor = float(argv[2])
        except ValueError:
            print(cli.usage(__doc__), file=sys.stderr)
            return 2
    try:
        report = measure(argv[0])
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    for name, (run, total) in report.items():
        print('%-36s %5d of %5d lines  %5.1f%%' % (name, run, total, 100.0 * run / total if total else 100.0))
    run = sum(r for r, _ in report.values())  # integer sum
    total = sum(t for _, t in report.values())  # integer sum
    share = 100.0 * run / total if total else 100.0
    print('%-36s %5d of %5d lines  %5.1f%%' % ('total', run, total, share))
    return 1 if floor is not None and share < floor else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
