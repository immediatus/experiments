"""Set a drawing against the realised incidence, medium by medium.

A diagram is a hand transcription: nodes (a component, a medium, or an outside actor) and arrows. A medium is drawn
as a `node` when some diagram has a node for it; as `edges` when it appears only as arrows between its parties (the
transcription marks such an arrow with the medium it stands for); otherwise it is `absent`. Its drawn parties are
the components joined to its node, or the ends of the arrows that stand for it. What the drawing loses is named in
the specification's three dimensions: more ends, an inside, more copies (every party with two or more copies must
be drawn with copies). A medium with one running copy carries no seam and loses nothing. No diagram draws roles.
"""
from __future__ import annotations


def by_medium(inc: dict[tuple[str, str], dict], replicas: dict[str, int]) -> dict[str, dict]:
    """The incidence `inc` ((component, medium) -> roles) by medium, with each party's copies from `replicas`:
    medium -> {'parties': {component: roles}, 'copies': {component: r_c}, 'logical': |P_m|, 'instance': n_m}."""
    out: dict[str, dict] = {}
    for (comp, med), roles in inc.items():
        m = out.setdefault(med, {'parties': {}, 'copies': {}})
        m['parties'][comp] = roles
        m['copies'][comp] = replicas[comp]
    for m in out.values():
        m['logical'] = len(m['parties'])
        m['instance'] = sum(replicas[c] for c in m['parties'])  # integer sum
    return out


def _drawn(medium: str, diagrams: list[dict]) -> tuple[str, set[str], set[str]]:
    """How the medium is drawn, its drawn parties, and the drawn parties shown with copies."""
    kind, parties, copies = 'absent', set(), set()
    for d in diagrams:
        nodes = {n['id']: n for n in d['nodes']}
        own = {i for i, n in nodes.items() if n.get('medium') == medium}
        ends = set()
        if own:
            kind = 'node'
            for e in d['edges']:
                if e['to'] in own:
                    ends.add(e['from'])
                if e['from'] in own:
                    ends.add(e['to'])
        else:
            for e in d['edges']:
                if e.get('stands_for') == medium:
                    ends |= {e['from'], e['to']}
                    if kind == 'absent':
                        kind = 'edges'
        for i in ends:
            comp = nodes[i].get('component')
            if comp:
                parties.add(comp)
                if nodes[i].get('copies'):
                    copies.add(comp)
    return kind, parties, copies


def compare(media: dict[str, dict], diagrams: list[dict]) -> list[dict]:
    """One row per realised medium of `media` (as `by_medium` returns them) against the transcribed `diagrams`,
    sorted by instance arity (largest first), then by name."""
    rows = []
    for med, m in media.items():
        kind, drawn, copies = _drawn(med, diagrams)
        realised = set(m['parties'])
        drawn &= realised
        seam = m['instance'] >= 2
        multi = {c for c, r in m['copies'].items() if r >= 2}
        lost = []
        if not seam:
            pass
        elif m['logical'] >= 3 and (kind != 'node' or len(drawn) < m['logical']):
            lost.append('more ends')
        if seam and kind != 'node':
            lost.append('inside')
        if seam and m['instance'] > m['logical'] and not multi <= (copies & drawn):
            lost.append('more copies')
        rows.append({'medium': med, 'seam': seam, 'drawn': kind, 'logical': m['logical'], 'instance': m['instance'],
                     'parties_realised': sorted(realised), 'parties_drawn': sorted(drawn),
                     'missing': sorted(realised - drawn), 'copies_shown': sorted(copies & drawn),
                     'roles_shown': False, 'lost': lost})
    return sorted(rows, key=lambda r: (-r['instance'], r['medium']))
