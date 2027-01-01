"""Archives one experiment on Zenodo: the series folder, the shared tools it imports, and nothing else.

A release tag ``<slug>-v<major>.<minor>`` names the experiment. The archive holds the folder's files that git tracks,
the modules of ``tools/`` its Python files import (and the tools those import, followed to the end; a module the
folder defines itself shadows a tool of the same name), the repository's LICENSE, and a README and CITATION.cff
written for the series. It is checked by unpacking it into an empty directory and running the series' own tests and
figure check there, so a missing file fails the release instead of the reader. It is then published through
Zenodo's deposit API as a new version of the series' record, or as a new record when the manifest names none.

Each version's notes come from the series' ``RELEASE_NOTES.md``, the section headed ``## v<major>.<minor>
(YYYY-MM-DD)``; they go to Zenodo as the version's notes, followed by the commands that reproduce that version from
its archive and from the repository at its tag, and a tag without notes is not released. The rest of the
metadata comes from ``experiment.json``: its title and posts, and a ``zenodo`` block with ``description``,
``creators``, ``keywords`` and ``license``, and the ``record_id`` of any published version once there is one.

    python3 tools/zenodo_release.py adoption-mechanics-v1.1 --build-only        # pack and check, no upload
    python3 tools/zenodo_release.py adoption-mechanics-v1.1 --full               # also the byte-for-byte rerun
    ZENODO_TOKEN=... ZENODO_URL=https://zenodo.org python3 tools/zenodo_release.py adoption-mechanics-v1.1

ZENODO_URL defaults to the sandbox, https://sandbox.zenodo.org, so production is never reached by accident.
Standard library only.
"""
import argparse
import ast
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

import harness  # the split of an experiment's tests into mechanisms and simulations

TAG = re.compile(r'^(?:refs/tags/)?([a-z0-9][a-z0-9-]*?)-v(\d+)\.(\d+)$')
SANDBOX = 'https://sandbox.zenodo.org'
# caches, and the build output .gitignore keeps out: P's compiler and checker, .NET, TLC's states
SKIP_DIRS = {'__pycache__', '.ruff_cache', '.pytest_cache', 'PGenerated', 'PCheckerOutput', 'bin', 'obj', 'states'}
EPOCH = (1980, 1, 1, 0, 0, 0)   # one timestamp for every archive entry, so the same tree gives the same bytes


def parse_tag(tag: str) -> tuple[str, str]:
    """The series slug and version a release tag ``<slug>-v<major>.<minor>`` names; ValueError for any other tag."""
    m = TAG.match(tag or '')
    if not m:
        raise ValueError('not a release tag <slug>-v<major>.<minor>: %r' % tag)
    return m.group(1), '%s.%s' % (m.group(2), m.group(3))


def _python_files(folder: str) -> list[str]:
    """Every Python file under a folder, skipping hidden and excluded directories, in a stable order."""
    out = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith('.'))
        out += [os.path.join(base, f) for f in sorted(files) if f.endswith('.py')]
    return out


def _imports(path: str) -> set[str]:
    """The top-level module names a Python file imports; ``from tools import a, b`` counts as importing a and b."""
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), filename=path)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split('.')[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module == 'tools' and not node.level:
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split('.')[0])
    return names


def _top_level_names(files: list[str]) -> set[str]:
    """The module names the files can be imported under without a package prefix: a module or a package whose
    folder is no package itself. Experiments put such folders (model/, figures/ and the like) on sys.path, so these
    are the names that shadow a tool; a module inside a package is imported as pkg.name and shadows nothing."""
    def package(folder: str) -> bool:
        return os.path.isfile(os.path.join(folder, '__init__.py'))
    names = set()
    for path in files:
        folder = os.path.dirname(path)
        if os.path.basename(path) == '__init__.py':
            if not package(os.path.dirname(folder)):
                names.add(os.path.basename(folder))
        elif not package(folder):
            names.add(os.path.basename(path)[:-3])
    return names


def tool_dependencies(repo: str, slug: str) -> list[str]:
    """The files of ``tools/`` that the experiment's Python files import, with everything those tools import from
    ``tools/`` in turn. A module or package the experiment defines at the top level shadows a tool of the same name
    (_top_level_names)."""
    tools_dir = os.path.join(repo, 'tools')
    tools = {f[:-3] for f in os.listdir(tools_dir) if f.endswith('.py')}
    own_files = _python_files(os.path.join(repo, slug))
    own = _top_level_names(own_files)
    wanted = set()
    for path in own_files:
        wanted |= (_imports(path) & tools) - own
    queue = sorted(wanted)
    while queue:
        name = queue.pop()
        for dep in sorted(_imports(os.path.join(tools_dir, name + '.py')) & tools):
            if dep not in wanted:
                wanted.add(dep)
                queue.append(dep)
    return sorted(n + '.py' for n in wanted)


def tracked_files(repo: str, slug: str) -> list[str] | None:
    """The experiment's files that git tracks, relative to the repository; None outside a git checkout."""
    try:
        out = subprocess.run(['git', '-C', repo, 'ls-files', '-z', '--', slug], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return sorted(p for p in out.stdout.decode('utf-8').split('\0') if p)


def _manifest(repo: str, slug: str) -> dict:
    """An experiment's experiment.json."""
    with open(os.path.join(repo, slug, 'experiment.json'), encoding='utf-8') as f:
        return json.load(f)


def _readme(meta: dict, slug: str, version: str, tools: list[str]) -> str:
    """The archive's README: the release, the series' posts, how to run the checks and which shared tools are
    included."""
    posts = '\n'.join('%d. [%s](%s)' % (p['part'], p['title'], p['url']) for p in meta.get('posts', []))
    return ('# %s\n\nRelease %s-v%s of the experiment behind the series on %s.\n\n%s\n\n'
            '## Run it\n\nPython %s, no dependencies. From this folder:\n\n```bash\n'
            'python3 %s/reproduce.py --check            # prints "identical"\n'
            'python3 %s/reproduce.py --figures --check  # prints "figures identical"\n```\n\n'
            '`%s/` holds the experiment, its own README and its RELEASE_NOTES.md; `tools/` holds the shared modules it imports (%s), '
            'copied unchanged from the repository at the release tag. The repository is %s.\n'
            % (meta['title'], slug, version, meta['blog'], posts, meta.get('python', '>=3.10'), slug, slug, slug,
               ', '.join(tools) or 'none', meta.get('repository', 'https://github.com/immediatus/experiments')))


def _yaml(text: str) -> str:
    """A YAML double-quoted scalar: a JSON string is one, so quotes, colons and hashes in names stay text."""
    return json.dumps(text)


def _cff_author(creator: dict) -> str:
    """One CITATION.cff author: family and given names from a Zenodo "Family, Given" name, and the ORCID iD if any."""
    name = creator['name']
    entry = ('  - family-names: %s\n    given-names: %s\n' % tuple(_yaml(s.strip()) for s in name.split(',', 1))
             if ',' in name else '  - name: %s\n' % _yaml(name))
    return entry + ('    orcid: "https://orcid.org/%s"\n' % creator['orcid'] if creator.get('orcid') else '')


def _citation(meta: dict, slug: str, version: str) -> str:
    """The archive's CITATION.cff, from the experiment's Zenodo metadata."""
    z = meta['zenodo']
    authors = ''.join(_cff_author(c) for c in z['creators'])
    return ('cff-version: 1.2.0\nmessage: "If you use this experiment or its results, please cite it as below."\n'
            'title: %s\ntype: software\nversion: %s-v%s\nauthors:\n%slicense: %s\nurl: %s\n'
            % (_yaml(meta['title']), slug, version, authors, _yaml(z.get('license', 'Apache-2.0')), _yaml(meta['blog'])))


def build_archive(repo: str, slug: str, version: str, out_dir: str, files: list[str] | None = None) -> str:
    """Writes ``<slug>-v<version>.zip`` into out_dir and returns its path. ``files`` lists the experiment's files
    relative to the repository (git's tracked files); None takes every file under the folder except caches. Every
    entry sits under one top folder ``<slug>-v<version>/`` and carries one fixed timestamp."""
    meta = _manifest(repo, slug)
    if 'zenodo' not in meta:
        raise ValueError('%s/experiment.json has no "zenodo" block' % slug)
    if files is None:
        files = []
        for base, dirs, names in os.walk(os.path.join(repo, slug)):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith('.'))
            files += [os.path.relpath(os.path.join(base, n), repo) for n in sorted(names) if not n.endswith('.pyc')]
    tools = tool_dependencies(repo, slug)
    top = '%s-v%s/' % (slug, version)
    entries = [(p.replace(os.sep, '/'), os.path.join(repo, p)) for p in sorted(files)]
    entries += [('tools/' + t, os.path.join(repo, 'tools', t)) for t in tools]
    for extra in ('LICENSE', 'NOTICE'):
        if os.path.isfile(os.path.join(repo, extra)):
            entries.append((extra, os.path.join(repo, extra)))
    generated = [('README.md', _readme(meta, slug, version, tools)), ('CITATION.cff', _citation(meta, slug, version))]
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, '%s-v%s.zip' % (slug, version))
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(generated + [(n, None) for n, _ in entries], key=lambda e: e[0]):
            info = zipfile.ZipInfo(top + name, date_time=EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            if data is None:
                with open(dict(entries)[name], 'rb') as f:
                    data = f.read()
            z.writestr(info, data)
    return path


def test_commands(root: str, slug: str, full: bool = False) -> list[tuple[str, list[str]]]:
    """The commands, run from ``root``, that test an experiment: ``('tests', argv)`` for its proper tests, and with
    ``full`` also ``('simulation tests', argv)`` when its experiment.json lists any. Both run through the experiment's
    reproduce.py (tools/harness.py). A simulation test runs the model for a second or more, so it runs on a
    workstation before a release, never in continuous integration."""
    reproduce = os.path.join(slug, 'reproduce.py')
    out = [('tests', [sys.executable, reproduce, '--tests'])]
    if full and harness.simulation_tests(os.path.join(root, slug)):
        out.append(('simulation tests', [sys.executable, reproduce, '--simulation']))
    return out


def verify_archive(path: str, slug: str, full: bool = False, report=None) -> None:
    """Unpacks the archive into an empty directory and runs the series' tests and figure check there, and with
    ``full`` its simulation tests and the byte-for-byte reproduction; raises RuntimeError naming the step that failed. ``report`` receives a
    line as each check starts and ends (print, flushed, by default), so a long run shows its progress."""
    if report is None:
        def report(line):
            print(line, flush=True)
    with tempfile.TemporaryDirectory() as d:
        with zipfile.ZipFile(path) as z:
            z.extractall(d)
        root = os.path.join(d, os.listdir(d)[0])
        steps = test_commands(root, slug, full)
        steps.append(('figures', [sys.executable, os.path.join(slug, 'reproduce.py'), '--figures', '--check']))
        if full:
            steps.append(('reproduction', [sys.executable, os.path.join(slug, 'reproduce.py'), '--check']))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        for name, cmd in steps:
            report('%s: running inside the unpacked archive' % name)
            start = time.monotonic()
            run = subprocess.run(cmd, cwd=root, capture_output=True, text=True, env=env)
            report('%s: %s in %.0f s' % (name, 'failed' if run.returncode else 'passed', time.monotonic() - start))
            if run.returncode:
                raise RuntimeError('the archive fails its %s step:\n%s%s' % (name, run.stdout[-2000:], run.stderr[-2000:]))


NOTES_HEADING = re.compile(r'^## v(\d+\.\d+) \(\d{4}-\d{2}-\d{2}\)\s*$', re.M)


def release_notes(repo: str, slug: str, version: str) -> str:
    """The notes of one version from the series' RELEASE_NOTES.md: the text under its heading
    ``## v<major>.<minor> (YYYY-MM-DD)``, up to the next level-two heading. ValueError when the file or the section
    is missing or empty, so no version is released without its notes."""
    path = os.path.join(repo, slug, 'RELEASE_NOTES.md')
    if not os.path.isfile(path):
        raise ValueError('%s/RELEASE_NOTES.md is missing' % slug)
    with open(path, encoding='utf-8') as f:
        text = f.read()
    for m in NOTES_HEADING.finditer(text):
        if m.group(1) == version:
            rest = text[m.end():]
            nxt = re.search(r'^## ', rest, re.M)
            body = (rest[:nxt.start()] if nxt else rest).strip()
            if not body:
                break
            return body
    raise ValueError('%s/RELEASE_NOTES.md has no notes under "## v%s (YYYY-MM-DD)"' % (slug, version))


def _inline(text: str) -> str:
    """One line of Markdown as HTML: code, bold, italics and links, the rest escaped."""
    out = html.escape(text, quote=False)
    out = re.sub(r'`([^`]+)`', r'<code>\1</code>', out)
    out = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', out)
    out = re.sub(r'(?<![*\w])\*([^*]+)\*(?![*\w])', r'<em>\1</em>', out)
    return re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)\)', r'<a href="\2">\1</a>', out)


def notes_html(text: str) -> str:
    """The small Markdown of release notes as the HTML Zenodo shows: paragraphs, bullet lists (with wrapped lines),
    level-three headings, fenced code blocks (kept verbatim), bold, emphasis, code and links; everything else is
    escaped."""
    blocks, para, items, code = [], [], [], None

    def flush():
        if para:
            blocks.append('<p>%s</p>' % _inline(' '.join(para)))
            para.clear()
        if items:
            blocks.append('<ul>%s</ul>' % ''.join('<li>%s</li>' % _inline(' '.join(i)) for i in items))
            items.clear()
    for line in text.splitlines():
        s = line.strip()
        if code is not None:
            if s.startswith('```'):
                blocks.append('<pre><code>%s</code></pre>' % html.escape('\n'.join(code)))
                code = None
            else:
                code.append(line)
            continue
        if s.startswith('```'):
            flush()
            code = []
        elif not s:
            flush()
        elif s.startswith('### '):
            flush()
            blocks.append('<h3>%s</h3>' % _inline(s[4:]))
        elif s.startswith(('- ', '* ')):
            if para:
                flush()
            items.append([s[2:]])
        elif items and line.startswith(' '):
            items[-1].append(s)
        else:
            if items:
                flush()
            para.append(s)
    flush()
    if code is not None:
        blocks.append('<pre><code>%s</code></pre>' % html.escape('\n'.join(code)))
    return ''.join(blocks)


def reproduce_block(slug: str, version: str, repository: str) -> str:
    """The commands that reproduce a release, from its archive and from the repository at its tag, as Markdown. Every
    release's notes on Zenodo end with it, so a reader of any version can rerun it."""
    name = '%s-v%s' % (slug, version)
    return ('### Reproduce\n\nPython 3.10 or later, no dependencies. From the archive of this version:\n\n```bash\n'
            'unzip %s.zip\ncd %s\n'
            'python3 %s/reproduce.py --check                      # every result, byte for byte: prints "identical"\n'
            'PYTHONHASHSEED=1 python3 %s/reproduce.py --check     # the same under a second hash seed\n'
            'python3 %s/reproduce.py --simulation                 # the simulation tests: prints "tests: N pass"\n'
            'python3 %s/reproduce.py --figures --check            # every figure: prints "figures identical"\n'
            '```\n\nOr from the repository at this release:\n\n```bash\n'
            'git clone %s\ncd %s\ngit checkout %s\n'
            'python3 %s/reproduce.py --check\n```\n'
            % (name, name, slug, slug, slug, slug, repository, repository.rstrip('/').rsplit('/', 1)[-1], name, slug))


def metadata(repo: str, slug: str, version: str) -> dict:
    """The Zenodo deposit metadata of a release, from the experiment's manifest."""
    meta = _manifest(repo, slug)
    z = meta.get('zenodo')
    if not z:
        raise ValueError('%s/experiment.json has no "zenodo" block' % slug)
    related = [{'identifier': p['url'], 'relation': 'isSupplementTo', 'resource_type': 'publication-other',
                'scheme': 'url'} for p in meta.get('posts', [])]
    return {'title': meta['title'], 'upload_type': 'software', 'description': z['description'],
            'creators': z['creators'], 'keywords': z.get('keywords', []), 'license': z.get('license', 'Apache-2.0'),
            'version': '%s-v%s' % (slug, version), 'related_identifiers': related, 'access_right': 'open',
            'notes': notes_html(release_notes(repo, slug, version) + '\n\n' + reproduce_block(
                slug, version, meta.get('repository', 'https://github.com/immediatus/experiments')))}


def _http(token: str):
    """A JSON client for the Zenodo API authorised with `token`: call(method, url, body, content_type)."""
    def call(method: str, url: str, body=None, content_type=None):
        data, headers = None, {'Authorization': 'Bearer %s' % token, 'Accept': 'application/json'}
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')
            headers['Content-Type'] = content_type or 'application/json'
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError('%s %s failed: %s %s' % (method, url, e.code, e.read().decode('utf-8', 'replace')))
        return json.loads(raw) if raw else {}
    return call


class Zenodo:
    """Zenodo's deposit API: one call per step, through a transport that takes (method, url, body, content_type)
    and returns the decoded JSON reply."""

    def __init__(self, base: str, token: str, transport=None):
        if not token:
            raise ValueError('a Zenodo token is needed: set ZENODO_TOKEN')
        self.base = base.rstrip('/')
        self.call = transport or _http(token)

    def depositions(self, size: int = 100) -> list[dict]:
        """Every deposition of the account, published or draft, all versions, read page by page."""
        out, page = [], 1
        while True:
            batch = self.call('GET', '%s/api/deposit/depositions?page=%d&size=%d&all_versions=true'
                              % (self.base, page, size)) or []
            out += batch
            if len(batch) < size:
                return out
            page += 1

    def refuse_duplicates(self, meta: dict, record_id: int | None) -> None:
        """Raises before anything is created when the account already holds this version, published or as a draft,
        or when the series already has a record but no ``record_id`` was given, which would start a second record
        with its own concept DOI instead of adding a version to the first."""
        existing = self.depositions()
        for dep in existing:
            if dep.get('metadata', {}).get('version') == meta.get('version'):
                if dep.get('state') == 'done':
                    raise RuntimeError('%s is already published on Zenodo as DOI %s; a release is published once'
                                       % (meta.get('version'), dep.get('doi')))
                raise RuntimeError('an unpublished draft of %s exists on Zenodo (deposition %s); publish or discard '
                                   'it there first' % (meta.get('version'), dep.get('id')))
        if record_id is None:
            same = [d for d in existing if d.get('metadata', {}).get('title') == meta.get('title')]
            if same:
                raise RuntimeError('"%s" already has a record on Zenodo (DOI %s); add "record_id": %s to the zenodo '
                                   'block of experiment.json so this release becomes a new version of it'
                                   % (meta.get('title'), same[0].get('doi'), same[0].get('record_id', same[0].get('id'))))

    def publish(self, zip_path: str, meta: dict, record_id: int | None) -> dict:
        """Uploads the archive as a new version of record ``record_id`` (any of its versions), or as a new record
        when it is None, sets the metadata and publishes; returns the record id, its DOI and the concept DOI. It
        refuses first, creating nothing, when the version is already there (refuse_duplicates)."""
        deps = self.base + '/api/deposit/depositions'
        self.refuse_duplicates(meta, record_id)
        if record_id is None:
            dep = self.call('POST', deps, {})
        else:
            draft = self.call('POST', '%s/%d/actions/newversion' % (deps, record_id))['links']['latest_draft']
            dep = self.call('GET', draft)
            for f in dep.get('files', []):
                self.call('DELETE', '%s/%d/files/%s' % (deps, dep['id'], f['id']))
        with open(zip_path, 'rb') as f:
            self.call('PUT', '%s/%s' % (dep['links']['bucket'], os.path.basename(zip_path)), f.read(),
                      'application/octet-stream')
        self.call('PUT', '%s/%d' % (deps, dep['id']), {'metadata': meta})
        done = self.call('POST', '%s/%d/actions/publish' % (deps, dep['id']))
        return {'record_id': done['record_id'], 'doi': done['doi'], 'concept_doi': done['conceptdoi']}


def main(argv: list[str]) -> int:
    """Builds the archive for a release tag, checks it, and unless --build-only uploads and publishes it.
    ``--is-release-tag <tag>`` only answers whether the tag is one: exit 0 if it is, 1 if not (the checks workflow
    archives a tag only then)."""
    if argv[:1] == ['--is-release-tag']:
        try:
            parse_tag(argv[1] if len(argv) == 2 else '')
        except ValueError:
            return 1
        return 0 if len(argv) == 2 else 2
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('tag', help='the release tag, <slug>-v<major>.<minor>')
    ap.add_argument('--repo', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
    ap.add_argument('--out', default='dist')
    ap.add_argument('--build-only', action='store_true', help='pack and check, do not upload')
    ap.add_argument('--full', action='store_true', help='also rerun every section byte for byte in the archive')
    ap.add_argument('--no-verify', action='store_true',
                    help='skip the checks inside the archive, when an earlier step of the same run made them')
    args = ap.parse_args(argv)
    slug, version = parse_tag(args.tag)
    repo = os.path.abspath(args.repo)
    if not os.path.isfile(os.path.join(repo, slug, 'experiment.json')):
        raise SystemExit('%s is not an experiment of this repository' % slug)
    release_notes(repo, slug, version)
    tracked = tracked_files(repo, slug)
    if tracked is None and not args.build_only:  # a published archive holds what git tracks, never a stray file
        raise SystemExit('%s is not a git checkout, so the tracked files are unknown; publish from one, or use '
                         '--build-only' % repo)
    path = build_archive(repo, slug, version, args.out, files=tracked)
    print('built %s with tools: %s' % (path, ', '.join(tool_dependencies(repo, slug)) or 'none'))
    if args.no_verify:
        print('the checks inside the archive were made by an earlier step; the rebuild is byte for byte the same')
    else:
        verify_archive(path, slug, full=args.full)
        print('the archive runs on its own: tests and figures%s pass' % (' and the reproduction' if args.full else ''))
    if args.build_only:
        return 0
    base = os.environ.get('ZENODO_URL', SANDBOX)
    out = Zenodo(base, os.environ.get('ZENODO_TOKEN', '')).publish(
        path, metadata(repo, slug, version), _manifest(repo, slug)['zenodo'].get('record_id'))
    print('published on %s: record %s, DOI %s, concept DOI %s' % (base, out['record_id'], out['doi'], out['concept_doi']))
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as f:
            f.write('### %s-v%s archived\n\n- Zenodo: %s\n- Record: %s\n- DOI: https://doi.org/%s\n- Concept DOI: '
                    'https://doi.org/%s\n\nAdd `"record_id": %s` to the `zenodo` block of `%s/experiment.json` so the '
                    'next release becomes a new version of this record.\n'
                    % (slug, version, base, out['record_id'], out['doi'], out['concept_doi'], out['record_id'], slug))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, RuntimeError) as e:
        sys.exit('zenodo_release: %s' % e)
