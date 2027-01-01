"""The command line of a script or tool, read before any work starts.

    options(argv, usage, flags, values, choices) -> {flag: bool, value: str | None, 'choice': str | None}
    screen(argv, doc, known) -> 0 | 2 | None
    write_text(path, text) -> path

-h or --help prints the usage and exits 0. An option the script does not document, a value option with nothing
after it, an option given twice, or more than one choice prints the usage to standard error and exits 2, so a
mistyped --check never starts a download. options() reads a fetch script's whole command line; screen() only answers
help and unknown options for a tool that reads its own arguments. write_text() writes a fetch script's output,
creating the folder first, so a --out into a new folder does not fail after the download.
"""
from __future__ import annotations

import os
import sys


def options(argv: list[str], usage: str, flags: tuple[str, ...] = (), values: tuple[str, ...] = (),
            choices: tuple[str, ...] = ()) -> dict:
    """The options of argv: each of ``flags`` as True or False, each of ``values`` as the argument after it or None,
    and under 'choice' the one positional argument, which must be one of ``choices``, or None."""
    if '-h' in argv or '--help' in argv:
        print(usage)
        sys.exit(0)
    got: dict = {f: False for f in flags}
    got.update({v: None for v in values})
    got['choice'] = None
    seen: set[str] = set()
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in seen:
            _refuse(a, usage)
        if a in flags:
            got[a] = True
        elif a in values and i + 1 < len(argv):
            got[a] = argv[i + 1]
            i += 1
        elif a in choices and got['choice'] is None:
            got['choice'] = a
        else:
            _refuse(a, usage)
        seen.add(a)
        i += 1
    return got


def usage(doc: str) -> str:
    """The usage lines of a module docstring, its indented ``python3 ...`` lines, under a ``usage:`` heading."""
    lines = [line for line in doc.splitlines() if line.strip().startswith('python3 ')]
    return 'usage:\n' + '\n'.join(lines)


def screen(argv: list[str], doc: str, known: tuple[str, ...] = ()) -> int | None:
    """0 after printing the usage and the docstring when argv asks for help; 2 after printing the usage to standard
    error when argv holds an option not in ``known``; None when the tool should go on and read argv itself."""
    if '-h' in argv or '--help' in argv:
        print(usage(doc) + '\n\n' + doc.strip())
        return 0
    unknown = [a for a in argv if a.startswith('-') and a not in known]
    if unknown:
        print('unknown option %r\n\n%s' % (unknown[0], usage(doc)), file=sys.stderr)
        return 2
    return None


def write_text(path: str, text: str) -> str:
    """Writes `text` to the file at `path` as UTF-8, creating its folder first, and returns `path`."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return path


def _refuse(arg: str, usage: str) -> None:
    print('unknown, repeated or incomplete option %r\n\n%s' % (arg, usage), file=sys.stderr)
    sys.exit(2)
