"""Read a frozen Mermaid flowchart into the transcription form of track 1 (incidence.compare).

Only the subset the series' diagrams use is read: one edge per line, `a -->|label| b` or `a --> b`, a label
optionally quoted, each end optionally defined in place as a box `id["Label"]` or a cylinder `id[("Label")]`.
`names` maps every node id to what it is: `{'component': role}`, `{'medium': id}`, both (a component that hosts
a medium, drawn as one box), or `{'actor': True}`; `copies` and `copies_by` record a drawn hint of copies.
"""
from __future__ import annotations

import re

_NODE = r'([A-Za-z][A-Za-z0-9_]*)(\[\(?"[^"]*"\)?\])?'
_EDGE = re.compile(r'^\s*' + _NODE + r'\s*-->\s*(?:\|"?([^|"]*)"?\|)?\s*' + _NODE + r'\s*$')
_SHAPE = re.compile(r'^\[(\()?"([^"]*)"\)?\]$')


def read_flowchart(text: str, names: dict[str, dict]) -> dict:
    """The Mermaid flowchart `text` as {'nodes': [...], 'edges': [{'from', 'to', 'label'}]}; KeyError for a node
    `names` lacks, ValueError for a line that is neither a comment, the header nor an edge."""
    nodes: dict[str, dict] = {}
    edges = []

    def node(ident: str, shape: str | None) -> None:
        n = nodes.setdefault(ident, {'id': ident, 'label': ident, 'cylinder': False})
        if shape:
            m = _SHAPE.match(shape)
            n['label'], n['cylinder'] = m.group(2), bool(m.group(1))

    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith('%%') or s.startswith('flowchart'):
            continue
        m = _EDGE.match(line)
        if not m:
            raise ValueError('not an edge: %r' % line)
        a, a_shape, label, b, b_shape = m.groups()
        node(a, a_shape)
        node(b, b_shape)
        edges.append({'from': a, 'to': b, 'label': (label or '').strip()})
    for ident, n in nodes.items():
        n.update(names[ident])
    return {'nodes': [nodes[k] for k in sorted(nodes)], 'edges': edges}
