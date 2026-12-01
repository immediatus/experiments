"""Run every check of the repository, the same way locally and in continuous integration.

    python3 tools/check_all.py          # fast checks: layout, lint, tests, documents, figures, Python floor
    python3 tools/check_all.py --full   # also every experiment's byte-for-byte reproduction, twice
    python3 tools/check_all.py --full --only adoption-mechanics   # the repository checks and one experiment's

The reproduction runs under two hash seeds, so that no number may depend on the order Python happens to give a
set of strings.

An experiment is a top-level folder with an ``experiment.json``. Each step runs as its own
process from the repository root; the run reports every step and exits 1 if any failed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zenodo_release  # noqa: E402  the release-tag rule lives with the release tool

Step = tuple[str, list[str]]  # (name, argv)


def experiments(root: str) -> list[str]:
    """Top-level folders that carry an experiment.json, in name order."""
    return sorted(d for d in os.listdir(root)
                  if os.path.isfile(os.path.join(root, d, 'experiment.json')))


def steps(root: str, full: bool, only: str | None = None, seed: int | None = None) -> list[Step]:
    """Every check, in the order it runs; with ``only``, the repository-wide checks and those of that one experiment
    (a release tag reproduces only its own series); with ``seed``, the reproduction under that hash seed alone, so
    continuous integration can run the seeds on separate runners at once."""
    py = sys.executable
    out = [
        ('tools tests', [py, '-m', 'unittest', 'discover', '-s', 'tools/tests']),
        ('repository layout', [py, 'tools/check_repo.py', '.']),
        ('python 3.10 floor', [py, 'tools/python_floor.py', '.']),
        ('compile', [py, '-m', 'compileall', '-q', '-x', r'/\.git/', '.']),
        ('lint', [py, 'tools/lint.py']),
    ]
    slugs = experiments(root)
    if only is not None:
        if only not in slugs:
            raise ValueError('%r is not an experiment of this repository' % only)
        slugs = [only]
    for slug in slugs:
        out.append((slug + ' tests', [py, '-m', 'unittest', 'discover', '-s', slug + '/tests']))
        out.append((slug + ' docs', [py, 'tools/check_docs.py', slug]))
        out.append((slug + ' figures', [py, slug + '/reproduce.py', '--figures', '--check']))
        if full:
            for s in ((0, 1) if seed is None else (seed,)):
                name = slug + ' reproduction' + ('' if s == 0 else ', hash seed %d' % s)
                out.append((name, ['env', 'PYTHONHASHSEED=%d' % s, py, slug + '/reproduce.py', '--check']))
    return out


def run(plan: list[Step], root: str, quiet: bool = False) -> int:
    """Run each step from root; 0 if every step passed, 1 otherwise."""
    failed = []
    for name, argv in plan:
        if not quiet:
            print('...  %s' % name, flush=True)
        start = time.monotonic()
        r = subprocess.run(argv, cwd=root, capture_output=True, text=True)
        seconds = time.monotonic() - start
        if r.returncode:
            failed.append(name)
        if not quiet:
            print('%-4s %-40s %7.1f s' % ('ok' if r.returncode == 0 else 'FAIL', name, seconds), flush=True)
            if r.returncode:
                sys.stdout.write((r.stdout + r.stderr)[-4000:] + '\n')
    if not quiet:
        print('%d of %d checks passed' % (len(plan) - len(failed), len(plan)) + ('' if not failed else '; failed: ' + ', '.join(failed)))
    return 1 if failed else 0


def scope(argv: list[str]) -> list[str]:
    """Turns ``--tag <name>`` into ``--only <experiment>`` when the name is a release tag <slug>-v<major>.<minor>, so a
    release checks only its own series and the tools; any other tag, or none, leaves the run whole."""
    if '--tag' not in argv:
        return list(argv)
    i = argv.index('--tag')
    name = argv[i + 1] if i + 1 < len(argv) else ''
    rest = argv[:i] + argv[i + 2:]
    try:
        slug = zenodo_release.parse_tag(name)[0]
    except ValueError:
        return rest
    j = 1 if rest[:1] in (['--full'], ['--list']) else 0
    return rest[:j] + ['--only', slug] + rest[j:]


def parse_args(argv: list[str]) -> tuple[bool, str | None, int | None]:
    """(full, only, seed) from ``[--full] [--only <experiment>] [--seed 0|1]``; ValueError for anything else. A seed
    needs --full, since it picks one of the reproductions."""
    args, full, only, seed = list(argv), False, None, None
    if args[:1] == ['--full']:
        full, args = True, args[1:]
    if args[:1] == ['--only']:
        if len(args) < 2:
            raise ValueError('--only takes one experiment')
        only, args = args[1], args[2:]
    if args[:1] == ['--seed']:
        if len(args) < 2 or args[1] not in ('0', '1'):
            raise ValueError('--seed takes 0 or 1')
        if not full:
            raise ValueError('--seed picks a reproduction, so it needs --full')
        seed, args = int(args[1]), args[2:]
    if args:
        raise ValueError('unexpected %s' % ' '.join(args))
    return full, only, seed


def main_list(root: str, only: str | None) -> int:
    """Prints, as JSON, the experiments a full run reproduces: every experiment, or ``only`` when it is one."""
    names = experiments(root)
    if only is not None:
        if only not in names:
            raise ValueError('%r is not an experiment of this repository' % only)
        names = [only]
    print(json.dumps(names))
    return 0


def main(argv: list[str]) -> int:
    """Runs the planned checks and returns their exit status; 2 with the usage line on a bad argument."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        argv = scope(argv)
        if argv[:1] == ['--list']:
            return main_list(root, argv[2] if argv[1:2] == ['--only'] and len(argv) == 3 else None)
        full, only, seed = parse_args(argv)
        plan = steps(root, full=full, only=only, seed=seed)
    except ValueError as e:
        print('usage: python3 tools/check_all.py [--full] [--only <experiment>] [--seed 0|1] [--tag <tag>] | --list [--only <experiment> | --tag <tag>]: %s'
              % e, file=sys.stderr)
        return 2
    return run(plan, root)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
