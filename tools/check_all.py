"""Run every check of the repository.

    python3 tools/check_all.py          # fast checks: layout, lint, tests, documents, figures, Python floor
    python3 tools/check_all.py --full   # also the simulation tests and every byte-for-byte reproduction, twice
    python3 tools/check_all.py --full --only adoption-mechanics   # the repository checks and one experiment's
    python3 tools/check_all.py --tag adoption-mechanics-v1.2      # scope checks to the experiment of a release tag

Continuous integration runs the fast checks, which validate the code and run no simulation. The full run executes
the simulations: the tests an experiment's experiment.json lists as ``simulation_tests`` and the reproduction. It
runs on a workstation before a release tag is pushed. The reproduction runs under two hash seeds, so that no number
may depend on the order Python happens to give a set of strings.

An experiment is a top-level folder with an ``experiment.json``. Each step runs as its own
process from the repository root; the run reports every step and exits 1 if any failed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cli  # noqa: E402
import zenodo_release  # noqa: E402  the release-tag rule lives with the release tool

FAST_TIMEOUT = 3600.0       # seconds; the slowest fast check takes about a minute, so a step past this has hung
FULL_TIMEOUT = 48 * 3600.0  # the seam reproduction takes most of a working day


class Step(NamedTuple):
    """One check: its name, the command run from the repository root, the hash seed it runs under (None leaves the
    environment's) and the seconds after which it counts as hung and fails."""
    name: str
    argv: list[str]
    seed: int | None = None
    timeout: float = FAST_TIMEOUT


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
        Step('tools tests', [py, '-m', 'unittest', 'discover', '-s', 'tools/tests']),
        Step('repository layout', [py, 'tools/check_repo.py', '.']),
        Step('python 3.10 floor', [py, 'tools/python_floor.py', '.']),
        Step('compile', [py, '-m', 'compileall', '-q', '-x', r'/\.git/', '.']),
        Step('lint', [py, 'tools/lint.py']),
    ]
    slugs = experiments(root)
    if only is not None:
        if only not in slugs:
            raise ValueError('%r is not an experiment of this repository' % only)
        slugs = [only]
    for slug in slugs:
        out += [Step(slug + ' ' + name, argv, timeout=FULL_TIMEOUT if 'simulation' in name else FAST_TIMEOUT)
                for name, argv in zenodo_release.test_commands(root, slug, full)]
        out.append(Step(slug + ' conventions', [py, 'tools/conventions.py', slug]))
        out.append(Step(slug + ' docs', [py, 'tools/check_docs.py', slug]))
        out.append(Step(slug + ' figures', [py, slug + '/reproduce.py', '--figures', '--check']))
        if full:
            for s in ((0, 1) if seed is None else (seed,)):
                name = slug + ' reproduction' + ('' if s == 0 else ', hash seed %d' % s)
                out.append(Step(name, [py, slug + '/reproduce.py', '--check'], s, FULL_TIMEOUT))
    return out


def run(plan: list[Step], root: str, quiet: bool = False) -> int:
    """Run each step from root, under its hash seed and timeout; 0 if every step passed, 1 otherwise."""
    failed = []
    for step in plan:
        if not quiet:
            print('...  %s' % step.name, flush=True)
        env = dict(os.environ) if step.seed is None else dict(os.environ, PYTHONHASHSEED=str(step.seed))
        start = time.monotonic()
        try:
            r = subprocess.run(step.argv, cwd=root, env=env, capture_output=True, text=True, encoding='utf-8',
                               errors='replace', timeout=step.timeout)
            code, output = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired:
            code, output = 1, 'timed out after %g s' % step.timeout
        seconds = time.monotonic() - start
        if code:
            failed.append(step.name)
        if not quiet:
            print('%-4s %-40s %7.1f s' % ('ok' if code == 0 else 'FAIL', step.name, seconds), flush=True)
            if code:
                sys.stdout.write(output[-4000:] + '\n')
    if not quiet:
        print('%d of %d checks passed' % (len(plan) - len(failed), len(plan)) + ('' if not failed else '; failed: ' + ', '.join(failed)))
    return 1 if failed else 0


def scope(argv: list[str]) -> list[str]:
    """Turns ``--tag <name>`` into ``--only <experiment>`` when the name is a release tag <slug>-v<major>.<minor>, so a
    release checks only its own series and the tools; any other tag, or none, leaves the run whole."""
    if '--tag' not in argv:
        return list(argv)
    i = argv.index('--tag')
    if i + 1 >= len(argv):
        raise ValueError('--tag takes a value')
    name = argv[i + 1]
    rest = argv[:i] + argv[i + 2:]
    try:
        slug = zenodo_release.parse_tag(name)[0]
    except ValueError:
        return rest
    return ['--only', slug] + rest


def parse_args(argv: list[str]) -> tuple[bool, str | None, int | None]:
    """(full, only, seed) from ``--full``, ``--only <experiment>`` and ``--seed 0|1`` in any order, each at most
    once; ValueError for anything else. A seed needs --full, since it picks one of the reproductions."""
    seen: dict[str, str | None] = {}
    args = list(argv)
    while args:
        flag = args.pop(0)
        if flag in seen:
            raise ValueError('%s given twice' % flag)
        if flag == '--full':
            seen[flag] = None
        elif flag in ('--only', '--seed'):
            if not args:
                raise ValueError('%s takes a value' % flag)
            seen[flag] = args.pop(0)
        else:
            raise ValueError('unexpected %s' % flag)
    if '--seed' in seen:
        if seen['--seed'] not in ('0', '1'):
            raise ValueError('--seed takes 0 or 1')
        if '--full' not in seen:
            raise ValueError('--seed picks a reproduction, so it needs --full')
    seed = seen.get('--seed')
    return '--full' in seen, seen.get('--only'), int(seed) if seed is not None else None


def main(argv: list[str]) -> int:
    """Runs the planned checks and returns their exit status; 2 with the usage line on a bad argument."""
    code = cli.screen(argv, __doc__, known=('--full', '--only', '--seed', '--tag'))
    if code is not None:
        return code
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        argv = scope(argv)
        full, only, seed = parse_args(argv)
        plan = steps(root, full=full, only=only, seed=seed)
    except ValueError as e:
        print('usage: python3 tools/check_all.py [--full] [--only <experiment>] [--seed 0|1] [--tag <tag>]: %s'
              % e, file=sys.stderr)
        return 2
    return run(plan, root)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
