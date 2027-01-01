"""Check the code rules of CONVENTIONS.md section 3 that a linter cannot see, in each experiment.

    python3 tools/conventions.py <experiment> [...]

- A builtin ``sum`` only counts (a generator of 1 or of a comparison) or adds integers, marked by the comment
  ``# integer sum`` on one of its lines; a sum of floats uses ``math.fsum``, because the builtin sum of floats
  changed in Python 3.12. Every Python file of the experiment outside ``tests/`` is checked.
- Files in ``model/`` are libraries: no ``if __name__ == '__main__':`` block.
- Every public function at the top of a file in ``model/`` has a docstring that names each of its parameters, or
  the module's docstring names it under a ``Shared parameters`` heading, one ``- name`` entry per line.

Prints one line per problem and exits 1 on any.
"""
from __future__ import annotations

import ast
import os
import re
import sys

import cli

SKIP = {'.git', '__pycache__', 'tests', 'PGenerated', 'PCheckerOutput', 'bin', 'obj', 'states'}
SUM_PROBLEM = 'builtin sum of what may be floats; use math.fsum, or mark an integer sum with the comment "# integer sum"'


def python_files(folder: str) -> list[str]:
    """Every .py file under folder, outside tests/ and build output, sorted."""
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        out += [os.path.join(root, f) for f in sorted(files) if f.endswith('.py')]
    return out


def shared_parameters(doc: str) -> set[str]:
    """The names a module docstring lists under its 'Shared parameters' heading, one '- name' entry per line."""
    if 'Shared parameters' not in doc:
        return set()
    return set(re.findall(r'^\s*- `?(\w+)`?', doc.split('Shared parameters', 1)[1], re.M))


def _counts(call: ast.Call) -> bool:
    arg = call.args[0] if call.args else None
    return isinstance(arg, ast.GeneratorExp) and (
        (isinstance(arg.elt, ast.Constant) and arg.elt.value == 1) or isinstance(arg.elt, ast.Compare))


def sum_problems(tree: ast.AST, lines: list[str]) -> list[tuple[int, str]]:
    """(line, message) for each builtin sum that neither counts nor carries '# integer sum' on one of its lines."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'sum':
            marked = any('# integer sum' in lines[i - 1] for i in range(node.lineno, node.end_lineno + 1))
            if not (_counts(node) or marked):
                out.append((node.lineno, SUM_PROBLEM))
    return out


def _is_main_test(test: ast.expr) -> bool:
    names = {n.id for n in ast.walk(test) if isinstance(n, ast.Name)}
    texts = {n.value for n in ast.walk(test) if isinstance(n, ast.Constant)}
    return '__name__' in names and '__main__' in texts


def model_problems(tree: ast.Module) -> list[tuple[int, str]]:
    """(line, message) for a __main__ block and for each public function whose docstring is missing or leaves out
    a parameter."""
    out = []
    shared = shared_parameters(ast.get_docstring(tree) or '')
    for node in tree.body:
        if isinstance(node, ast.If) and _is_main_test(node.test):
            out.append((node.lineno, 'a __main__ block in model/, whose files are libraries'))
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name.startswith('_'):
            continue
        doc = ast.get_docstring(node)
        if not doc:
            out.append((node.lineno, 'public function %s has no docstring' % node.name))
            continue
        a = node.args
        params = [p.arg for p in a.posonlyargs + a.args + a.kwonlyargs]
        params += [p.arg for p in (a.vararg, a.kwarg) if p is not None]
        missing = [p for p in params if p not in shared and not re.search(r'\b%s\b' % re.escape(p), doc)]
        if missing:
            out.append((node.lineno, 'the docstring of %s does not name %s' % (node.name, ', '.join(missing))))
    return out


def check(root: str, slug: str) -> list[str]:
    """Every problem in the experiment root/slug, as 'slug/path:line: message', in file order."""
    problems = []
    model = os.path.join(root, slug, 'model') + os.sep
    for path in python_files(os.path.join(root, slug)):
        with open(path, encoding='utf-8') as f:
            source = f.read()
        tree = ast.parse(source, filename=path)
        found = sum_problems(tree, source.split('\n'))
        if path.startswith(model):
            found += model_problems(tree)
        rel = os.path.relpath(path, root).replace(os.sep, '/')
        problems += ['%s:%d: %s' % (rel, line, message) for line, message in sorted(found)]
    return problems


def main(argv: list[str], quiet: bool = False) -> int:
    """Check each experiment folder named in argv; 0 if all follow the rules, 1 otherwise, 2 on a bad command line."""
    code = cli.screen(argv, __doc__)
    if code is not None:
        return code
    if not argv:
        print(cli.usage(__doc__), file=sys.stderr)
        return 2
    problems = []
    for folder in argv:
        folder = os.path.abspath(folder)
        if not os.path.isfile(os.path.join(folder, 'experiment.json')):
            print('%s is not an experiment folder' % folder, file=sys.stderr)
            return 2
        problems += check(os.path.dirname(folder), os.path.basename(folder))
    if not quiet:
        for p in problems:
            print(p)
        print('%d problems' % len(problems) if problems else 'conventions kept')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
