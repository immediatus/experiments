"""Check that a series' posts carry every figure exactly as the experiment's figspec builds it.

A post draws each figure from a copy of three strings figspec produces: the specification, as
compact JSON in the chart's script; the description, as the canvas's ``aria-label``; and the
caption. A copy edited in the post, or a figspec changed without the post, makes the two
disagree; this module finds every such figure. Two kinds of figure are named by the experiment
that has them: one drawn only for the repository's documents (``docs_only``), and one a post
draws by hand from part of its specification (``partial``: the keys its script reads).

    posts(blog, folder) -> {day: text}      posts whose front matter names the experiment's folder
    blog_dir(here) -> path or None          the blog's content/blog beside this checkout, if any
    mismatches(figures, posts, docs_only=(), partial=None) -> [(figure, part), ...]
    unclaimed(figures, posts, hand_drawn=()) -> ['day: canvas id', ...]
    heights(figures, posts) -> [(day, canvas id, box height, figure height), ...]

The experiments repository also runs on its own, in continuous integration and inside a release
archive; there is no blog there, ``blog_dir`` returns None and an experiment's test skips.
"""
from __future__ import annotations

import json
import os
import re

CANVAS = re.compile(r'<canvas id="([^"]+)"')


def posts(blog: str, folder: str) -> dict:
    """Every post under ``blog`` whose ``series_repo`` is the experiment's folder, by day."""
    mark = re.compile(r'^series_repo = "[^"]*/tree/main/%s"' % re.escape(folder), re.M)
    found = {}
    for day in sorted(os.listdir(blog)):
        path = os.path.join(blog, day, 'index.md')
        if os.path.isfile(path):
            with open(path, encoding='utf-8') as f:
                text = f.read()
            if mark.search(text):
                found[day] = text
    return found


def blog_dir(here: str) -> str | None:
    """The nearest ``content/blog`` among the folders that contain ``here``, or None."""
    path = os.path.abspath(here)
    while True:
        blog = os.path.join(path, 'content', 'blog')
        if os.path.isdir(blog):
            return blog
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def _known(figures, names, what):
    unknown = sorted(set(names) - {f.name for f in figures})
    if unknown:
        raise ValueError('%s names no figure figspec builds: %s' % (what, ', '.join(unknown)))


def mismatches(figures, posts, docs_only=(), partial=None) -> list:
    """(figure, part) for every part, 'spec', 'aria' or 'caption', that no post carries verbatim."""
    partial = partial or {}
    _known(figures, docs_only, 'docs_only')
    _known(figures, partial, 'partial')
    texts = list(posts.values())
    bad = []
    for fig in figures:
        if fig.name in docs_only:
            continue
        spec = fig.spec
        if fig.name in partial:
            spec = {key: fig.spec[key] for key in partial[fig.name]}
        parts = (('spec', json.dumps(spec, separators=(',', ':'))),
                 ('aria', 'aria-label="%s"' % fig.aria),
                 ('caption', fig.caption))
        bad += [(fig.name, part) for part, text in parts if not any(text in t for t in texts)]
    return bad


def unclaimed(figures, posts, hand_drawn=()) -> list:
    """Every canvas in the posts that no figure builds and the experiment does not name."""
    ids = {f.spec.get('id') for f in figures} | set(hand_drawn)
    return ['%s: %s' % (day, cid) for day, text in posts.items() for cid in CANVAS.findall(text) if cid not in ids]


CANVAS_TAG = re.compile(r'<canvas\b([^>]*)>')
CANVAS_ID = re.compile(r'\bid="([^"]+)"')
STYLE_HEIGHT = re.compile(r'\bstyle="[^"]*?\bheight:(\d+)px')


def heights(figures, posts) -> list:
    """(post, canvas id, box height, figure height) for every chart whose canvas box is fixed at a height other than
    the one its specification draws. The script draws ``h`` pixels into the box, so a box of another height
    stretches the drawing. A canvas with no fixed height is sized by its script and passes."""
    tall = {f.spec.get('id'): f.spec.get('h') for f in figures}
    out = []
    for day, text in posts.items():
        for attrs in CANVAS_TAG.findall(text):
            m_id = CANVAS_ID.search(attrs)
            m_h = STYLE_HEIGHT.search(attrs)
            if m_id and m_h:
                cid, px = m_id.group(1), int(m_h.group(1))
                if cid in tall and tall[cid] is not None and px != tall[cid]:
                    out.append((day, cid, px, tall[cid]))
    return out


ZENODO = re.compile(r'10\.5281/zenodo\.\d+')


def stale_dois(release: dict | None, posts: dict) -> list:
    """Zenodo DOIs in a series' posts that are neither the version DOI nor the concept DOI its experiment.json
    records, as (post, DOI) pairs in post order. A new release recorded in the manifest and missed in a post shows
    up here; a series with no release may cite no Zenodo record at all."""
    allowed = {release[k] for k in ('doi', 'concept_doi') if release and release.get(k)}
    return [(name, doi) for name in sorted(posts) for doi in dict.fromkeys(ZENODO.findall(posts[name]))
            if doi not in allowed]
