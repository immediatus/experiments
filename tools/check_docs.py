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

Whole numbers up to 12 are exempt from the last check, because they count things (rounds,
retries, parts) rather than report results. Text between ``$`` signs is notation and is
skipped. A number obtained by arithmetic belongs in the *Derived from* column, which is
not checked.
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Iterator

import results

LINK = re.compile(r'!?\[[^\]]*\]\(([^)\s]+)\)')
NAMED = re.compile(r'(?<!!)\[((?:[^\[\]]|\[[^\]]*\])*)\]\((https?://[^)\s]+)\)')
SECTION = re.compile(r'\bT(\d+)\b')
NUMBER = re.compile(r'(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![\w])')
FORMULA = re.compile(r'\$[^$]*\$')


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


def _numbers(text: str) -> list[float]:
    """Numbers in a block of results. Inside parentheses a comma separates values, as in the
    tuples (510,317,159); elsewhere it groups thousands, as in 1,836."""
    text = re.sub(r'\(([^()]*)\)', lambda m: '(' + m.group(1).replace(',', ' ') + ')', text)
    values = []
    for t in re.findall(r'\d[\d,]*\.?\d*', text):
        t = t.replace(',', '').rstrip('.')
        if t.replace('.', '', 1).isdigit():
            values.append(float(t))
    return values


def section_values(folder: str) -> dict[str, list[float]]:
    """The numbers printed by each section of expected/results.txt, header included, by name."""
    blocks = results.read(os.path.join(folder, 'expected', 'results.txt'))
    return {name: _numbers(block) for name, block in blocks.items()}


def is_result(token: str, decimals: str, values: list[float]) -> bool:
    """Whether a number written with the given decimals matches a printed result."""
    value = float(token.replace(',', '') + ('.' + decimals if decimals else ''))
    if not decimals and value <= 12:
        return True
    places = len(decimals)
    return any(round(v, places) == value for v in values)


NOTE = re.compile(r'\]\(([\w.-]*design-note\.md)\)')


def claim_numbers(path: str, values: dict[str, list[float]]) -> list[str]:
    """Problems with the numbers in the Statement column of a claims table. Each number must be
    printed by one of the sections the row cites, or written in a design note it links, whose
    findings record runs of the acceptance scenarios; a row that cites neither is checked against all."""
    with open(path, encoding='utf-8') as f:
        rows = [line for line in f.read().splitlines() if line.startswith('|')]
    errors = []
    header = None
    everything = [v for vs in values.values() for v in vs]
    for row in rows:
        cells = [c.strip() for c in row.strip('|').split('|')]
        if 'Statement' in cells:
            header = cells
            continue
        if header is None or set(row) <= set('|-: '):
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
        for token, decimals in NUMBER.findall(statement):
            if not is_result(token, decimals, pool):
                shown = token + ('.' + decimals if decimals else '')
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
            named = {r for line in f if line.startswith('| ') for r in named_results(line.split('|')[1])}
        covered = set()
        for page in pages:
            with open(page, encoding='utf-8') as f:
                covered |= named_results(f.read())
        for kind, n in sorted(named - covered, key=lambda r: (r[0], r[1])):
            errors.append('docs: %s %d is in CLAIMS.md but on no companion page' % (kind, n))
    falsification = os.path.join(docs, 'FALSIFICATION.md')
    if os.path.exists(falsification):
        with open(falsification, encoding='utf-8') as f:
            rows = [int(n) for n in re.findall(r'^\| F(\d+) \|', f.read(), re.M)]
        missing = sorted(set(range(1, max(rows, default=0) + 1)) - set(rows))
        errors += ['FALSIFICATION.md: criterion F%d is missing' % n for n in missing]
        declared = meta.get('criteria')
        if declared is not None and declared != len(set(rows)):
            errors.append('FALSIFICATION.md: %d criteria, the manifest declares %d criteria' % (len(set(rows)), declared))
    return errors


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
                if page.startswith(home) and page.rstrip('/') != home and page not in posts and page != series_page:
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
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[0])
        print('usage: python3 tools/check_docs.py <experiment-folder>')
        return 2
    problems = check(os.path.abspath(argv[0]))
    for p in problems:
        print(p)
    if not problems:
        print('docs consistent')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
