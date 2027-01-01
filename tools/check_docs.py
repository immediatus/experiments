"""Check that an experiment's documents agree with what its code produced.

    python3 tools/check_docs.py <experiment-folder>

Prints ``docs consistent`` or one line per problem, and exits 1 on any problem.

Every Markdown file in the experiment is read, and six things are checked:

* a relative link or image points at a file that exists;
* a link into the blog named by ``experiment.json`` (``blog``), other than the blog's home page,
  points at one of the posts the manifest lists, or at the series' page ``<blog>/series/<slug>/``, and is named
  by what it points to: a post's link text holds the post's title, and the series page's the series' title;
* a section name such as ``T12`` is a section of ``expected/results.txt``;
* every number in the *Statement* column of ``docs/CLAIMS.md`` is a value printed by one of
  the sections the row cites, possibly rounded to the decimals the statement shows;
* every Proposition, Definition and Corollary a row of ``docs/CLAIMS.md`` names is named on a companion
  page ``docs/part*.md``, alone, in a list or in a range;
* the status table of ``docs/FALSIFICATION.md`` numbers its criteria F1, F2, ... without a gap, as many
  as ``criteria`` in ``experiment.json`` declares when it does.

Unsigned whole numbers up to 12 are exempt from the number check, because they count things (rounds,
retries, parts) rather than report results. A number keeps its sign (``-`` or the minus sign ``\u2212``) and its
exponent (``1.5e-4``); a minus is a sign only at the start or after a space, a bracket, ``=``, ``,`` or ``:``, so
``Phi^-1`` and ``exp(x)-1`` hold no negative number. A signed number must match the printed sign, an unsigned one matches either. Rounding is decimal,
half up or half to even, on the printed digits. Text between ``$`` or ``$$`` signs is notation and is skipped, a cell
may hold an escaped pipe ``\\|``, and only a table whose header has a *Statement* column is a claims table. A number
obtained by arithmetic belongs in the *Derived from* column, which is not checked.
"""
from __future__ import annotations

import json
import os
import re
import sys
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Iterator

import cli
import results

LINK = re.compile(r'!?\[[^\]]*\]\(([^)\s]+)\)')
NAMED = re.compile(r'(?<!!)\[((?:[^\[\]]|\[[^\]]*\])*)\]\((https?://[^)\s]+)\)')
SECTION = re.compile(r'\bT(\d+)\b')
SIGN = r'(?<![^\s(\[=,:])'  # a minus is a sign at the start or after a space, a bracket, '=', ',' or ':'
NUMBER = re.compile(r'(?<![\w.])((?:' + SIGN + r'[-\u2212])?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?:[eE]([-+]?\d+))?(?![\w])')
PRINTED = re.compile(r'(?:' + SIGN + r'-)?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?')
FORMULA = re.compile(r'\$\$.*?\$\$|\$[^$]*\$', re.S)
CELL = re.compile(r'(?<!\\)\|')


def markdown_files(folder: str) -> Iterator[str]:
    """Every Markdown file under folder, skipping hidden and cache directories."""
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d != '__pycache__')
        for name in sorted(files):
            if name.endswith('.md'):
                yield os.path.join(base, name)


def manifest(folder: str) -> dict:
    """The experiment's experiment.json."""
    with open(os.path.join(folder, 'experiment.json'), encoding='utf-8') as f:
        return json.load(f)


def _numbers(text: str) -> list[Decimal]:
    """Numbers in a block of results, exactly as printed, with their sign and exponent. Inside parentheses a comma
    separates values, as in the tuples (510,317,159); elsewhere it groups thousands, as in 1,836."""
    text = re.sub(r'\(([^()]*)\)', lambda m: '(' + m.group(1).replace(',', ' ') + ')', text)
    return [Decimal(t.replace(',', '')) for t in PRINTED.findall(text)]


def section_values(folder: str) -> dict[str, list[Decimal]]:
    """The numbers printed by each section of expected/results.txt, header included, by name."""
    blocks = results.read(os.path.join(folder, 'expected', 'results.txt'))
    return {name: _numbers(block) for name, block in blocks.items()}


def is_result(sign: str, token: str, decimals: str, exponent: str, values: list[Decimal]) -> bool:
    """Whether a statement's number, read as its sign, digits, decimals and exponent, is a printed result rounded to
    the digits it shows. An unsigned number matches a printed value of either sign."""
    value = Decimal(token.replace(',', '') + ('.' + decimals if decimals else '') + ('e' + exponent if exponent else ''))
    if not (sign or decimals or exponent) and value <= 12:
        return True
    quantum = Decimal(1).scaleb(value.as_tuple().exponent)
    for v in values:
        v = -v if sign else abs(v)
        if any(v.quantize(quantum, rounding=r) == value for r in (ROUND_HALF_UP, ROUND_HALF_EVEN)):
            return True
    return False


NOTE = re.compile(r'\]\(([\w.-]*design-note\.md)\)')


def _row_cells(row: str) -> list[str]:
    """Cells of one Markdown table row, stripping only the outer pipe delimiters."""
    return [c.strip() for c in CELL.split(row.strip().removeprefix('|').removesuffix('|'))]


def claim_numbers(path: str, values: dict[str, list[Decimal]]) -> list[str]:
    """Problems with the numbers in the Statement column of a claims table. Each number must be
    printed by one of the sections the row cites, or written in a design note it links, whose
    findings record runs of the acceptance scenarios; a row that cites neither is checked against all."""
    with open(path, encoding='utf-8') as f:
        lines = f.read().splitlines()
    errors = []
    header = None
    everything = [v for vs in values.values() for v in vs]
    for row in lines:
        if not row.startswith('|'):
            header = None  # a table ends at the first line that is not a row
            continue
        cells = _row_cells(row)
        if header is None:
            header = cells if 'Statement' in cells else []
            continue
        if not header or set(row) <= set('|-: '):
            continue
        source = cells[header.index('Section')] if 'Section' in header else ''
        cited = ['T' + n for n in SECTION.findall(source)]
        notes = NOTE.findall(source)
        pool = [v for name in cited for v in values.get(name, [])]
        for note in notes:
            note_path = os.path.join(os.path.dirname(path), note)
            if not os.path.isfile(note_path):
                errors.append('%s: design note %s is missing' % (os.path.basename(path), note))
                continue
            with open(note_path, encoding='utf-8') as f:
                pool += _numbers(f.read())
        if not cited and not notes:
            pool = everything
        statement = FORMULA.sub('', cells[header.index('Statement')])
        for sign, token, decimals, exponent in NUMBER.findall(statement):
            if not is_result(sign, token, decimals, exponent, pool):
                shown = sign + token + ('.' + decimals if decimals else '') + ('e' + exponent if exponent else '')
                where = ', '.join(['sections ' + ', '.join(cited)] * bool(cited) + notes) or 'expected/results.txt'
                errors.append('%s: %s in "%s" is not printed by %s' % (os.path.basename(path), shown, statement, where))
    return errors


RESULT = re.compile(r'\b(Proposition|Definition|Corollar)(?:y|ies|s)?((?:\s*(?:,|and|to)?\s*\d+)+)')


def named_results(text: str) -> set[tuple[str, int]]:
    """Every labeled result a text names, with lists ("Propositions 1 and 2") and ranges ("1 to 3") expanded."""
    out = set()
    for m in RESULT.finditer(text):
        kind = {'Corollar': 'Corollary'}.get(m.group(1), m.group(1))
        tokens = re.findall(r'\d+|to', m.group(2))
        i = 0
        while i < len(tokens):
            if i + 2 < len(tokens) and tokens[i + 1] == 'to':
                out |= {(kind, n) for n in range(int(tokens[i]), int(tokens[i + 2]) + 1)}
                i += 3
            else:
                if tokens[i] != 'to':
                    out.add((kind, int(tokens[i])))
                i += 1
    return out


def coverage(folder: str, meta: dict) -> list[str]:
    """Results the claims name that no companion page names, and gaps in the falsification criteria."""
    errors = []
    docs = os.path.join(folder, 'docs')
    claims = os.path.join(docs, 'CLAIMS.md')
    pages = [os.path.join(docs, n) for n in sorted(os.listdir(docs)) if re.fullmatch(r'part.*\.md', n)] if os.path.isdir(docs) else []
    if os.path.exists(claims) and pages:
        with open(claims, encoding='utf-8') as f:
            named = set()
            for line in f:
                if line.startswith('| '):
                    cells = _row_cells(line)
                    if cells:
                        named |= named_results(cells[0])
        covered = set()
        for page in pages:
            with open(page, encoding='utf-8') as f:
                covered |= named_results(f.read())
        for kind, n in sorted(named - covered, key=lambda r: (r[0], r[1])):
            errors.append('docs: %s %d is in CLAIMS.md but on no companion page' % (kind, n))
    falsification = os.path.join(docs, 'FALSIFICATION.md')
    if os.path.exists(falsification):
        with open(falsification, encoding='utf-8') as f:
            ids = criteria(f.read())
        errors += ['FALSIFICATION.md: criterion %s is missing' % c for c in missing_criteria(ids)]
        declared = meta.get('criteria')
        if declared is not None and declared != len(set(ids)):
            errors.append('FALSIFICATION.md: %d criteria, the manifest declares %d criteria' % (len(set(ids)), declared))
    return errors


CRITERION = re.compile(r'^\| ((?:P\d+-)?F\d+) \|', re.M)


def criteria(text: str) -> list[str]:
    """The criteria a FALSIFICATION.md table lists, in order: F1, F2, ... or, numbered per part, P1-F1, P1-F2, ..."""
    return CRITERION.findall(text)


def missing_criteria(ids: list[str]) -> list[str]:
    """The criteria missing from a numbering without gaps, counted from 1 within each part's prefix."""
    numbers: dict[str, set[int]] = {}
    for c in ids:
        prefix, _, n = c.rpartition('F')
        numbers.setdefault(prefix, set()).add(int(n))
    return ['%sF%d' % (prefix, n) for prefix in sorted(numbers)
            for n in range(1, max(numbers[prefix]) + 1) if n not in numbers[prefix]]


def check(folder: str) -> list[str]:
    """Every problem found in the experiment's documents; an empty list means consistent."""
    errors = []
    meta = manifest(folder)
    home = meta['blog'].rstrip('/')
    posts = {p['url']: p['title'] for p in meta['posts']}
    series_page = '%s/series/%s/' % (home, meta['slug'])
    values = section_values(folder)
    for path in markdown_files(folder):
        rel = os.path.relpath(path, folder)
        with open(path, encoding='utf-8') as f:
            text = f.read()
        for target in LINK.findall(text):
            if target.startswith(('http://', 'https://')):
                page = target.split('#')[0]
                if (page == home or page.startswith(home + '/')) and page.rstrip('/') != home and page not in posts and page != series_page:
                    errors.append('%s: %s is not a post of this series' % (rel, target))
            elif not target.startswith(('mailto:', '#')):
                local = os.path.normpath(os.path.join(os.path.dirname(path), target.split('#')[0]))
                if not os.path.exists(local):
                    errors.append('%s: link to missing file %s' % (rel, target))
        for name, target in NAMED.findall(text):
            page, plain = target.split('#')[0], re.sub(r'[*_`]', '', name)
            title = posts.get(page) or (meta['title'] if page == series_page else None)
            if title is not None and title not in plain:
                errors.append('%s: the link [%s] to %s is not named %r' % (rel, name, target, title))
        for n in SECTION.findall(LINK.sub('', text)):
            if 'T' + n not in values:
                errors.append('%s: section T%s is not in expected/results.txt' % (rel, n))
    claims = os.path.join(folder, 'docs', 'CLAIMS.md')
    if os.path.exists(claims):
        errors += claim_numbers(claims, values)
    errors += coverage(folder, meta)
    return errors


def main(argv: list[str]) -> int:
    """Checks one experiment folder's documents and prints the problems or 'docs consistent'; exits 1 on any
    problem."""
    code = cli.screen(argv, __doc__)
    if code is not None:
        return code
    if len(argv) != 1:
        print(cli.usage(__doc__), file=sys.stderr)
        return 2
    problems = check(os.path.abspath(argv[0]))
    for p in problems:
        print(p)
    if not problems:
        print('docs consistent')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
