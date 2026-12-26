"""Figure specifications for Adoption Mechanics, built from the frozen results.

Every plotted number is parsed from the results file, so a figure cannot drift from the executed code. A
specification is a plain dict (id, height, margins, axes X, Y and optional R, and a list of elements); the
shared canvas engine draws it for the posts and tools/svg.py for the repository. A figure laid out as a table
(table) has no axes: x runs from 0 to 100 across the width and y counts rows from the bottom.

  figures(results_path) -> list of Figure(name, spec, aria, caption)
"""
import math
import re

from results import cells, number, read, rows
from svg import Figure

RESULTS = {}
FIGS = []

def section(tag):
    """The rows of one section of the results being drawn."""
    return rows(RESULTS[tag])


def base(fid, h, ml=(40, 50), mr=(14, 16), mt=24, mb=42):
    """An empty specification: id, height, margins (narrow, wide) and no elements yet."""
    return dict(id=fid, h=h, ml=list(ml), mr=list(mr), mt=mt, mb=mb, els=[])


def table(fid, h, rows):
    """An empty specification laid out as a table: no axes, x from 0 to 100 across the width and y from 0 at the
    bottom to `rows` at the top, so that row r (0 is the header) spans y from rows - r - 1 to rows - r."""
    s = base(fid, h, ml=(8, 8), mr=(8, 8), mt=8, mb=8)
    s['X'] = dict(lo=0.0, hi=100.0, ticks=[], title='', ntitle='')
    s['Y'] = dict(lo=0.0, hi=float(rows), ticks=[], title='', ntitle='')
    return s


def rule(s, y):
    """A thin horizontal rule across the table at height y."""
    s['els'].append(dict(t='hline', y=y, c='grid'))


LEVER_NAMES = {'pilot': 'reversible pilot', 'gate': 'one exterior gate removed', 'poll': 'blind poll',
               'champion': 'insured champion speaks first', 'decorrelate': 'decorrelated panel', 'layers': 'flatter chain'}


def _pairs_in(text):
    """Every (x, y) written as '(x, y)' in a row of the results."""
    return [(float(a), float(b)) for a, b in re.findall(r'\((-?[0-9.]+), (-?[0-9.]+)\)', text)]


def _hull(points):
    """The convex hull of the points, counter-clockwise from the leftmost, by the monotone chain."""
    pts = sorted(set(points))
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for q in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    return lower[:-1] + upper[:-1]


def _span(hull, x):
    """The lowest and highest y of a convex polygon at x."""
    ys = []
    for (x0, y0), (x1, y1) in zip(hull, hull[1:] + hull[:1]):
        if min(x0, x1) <= x <= max(x0, x1) and x0 != x1:
            ys.append(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
    return min(ys), max(ys)


def fig_cliff():
    """Part 1, Proposition 3: the running case's four gates, the hull of their ideal points, the changes every gate
    prefers from a status quo outside the hull, and the status quo inside it, where there are none (T5)."""
    rows = section('T5')
    gate_row = [r for r in rows if r.strip().startswith('gates |')][0]
    pts = _pairs_in(gate_row)
    gates, design = pts[:4], pts[4]
    outside, inside = (1.0, 0.0), (2.0, 0.2)
    status = {r.split('|')[0].strip(): r.split('|')[1].strip() for r in rows if r.strip().startswith('status quo (')}
    assert status['status quo (1.0, 0.0)'] == 'win-set nonempty' and status['status quo (2.0, 0.2)'] == 'win-set empty'
    hull = _hull(gates)
    s = base('chart-cliff', 330, ml=(40, 50))
    s['X'] = dict(lo=0.6, hi=3.0, ticks=[[1.0, '1.0'], [1.5, '1.5'], [2.0, '2.0'], [2.5, '2.5']],
                  title='how much the change alters the system', ntitle='change')
    s['Y'] = dict(lo=-0.8, hi=1.1, ticks=[[-0.5, '-0.5'], [0.0, '0'], [0.5, '0.5'], [1.0, '1.0']],
                  title='operational risk it moves', ntitle='risk')
    xs = [min(p[0] for p in hull) + i * (max(p[0] for p in hull) - min(p[0] for p in hull)) / 120 for i in range(121)]
    s['els'].append(dict(t='band', pts=[[round(x, 4)] + [round(v, 4) for v in _span(hull, x)] for x in xs], c='g', al=0.22))
    s['els'].append(dict(t='line', pts=[list(p) for p in hull + hull[:1]], c='g', w=1.5))
    radii = [math.dist(outside, g) for g in gates]
    lens = []
    left = max(g[0] - r for g, r in zip(gates, radii))
    right = min(g[0] + r for g, r in zip(gates, radii))
    for i in range(161):
        x = left + (right - left) * (1 - math.cos(math.pi * i / 160)) / 2
        if all(abs(x - g[0]) <= r + 1e-12 for g, r in zip(gates, radii)):
            lo = max(g[1] - math.sqrt(max(r * r - (x - g[0]) ** 2, 0.0)) for g, r in zip(gates, radii))
            hi = min(g[1] + math.sqrt(max(r * r - (x - g[0]) ** 2, 0.0)) for g, r in zip(gates, radii))
            if lo <= hi:
                lens.append([round(x, 4), round(lo, 4), round(hi, 4)])
    s['els'].append(dict(t='band', pts=lens, c='b', al=0.45))
    names = ['board', 'manager', 'security', 'product']
    offsets = [(-8, -8, 'right'), (-8, 8, 'right'), (8, 0, 'left'), (8, -6, 'left')]
    for (x, y), name, (dx, dy, al) in zip(gates, names, offsets):
        s['els'].append(dict(t='pt', x=x, y=y, r=4, c='ink'))
        s['els'].append(dict(t='txt', x=x, y=y, s=name, al=al, bl='middle', dx=dx, dy=dy, c='ink'))
    s['els'] += [dict(t='pt', x=outside[0], y=outside[1], r=5, c='sub', open=True),
                 dict(t='txt', x=outside[0], y=outside[1], s='status quo outside the hull', n='outside', al='left',
                      bl='middle', dy=16, c='sub'),
                 dict(t='txt', x=1.32, y=0.05, s='changes all four prefer', n='win-set', al='center', bl='middle',
                      dy=-22, c='b', b=True),
                 dict(t='pt', x=inside[0], y=inside[1], r=5, c='a'),
                 dict(t='txt', x=inside[0], y=inside[1], s='status quo inside: no change passes', n='inside',
                      al='left', bl='middle', dx=8, dy=-12, c='a', b=True),
                 dict(t='pt', x=design[0], y=design[1], r=4, c='b', open=True),
                 dict(t='txt', x=design[0], y=design[1], s='design', al='right', bl='middle', dx=-8, dy=8, c='b')]
    aria = ('The running case in the plane of concerns: the ideal points of the four gates, architecture board at '
            '(2.0, 0.5), engineering manager at (1.5, -0.5), security at (2.5, -0.2) and product at (2.2, 0.8), and the '
            'convex hull they span. From a status quo at (1.0, 0.0), outside the hull, the changes every gate prefers form '
            'a lens reaching toward the hull, and the design at (1.8, 0.1) lies in it. From a status quo at (2.0, 0.2), '
            'inside the hull, no change is preferred by every gate.')
    cap = ('The veto cliff (Proposition 3). From a status quo outside the gates\' hull, the changes all four prefer form '
           'the blue lens, and the design lies in it. Move the status quo inside the hull and the lens is empty: every '
           'direction moves it away from some gate, and no evidence about the design changes that.')
    FIGS.append(Figure('cliff', s, aria, cap))


def fig_frontier():
    """Part 1: what each lever buys, alone and all six together, as how often a review adopts a better and a worse
    design against today's review (T18)."""
    rows = [cells(r) for r in section('T18')]
    hull = [r for r in rows if r[0].startswith('status quo inside the hull')][0]
    named = {r[0]: (number(r[1]), number(r[2])) for r in rows if not r[0].startswith('status quo inside')}
    six = 'pilot+gate+poll+champion+decorrelate+layers'
    labels = {'pilot': 'Reversible pilot', 'gate': 'One gate removed', 'poll': 'Blind vote',
              'champion': 'Champion speaks first', 'decorrelate': 'Decorrelated panel', 'layers': 'Fewer hand-offs'}
    today = named['baseline']
    apart = [k for k in labels if (named[k][0] - today[0]) * (named[k][1] - today[1]) < 0]
    assert apart == ['decorrelate'], apart
    singles = sorted(labels, key=lambda k: -(named[k][0] - named[k][1]))
    order = [('Today', today)] + [(labels[k], named[k]) for k in singles] + [('All six levers', named[six]),
                                                                            ('Status quo in the hull', (number(hull[1]),
                                                                                                        number(hull[2])))]
    n = len(order)
    s = base('chart-frontier', 60 + 30 * n, ml=(132, 150), mr=(14, 18), mt=8, mb=36)
    s['X'] = dict(lo=0.0, hi=1.0, ticks=[[v, '%d%%' % round(100 * v)] for v in (0.0, 0.25, 0.5, 0.75, 1.0)],
                  title='share of reviews that adopt the design', ntitle='share adopted')
    s['Y'] = dict(lo=-0.6, hi=n + 0.6, ticks=[[n - 1 - i, lab] for i, (lab, _) in enumerate(order)], title='')
    e = s['els']
    e += [dict(t='line', pts=[[today[0], -0.5], [today[0], n - 0.5]], c='b', w=1, dash=True),
          dict(t='line', pts=[[today[1], -0.5], [today[1], n - 0.5]], c='a', w=1, dash=True),
          dict(t='pt', x=0.02, y=n + 0.2, r=4, c='b'),
          dict(t='txt', x=0.02, y=n + 0.2, s='a better design adopted', n='better adopted', al='left', bl='middle', dx=8, c='b'),
          dict(t='pt', x=0.4, y=n + 0.2, r=4, c='a'),
          dict(t='txt', x=0.4, y=n + 0.2, s='a worse design adopted', n='worse adopted', al='left', bl='middle', dx=8, c='a'),
          dict(t='txt', x=0.98, y=n + 0.2, s='dotted: today', n='dotted: today', al='right', bl='middle', c='sub')]
    for i, (lab, (g, bd)) in enumerate(order):
        y = n - 1 - i
        if g == 0 and bd == 0:
            e += [dict(t='pt', x=0.0, y=y, r=5, c='g'),
                  dict(t='txt', x=0.0, y=y, s='nothing passes, better or worse', n='nothing passes', al='left',
                       bl='middle', dx=10, c='sub', b=True)]
            continue
        e += [dict(t='line', pts=[[bd, y], [g, y]], c='g', w=3),
              dict(t='pt', x=bd, y=y, r=5, c='a'), dict(t='pt', x=g, y=y, r=5, c='b'),
              dict(t='txt', x=g, y=y, s='%d%%' % round(100 * g), al='left', bl='middle', dx=8, c='b', b=True),
              dict(t='txt', x=bd, y=y, s='%d%%' % round(100 * bd), al='right', bl='middle', dx=-8, c='a')]
    aria = ('How often a review adopts a better and a worse design: today, with each lever alone, with all six, and '
            'with the status quo inside the approvers\' hull. ' +
            ' '.join('%s: better %d%%, worse %d%%.' % (lab, round(100 * g), round(100 * bd)) for lab, (g, bd) in order))
    cap = ("What each choice buys. Blue is how often a review adopts a better design, red how often it adopts a worse "
           "one, and the dotted lines mark today's %d%% and %d%%. Five levers move both dots the same way. Only the "
           "decorrelated panel moves them apart, which is why every widest gap includes it. All six together keep a "
           "better design near %d%% and cut a worse one to %d%%. With the status quo inside the approvers' hull, "
           "nothing passes." % (round(100 * today[0]), round(100 * today[1]), round(100 * named[six][0]),
                                round(100 * named[six][1])))
    FIGS.append(Figure('frontier', s, aria, cap))


def fig_correlation():
    """Part 2: how often stronger models share a mistake, overall and within question difficulty (T13, T19)."""
    series = {'MMLU': [cells(r) for r in section('T13') if not r.strip().startswith('5 strata')]}
    for r in section('T19'):
        c = cells(r)
        if len(c) > 3:
            series.setdefault(c[0], []).append(c[1:])
    colors = {'MMLU': 'b', 'GPQA': 'a', 'MMLU-Pro': 'c'}
    xs = [1, 2, 3, 4, 5]
    lines = {n: ([number(r[4]) for r in series[n]], [number(r[5]) for r in series[n]]) for n in ('MMLU', 'GPQA', 'MMLU-Pro')}
    top = max(max(v[0]) for v in lines.values())
    s = base('chart-correlation', 340, ml=(36, 44), mr=(62, 74))
    s['X'] = dict(lo=0.7, hi=5.3, ticks=[[1, 'weakest'], [2, '2nd'], [3, '3rd'], [4, '4th'], [5, 'strongest']],
                  title='fifth of model pairs, by accuracy', ntitle='fifth of pairs')
    s['Y'] = dict(lo=0.0, hi=5 * math.ceil(top / 5), ticks=[[v, '%d' % v] for v in range(0, 5 * math.ceil(top / 5) + 1, 5)],
                  title='odds the two models share a mistake, against independent errors', ntitle='odds of a shared mistake')
    e = s['els']
    e.append(dict(t='hline', y=1.0, c='g', w=1, dash=True))
    for name in ('MMLU', 'GPQA', 'MMLU-Pro'):
        pooled, within = lines[name]
        e.append(dict(t='line', pts=[[x, v] for x, v in zip(xs, within)], c='g', w=1.5, dash=True, mk=2.5))
        e.append(dict(t='line', pts=[[x, v] for x, v in zip(xs, pooled)], c=colors[name], w=2.5, mk=3.5))
        e.append(dict(t='txt', x=5, y=pooled[-1], s=name, n=name, al='left', bl='middle', dx=8, c=colors[name], b=True))
    e.append(dict(t='txt', x=0.8, y=2.2, s='gray: compared on questions of similar difficulty', n='gray: same difficulty',
                  al='left', bl='bottom', c='g'))
    aria = ('Odds that two language models make the same mistake, against independent errors, by fifth of model pairs '
            'ordered by accuracy, on three benchmarks from Stanford HELM. ' + ' '.join(
                '%s, all questions: %s. Questions of similar difficulty: %s.' % (
                    n, ', '.join('%.2f' % v for v in lines[n][0]), ', '.join('%.2f' % v for v in lines[n][1]))
                for n in ('MMLU', 'GPQA', 'MMLU-Pro')))
    cap = ('What stronger models share. The better two models are, the likelier they make the same mistake: for the '
           'strongest fifth of pairs the odds are %.0f, %.0f and %.0f times those of independent errors on three benchmarks. '
           'Compared on questions of similar difficulty, the gray lines, most of that disappears: hard questions are hard '
           'for every model. What remains for the strongest pairs, %.1f to %.1f times, lies beyond difficulty: shared blind '
           'spots, or item and subject structure a richer null would absorb.'
           % (lines['MMLU'][0][-1], lines['GPQA'][0][-1], lines['MMLU-Pro'][0][-1],
              min(v[1][-1] for v in lines.values()), max(v[1][-1] for v in lines.values())))
    FIGS.append(Figure('correlation', s, aria, cap))


def fig_lifecycle():
    """Part 1: where reviews of a better and a worse design end, in each of four settings (T26)."""
    names = {'groups decide apart': 'Groups decide apart', 'the groups meet in one room': 'One room',
             'one room, the champion speaks first': 'One room, champion first',
             "one room, the champion speaks first, the status quo among the approvers' priorities":
                 'Status quo among priorities, champion first'}
    data = {}
    for r in section('T26'):
        c = cells(r)
        if c[0] in names and len(c) == 6:
            data[(c[0], c[1].split()[0])] = [number(v.split()[-1]) for v in c[2:6]]
    stages = [('stopped in the team review', 'g'), ('lost in the hand-off', 'd'), ('stopped at the approvals', 'e')]

    def pc(v):
        return '%.0f%%' % (100 * v)
    order = list(names)
    n = 3 * len(order)
    s = base('chart-lifecycle', 70 + 22 * n, ml=(84, 96), mr=(14, 18), mt=8, mb=36)
    s['X'] = dict(lo=0.0, hi=1.0, ticks=[[v, '%d%%' % round(100 * v)] for v in (0.0, 0.25, 0.5, 0.75, 1.0)],
                  title='share of reviews', ntitle='share')
    ticks, e = [], s['els']
    for k, key in enumerate(order):
        top = n - 3 * k
        e.append(dict(t='txt', x=0.0, y=top - 0.45, s=names[key], al='left', bl='middle', c='ink', b=True))
        for r, kind in ((1, 'better'), (2, 'worse')):
            y = top - r - 0.5
            ticks.append([y, '%s design' % kind])
            x0 = 0.0
            for v, (_, col) in zip(data[(key, kind)][:3] + [data[(key, kind)][3]], stages + [('adopted', 'b' if kind == 'better' else 'a')]):
                if v > 0:
                    e.append(dict(t='rect', x0=x0, x1=x0 + v, y0=y - 0.36, y1=y + 0.36, c=col, al=0.85 if col in 'ab' else 0.55))
                    if v >= 0.08:
                        e.append(dict(t='txt', x=x0 + v / 2, y=y, s=pc(v), al='center', bl='middle', c='ink'))
                x0 += v
    s['Y'] = dict(lo=0.0, hi=n + 1.2, ticks=ticks, title='')
    key_items = stages + [('adopted', 'b')]
    for idx, (lab, col) in enumerate(key_items):
        x = (0.0, 0.25, 0.49, 0.72)[idx]
        e += [dict(t='rect', x0=x, x1=x + 0.025, y0=n + 0.55, y1=n + 0.95, c=col, al=0.85 if col == 'b' else 0.55),
              dict(t='txt', x=x + 0.03, y=n + 0.75, s=lab if lab != 'adopted' else 'adopted (red: worse)',
                   n=lab.split()[-1], al='left', bl='middle', c='sub')]
    aria = ('Where reviews of a better and a worse design end, in four settings. ' + ' '.join(
        '%s, %s design: stopped in the team review %s, lost in the hand-off %s, stopped at the approvals %s, adopted %s.'
        % ((names[key], kind) + tuple(pc(v) for v in data[(key, kind)])) for key in order for kind in ('better', 'worse')))
    apart = data[('groups decide apart', 'better')]
    cap = ("Where designs die. Each bar is all the reviews of one design: gray is where the team review stopped it, orange "
           "the managers' hand-off, purple the approvals, and the end of the bar is adoption. Most failures end in the team "
           "review. With groups deciding apart, %s of reviews of a better design stop there. The "
           "approvals stop a design only when the status quo sits among their priorities, and then they stop every one, "
           "better or worse." % pc(apart[0]))
    FIGS.append(Figure('lifecycle', s, aria, cap))


def fig_upgrade():
    """Part 2: four measured tiers of models, how often one model and a large panel of them are wrong, and how alike
    their mistakes are (T12)."""
    tiers = []
    for r in section('T12'):
        c = cells(r)
        if c[0].startswith('tier '):
            assert c[3].startswith('mean error') and c[4].startswith('latent rho') and c[7].startswith('floor'), c
            tiers.append([float(c[3].split()[-1]), float(c[4].split()[-1]), float(c[7].split()[-1])])
    assert all(b[0] < a[0] and b[2] < a[2] for a, b in zip(tiers, tiers[1:])), 'every measured upgrade lowers both'

    def pc(v):
        return '%.0f%%' % (100 * v)
    xs = [1, 2, 3, 4]
    s = base('chart-upgrade', 320, ml=(40, 48), mr=(120, 170))
    s['X'] = dict(lo=0.7, hi=4.3, ticks=[[1, 'weakest'], [2, '2nd'], [3, '3rd'], [4, 'strongest']],
                  title='tier of measured models, by accuracy', ntitle='tier')
    s['Y'] = dict(lo=0.0, hi=0.5, ticks=[[v, '%d%%' % round(100 * v)] for v in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5)],
                  title='questions answered wrong', ntitle='wrong')
    e = s['els']
    e.append(dict(t='band', pts=[[x, t[2], t[0]] for x, t in zip(xs, tiers)], c='b', al=0.12))
    e.append(dict(t='line', pts=[[x, t[0]] for x, t in zip(xs, tiers)], c='g', w=2.5, mk=3.5))
    e.append(dict(t='line', pts=[[x, t[2]] for x, t in zip(xs, tiers)], c='b', w=2.5, mk=3.5))
    e.append(dict(t='txt', x=4, y=tiers[-1][0], s='one model', al='left', bl='bottom', dx=8, dy=-2, c='g', b=True))
    e.append(dict(t='txt', x=4, y=tiers[-1][2], s='a large panel of them', n='large panel', al='left', bl='top', dx=8, dy=2,
                  c='b', b=True))
    for x, t in zip(xs, tiers):
        e.append(dict(t='txt', x=x, y=t[0], s='mistakes alike: %.2f' % t[1], n='%.2f' % t[1], al='center', bl='bottom',
                      dy=-10, c='sub'))
    aria = ('Four tiers of measured models, weakest to strongest. How often one model is wrong: %s. How often a large '
            'panel of them is wrong: %s. How alike their mistakes are, as a latent correlation: %s.' % (
                ', '.join(pc(t[0]) for t in tiers), ', '.join(pc(t[2]) for t in tiers),
                ', '.join('%.2f' % t[1] for t in tiers)))
    cap = ('Where an upgrade takes a panel. Stronger models are wrong less often, and so is a large panel of them: every '
           'measured upgrade lowered both. The shaded gap is all that voting buys, and it stays thin, because the models\' '
           'mistakes grow more alike as they improve, from %.2f to %.2f. A large panel of the strongest tier is wrong on '
           '%s of questions, one of its models on %s.' % (tiers[0][1], tiers[-1][1], pc(tiers[-1][2]), pc(tiers[-1][0])))
    FIGS.append(Figure('upgrade', s, aria, cap))


def fig_reading():
    """Part 3: how often a model uses the decisive fact, read whole or in parts, for local and relational facts (T29)."""
    rows = {}
    for r in section('T29'):
        c = cells(r)
        if c[0] == 'depth 0.3':
            rows[(c[1].split()[0], c[2].split()[1])] = [number(v) for v in c[4:8]]
    xs = [1, 2, 3, 4]
    s = base('chart-reading', 320, ml=(40, 48), mr=(110, 170))
    s['X'] = dict(lo=0.7, hi=4.3, ticks=[[1, 'whole'], [2, '2 parts'], [3, '4 parts'], [4, '8 parts']],
                  title='how the document is read, each part in its own call', ntitle='read in')
    s['Y'] = dict(lo=0.0, hi=1.0, ticks=[[0.0, '0%'], [0.25, '25%'], [0.5, '50%'], [0.75, '75%'], [1.0, '100%']],
                  title='chance the model uses the decisive fact', ntitle='fact used')
    e = s['els']
    loc, rel = rows[('local', '1.00')], rows[('relational', '1.00')]
    assert loc[3] > loc[0] and rel[3] < rel[0]
    e.append(dict(t='line', pts=[[x, y] for x, y in zip(xs, loc)], c='b', w=2.5, mk=3.5))
    e.append(dict(t='line', pts=[[x, y] for x, y in zip(xs, rel)], c='a', w=2.5, mk=3.5))
    e.append(dict(t='txt', x=4, y=loc[3], s='a fact in one place', n='one place', al='left', bl='middle', dx=8, c='b', b=True))
    e.append(dict(t='txt', x=4, y=rel[3], s='a fact across two passages', n='two passages', al='left', bl='middle', dx=8,
                  c='a', b=True))
    aria = ('The chance a model uses the decisive fact of a design document that fills its context window, read whole or '
            'in 2, 4 or 8 overlapping parts. A fact in one place: %s. A fact that needs two distant passages: %s.' % (
                ', '.join('%.0f%%' % (100 * v) for v in loc), ', '.join('%.0f%%' % (100 * v) for v in rel)))
    cap = ('Reading in parts helps local facts and loses facts that span the document. Read in more parts, a model uses a fact in one place more often, %.0f%% '
           'whole and %.0f%% in eight parts, and a fact that spans two distant passages less often, %.0f%% and %.0f%%, '
           'because the two passages rarely land in the same part. The same holds at every document length and recall '
           'curve tried.' % (100 * loc[0], 100 * loc[3], 100 * rel[0], 100 * rel[3]))
    FIGS.append(Figure('reading', s, aria, cap))


def fig_region():
    """Part 3: every combination of instruments on the two numbers of the series (T34)."""
    pts = []
    for r in section('T34'):
        c = cells(r)
        if c[0] != 'region' or c[1] != 'pilot team first':
            continue
        reading, combining, debate, critic = c[2].split(' + ')
        stage = 3 if critic != 'no critic' else 2 if reading != 'no reading' else 1 if debate != 'no debate' else 0
        pts.append([c[2], number(c[3].split()[-1]), number(c[4].split()[-1]), stage])
    def widest(k):
        ix = [i for i, p in enumerate(pts) if p[3] <= k]
        return max(ix, key=lambda i: pts[i][1] - pts[i][2])
    marks = [widest(k) for k in range(4)]
    best = pts[marks[3]]
    assert 'verified critic' in best[0] and 'debate first' in best[0]
    def pc(v):
        return '%.0f%%' % (100 * v)
    table = {p[0]: (p[1], p[2]) for p in pts}

    def combo(reading='no reading', rule='groups apart', debate='no debate', critic='no critic'):
        return table[' + '.join((reading, rule, debate, critic))]
    order = [('The meeting alone', combo()),
             ('Agreement mediator', combo(rule='agreement mediator')),
             ('Pooled by reliability', combo(rule='pooled by reliability')),
             ('Debate heard first', combo(debate='debate first')),
             ('Debate heard after', combo(debate='debate after')),
             ('Model reads in parts', combo(reading='reading in parts')),
             ('Verified critic', combo(critic='verified critic')),
             ('Contrarian critic', combo(critic='contrarian critic')),
             ('Reader, debate and critic', (best[1], best[2]))]
    alone = order[0][1]
    n = len(order)
    s = base('chart-region', 60 + 30 * n, ml=(150, 168), mr=(14, 18), mt=8, mb=36)
    s['X'] = dict(lo=0.0, hi=1.0, ticks=[[v, '%d%%' % round(100 * v)] for v in (0.0, 0.25, 0.5, 0.75, 1.0)],
                  title='share of reviews that adopt the design', ntitle='share adopted')
    s['Y'] = dict(lo=-0.6, hi=n + 0.6, ticks=[[n - 1 - i, lab] for i, (lab, _) in enumerate(order)], title='')
    e = s['els']
    e += [dict(t='line', pts=[[alone[0], -0.5], [alone[0], n - 0.5]], c='b', w=1, dash=True),
          dict(t='line', pts=[[alone[1], -0.5], [alone[1], n - 0.5]], c='a', w=1, dash=True),
          dict(t='pt', x=0.02, y=n + 0.2, r=4, c='b'),
          dict(t='txt', x=0.02, y=n + 0.2, s='a better design adopted', n='better adopted', al='left', bl='middle', dx=8, c='b'),
          dict(t='pt', x=0.4, y=n + 0.2, r=4, c='a'),
          dict(t='txt', x=0.4, y=n + 0.2, s='a worse design adopted', n='worse adopted', al='left', bl='middle', dx=8, c='a'),
          dict(t='txt', x=0.98, y=n + 0.2, s='dotted: the meeting alone', n='dotted: alone', al='right', bl='middle', c='sub')]
    for i, (lab, (g, bd)) in enumerate(order):
        y = n - 1 - i
        if g == 0 and bd == 0:
            e += [dict(t='pt', x=0.0, y=y, r=5, c='g'),
                  dict(t='txt', x=0.0, y=y, s='blocks everything, better or worse', n='blocks everything', al='left',
                       bl='middle', dx=10, c='sub', b=True)]
            continue
        e += [dict(t='line', pts=[[bd, y], [g, y]], c='g', w=3),
              dict(t='pt', x=bd, y=y, r=5, c='a'), dict(t='pt', x=g, y=y, r=5, c='b'),
              dict(t='txt', x=g, y=y, s='%d%%' % round(100 * g), al='left', bl='middle', dx=8, c='b', b=True),
              dict(t='txt', x=bd, y=y, s='%d%%' % round(100 * bd), al='right', bl='middle', dx=-8, c='a')]
    aria = ('How often the running review adopts a better and a worse design with each instrument, and with the best '
            'combination. ' + ' '.join('%s: better %d%%, worse %d%%.' % (lab, round(100 * g), round(100 * bd))
                                       for lab, (g, bd) in order))
    cap = ('What each instrument buys. Blue is how often the review adopts a better design, red how often a worse one, and '
           'the dotted lines mark the meeting alone, %s and %s. Most instruments move both dots: a verified critic lifts '
           'better designs to %s but lets worse ones through %s of the time, and a contrarian critic blocks everything. '
           'Together, a model reading in parts, a debate heard first and a verified critic reach %s against %s.'
           % (pc(alone[0]), pc(alone[1]), pc(combo(critic='verified critic')[0]), pc(combo(critic='verified critic')[1]),
              pc(best[1]), pc(best[2])))
    FIGS.append(Figure('region', s, aria, cap))


def fig_instruments():
    """Part 3: adoption as instruments are added one at a time, for each way the groups combine (T34)."""
    pts = {}
    for r in section('T34'):
        c = cells(r)
        if c[0] == 'region' and c[1] == 'pilot team first':
            pts[c[2]] = (number(c[3].split()[-1]), number(c[4].split()[-1]))
    rules = ['groups apart', 'agreement mediator', 'pooled by reliability']
    path = [('no reading', 'no debate', 'no critic'), ('no reading', 'debate first', 'no critic'),
            ('reading in parts', 'debate first', 'no critic'), ('reading in parts', 'debate first', 'verified critic')]
    stages = [[list(pts[' + '.join((r, rule, d, c))]) for rule in rules] for r, d, c in path]
    s0, s1, s2, s3 = stages
    spread = [max(v[0] for v in st) - min(v[0] for v in st) for st in stages]
    assert spread[0] > spread[1] > spread[2] > spread[3], 'the combining rules converge as instruments are added'

    def pc(v):
        return '%.0f%%' % (100 * v)

    def span(k, m):
        lo, hi = min(v[m] for v in stages[k]), max(v[m] for v in stages[k])
        return pc(lo) if pc(lo) == pc(hi) else '%s to %s' % (pc(lo), pc(hi))
    s = base('chart-instruments', 320, ml=(40, 46), mr=(16, 24))
    s['X'] = dict(lo=0.0, hi=3.0, ticks=[[0, 'meeting alone'], [1, '+ debate'], [2, '+ reader'], [3, '+ verified critic']],
                  title='instruments heard before the vote, added one at a time', ntitle='instruments added')
    s['Y'] = dict(lo=0.0, hi=1.0, ticks=[[0.0, '0%'], [0.25, '25%'], [0.5, '50%'], [0.75, '75%'], [1.0, '100%']],
                  title='designs adopted', ntitle='adopted')
    for j, col in enumerate(('g', 'd', 'b')):
        s['els'].append(dict(t='line', pts=[[k, stages[k][j][1]] for k in range(4)], c='a', w=1, mk=2, dash=True))
        s['els'].append(dict(t='line', pts=[[k, stages[k][j][0]] for k in range(4)], c=col, w=2.5, mk=3.5))
    for j, (name, col, dy) in enumerate((('apart', 'g', 12), ('agreement', 'd', -12), ('reliability', 'b', -12))):
        s['els'].append(dict(t='txt', x=0, y=s0[j][0], s=name, al='left', bl='middle', dx=8, dy=dy, c=col, b=True))
    s['els'].append(dict(t='txt', x=3, y=max(v[0] for v in s3), s='better designs: the three rules meet', n='better: rules meet', al='right', bl='bottom', dy=-8, c='ink'))
    s['els'].append(dict(t='txt', x=0, y=max(v[1] for v in s0), s='worse designs, all three rules (red, dashed)', n='worse, dashed',
                         al='left', bl='bottom', dx=8, dy=-10, c='a'))
    aria = ('How often a better and a worse design are adopted as instruments heard before the vote are added one at a '
            'time, for each of three ways the groups combine their views. Meeting alone: better designs %s, %s and %s, and '
            'worse %s, %s and %s. With a debate heard first, better %s and worse %s. With a reader added, better %s and '
            'worse %s. With a verified critic, better %s and worse %s.' % (
                pc(s0[0][0]), pc(s0[1][0]), pc(s0[2][0]), pc(s0[0][1]), pc(s0[1][1]), pc(s0[2][1]), span(1, 0), span(1, 1),
                span(2, 0), span(2, 1), span(3, 0), span(3, 1)))
    cap = ('Instruments take over the meeting, one group at a time. Without instruments, how the groups combine their views '
           'moves adoption of a better design from %s to %s. A debate heard first outweighs the two weaker groups but not the '
           'pilot team, so the rules still differ, %s. The reader and the verified critic add evidence until it outweighs '
           'every member, and the three rules converge on %s better against %s worse. Every instrument here is heard '
           'before the vote, the protocol\'s fallback. With answers recorded first and the instrument pooled by the '
           'tally\'s exact likelihood, a review is right at least as often as either alone.' % (
               pc(min(v[0] for v in s0)), pc(max(v[0] for v in s0)), span(1, 0), span(3, 0), span(3, 1)))
    FIGS.append(Figure('instruments', s, aria, cap))


def fig_capture():
    """Part 3, Proposition 7: what an AI verdict heard first does to the review, zone by zone along its accuracy,
    against answers recorded first and the verdict pooled after them by the tally's exact likelihood (T37, T59)."""
    n, p, rho = 15, 0.30, 0.25
    row = [cells(r) for r in section('T37') if r.strip()[:4] == '%.2f' % p and number(cells(r)[1]) == rho][0]
    pmaj = number(row[3])
    q = 1 - p
    room = 1 - pmaj
    pooled = {number(cells(r)[1]): number(cells(r)[5]) for r in section('T59') if number(cells(r)[0]) == rho}

    def pc(v):
        return '%.1f%%' % (100 * v) if round(100 * v, 1) != round(100 * v) else '%.0f%%' % (100 * v)
    s = base('chart-capture', 230, ml=(10, 14), mr=(10, 14), mt=10, mb=42)
    s['X'] = dict(lo=0.5, hi=1.0, ticks=[[0.5, '50%'], [0.6, '60%'], [0.7, '70%'], [0.8, '80%'], [0.9, '90%'],
                                       [1.0, '100%']], title='how often the AI verdict is right', ntitle='AI right')
    s['Y'] = dict(lo=0.0, hi=2.4, ticks=[], title='', ntitle='')
    s['els'] += [dict(t='rect', x0=0.5, x1=q, y0=1.1, y1=1.7, c='g', al=0.15),
                 dict(t='rect', x0=q, x1=room, y0=1.1, y1=1.7, c='a', al=0.25),
                 dict(t='rect', x0=room, x1=1.0, y0=1.1, y1=1.7, c='b', al=0.18),
                 dict(t='rect', x0=0.5, x1=1.0, y0=0.1, y1=0.7, c='b', al=0.18),
                 dict(t='line', pts=[[q, 1.1], [q, 2.4]], c='sub', w=1, dash=True),
                 dict(t='line', pts=[[room, 1.1], [room, 2.4]], c='sub', w=1, dash=True),
                 dict(t='txt', x=q, y=2.25, s='one reviewer: %s' % pc(q), n=pc(q), al='right', bl='middle', dx=-5, c='sub'),
                 dict(t='txt', x=room, y=2.25, s='the room alone: %s' % pc(room), n=pc(room), al='left', bl='middle', dx=5,
                      c='sub'),
                 dict(t='txt', x=0.5, y=1.9, s='AI heard first', al='left', bl='middle', dx=2, b=True),
                 dict(t='txt', x=0.5, y=0.9, s='Answers recorded first, AI pooled after', n='Recorded first, pooled', al='left', bl='middle', dx=2, b=True),
                 dict(t='txt', x=(0.5 + q) / 2, y=1.4, s='ignored in a blind vote: right %s' % pc(room), n='ignored', al='center',
                      bl='middle', c='ink'),
                 dict(t='txt', x=(q + room) / 2, y=1.4, s='copied: worse', n='worse', al='center', bl='middle', c='a',
                      b=True),
                 dict(t='txt', x=(room + 1.0) / 2, y=1.4, s='copied: as good as the AI', n='= AI', al='center',
                      bl='middle', c='b', b=True),
                 dict(t='txt', x=0.75, y=0.4, s='at least as good as either: right %s with an AI at 75%%, %s at 90%%' % (pc(pooled[0.75]), pc(pooled[0.9])),
                      n='%s, %s' % (pc(pooled[0.75]), pc(pooled[0.9])), al='center', bl='middle', c='b', b=True)]
    aria = ('How often a review of %d members, each right %s of the time with errors correlated at %s, is right, '
            'against how often an AI verdict is right. Heard first, the verdict is ignored up to %s, where the review is '
            'right %s of the time. Above it every member follows the verdict and the review is right exactly as often as '
            'the verdict, which is worse than the room between %s and %s. With answers recorded first and the verdict pooled '
            'after them at the room\'s true weight, the review is at least as good as both, and better unless one of them is strong enough to decide alone, which here means any verdict right between about 56%% and 99%% of the time: right %s with a verdict right 75%% of the time and '
            '%s with one right 90%%.' % (n, pc(q), rho, pc(q), pc(room), pc(q), pc(room), pc(pooled[0.75]), pc(pooled[0.9])))
    cap = ('Who speaks first (Proposition 7). Heard first, an AI verdict is ignored by a blind vote until it is surer than '
           'one reviewer, though in a vote taken in order even a weaker one gives the first voice a head start '
           '(Corollary 3). Above one reviewer, '
           'everyone copies it, and the review becomes exactly as good as the AI: worse than the room between %s and '
           '%s, better above. With answers recorded first and the AI pooled after them at the room\'s true weight, the review '
           'does at least as well as both, and better unless one of them is strong enough to decide alone, which here means any AI right between about 56%% and 99%% of the time: %s with an AI right 75%% of the time, %s with one right 90%%.' % (pc(q), pc(room), pc(pooled[0.75]),
                                                                                   pc(pooled[0.9])))
    FIGS.append(Figure('capture', s, aria, cap))


def fig_energy():
    """Part 4, Proposition 9: disagreements each kind of review must settle against what a quarter holds, and how
    often it decides right, by number of pieces (T39, T41). The post draws the grid key as a table; the
    repository draws the same table from the elements."""
    pieces = (1, 2, 4, 8)
    rows = {}
    for r in section('T41'):
        c = cells(r)
        if len(c) == 6:
            rows[(c[0], int(c[1]))] = dict(plus=number(c[2]), minus=number(c[3]), settle=number(c[4]),
                                           weeks=number(c[5]))
    meet = {p: rows[('meeting', p)] for p in pieces}
    fact = {p: rows[('protocol, 2 holders of the fact', p)] for p in pieces}
    const = [cells(r) for r in section('T39') if cells(r)[0] == 'constants'][0]
    k = {c.split()[0]: number(c.split()[-1]) for c in const[1:]}
    window = k['window']

    def pc(v):
        return '%.0f%%' % (100 * v)

    def verdict(v):
        """What the review does: adopts a better and a worse design how often, or stalls when it adopts neither."""
        if v['plus'] < 0.005 and v['minus'] < 0.005:
            return 'stalls: adopts nothing'
        return 'adopts %s better, %s worse' % (pc(v['plus']), pc(v['minus']))
    fits = int(round(window / k['settlement']))
    names = {1: 'Whole design', 2: '2 pieces', 4: '4 pieces', 8: '8 pieces'}
    nrows = len(pieces) + 1.5
    s = table('chart-energy', 400, nrows)
    s['grid'] = dict(window=window, fits=fits,
                     rows=[dict(label=names[p],
                                meeting=dict(say=verdict(meet[p]), settle=meet[p]['settle']),
                                protocol=dict(say=verdict(fact[p]), settle=fact[p]['settle']))
                           for p in pieces])
    top = nrows
    s['els'] += [dict(t='txt', x=18, y=top - 0.35, s='The meeting', b=True, bl='middle'),
                 dict(t='txt', x=18, y=top - 0.7, s='everyone settles with everyone', c='sub', bl='middle'),
                 dict(t='txt', x=59, y=top - 0.35, s='The Residual Protocol', b=True, bl='middle'),
                 dict(t='txt', x=59, y=top - 0.7, s='two people who hold the fact', c='sub', bl='middle')]
    step, size, per_row = 1.0, 0.72, 26
    for r, p in enumerate(pieces, start=1):
        y = top - r
        rule(s, y)
        s['els'].append(dict(t='txt', x=1, y=y - 0.45, s=names[p], c='sub', bl='middle'))
        for x0, v in ((18, meet[p]), (59, fact[p])):
            n, say = v['settle'], verdict(v)
            stalled, over = say.startswith('stalls'), n > fits
            s['els'].append(dict(t='txt', x=x0, y=y - 0.2, s=say, c='g' if stalled else 'b', b=True, bl='middle'))
            filled = min(fits, int(round(n)))
            for d in range(fits):
                cx, cy = x0 + (d % per_row) * step, y - 0.38 - (d // per_row) * 0.12
                s['els'].append(dict(t='rect', x0=cx, x1=cx + size, y0=cy, y1=cy - 0.08,
                                     c=('a' if over else 'b') if d < filled else 'grid'))
            text = 'under 1 disagreement' if n < 1 else '%d disagreement%s' % (round(n), '' if round(n) == 1 else 's')
            if over:
                text += ', %d more than a quarter holds' % round(n - fits)
            s['els'].append(dict(t='txt', x=x0, y=y - 0.78, s=text, c='a' if over else 'sub', b=over, bl='middle'))
    rule(s, 0.5)
    s['els'].append(dict(t='txt', x=1, y=0.25, s='Adopts: how often a better and a worse design pass. Dots: disagreements on a sound design. Box: one quarter, %d.' % fits, c='sub', bl='middle'))
    aria = ('How often a review adopts a better and a worse design, and how many disagreements people must settle on a sound design, as '
            'the design is split into 1, 2, 4 or 8 pieces. A %.0f-week quarter fits %d. The meeting: %s, %s, %s and %s, '
            'with %.0f, %.0f, %.0f and %.0f disagreements. The Residual Protocol: %s, %s, %s and %s, with at most %.1f.'
            % tuple([window, fits] + [verdict(meet[p]) for p in pieces] + [meet[p]['settle'] for p in pieces]
                    + [verdict(fact[p]) for p in pieces] + [fact[8]['settle']]))
    cap = ('What the review costs (Proposition 9). Each dot is a disagreement someone must settle, and each box holds '
           'one quarter. Split a design, and the meeting must settle every pair of opinions until it overflows the '
           'quarter and stalls, adopting nothing. The Residual Protocol asks only the people who hold the facts: a dot or '
           'two, and it still tells better from worse.')
    FIGS.append(Figure('energy', s, aria, cap))


def fig_iesg():
    """Part 4: the decision window measured on the IESG's ballots (T44): the share of ballots approved and the median
    days to approval against the number of blocking objections, with the two laws fitted by maximum likelihood."""
    obj, period, laws = [], None, {}
    for r in section('T44'):
        c = cells(r)
        if c[0] == 'objections':
            obj.append(dict(k=int(c[1]), n=int(c[2]), share=number(c[3]), se=number(c[4]), geo=number(c[5]),
                            dead=number(c[6]), days=number(c[8])))
        elif c[0] == 'period' and period is None:
            period = int(c[3])
        elif c[0] == 'law' and c[2] == '2008' and c[3] == '2024':
            laws[c[1]] = number(c[6])
    ks = [o['k'] for o in obj]
    label = ['%d+' % k if k == ks[-1] else '%d' % k for k in ks]
    s = base('chart-iesg', 360, ml=(44, 52), mr=(48, 56))
    s['X'] = dict(lo=-0.4, hi=7.4, ticks=[[k, lb] for k, lb in zip(ks, label)],
                  title='directors holding a blocking DISCUSS on the ballot', ntitle='blocking objections')
    s['Y'] = dict(lo=0.75, hi=1.0, ticks=[[v, '%.0f%%' % (100 * v)] for v in (0.75, 0.8, 0.85, 0.9, 0.95, 1.0)],
                  title='ballots approved (axis from 75%)', ntitle='approved', col='a')
    s['R'] = dict(lo=0, hi=300, ticks=[[v, '%d d' % v] for v in (0, 100, 200, 300)],
                  title='median days to approval', ntitle='days', col='b')
    e = s['els']
    e.append(dict(t='line', pts=[[o['k'], o['geo']] for o in obj], c='c', w=2))
    e.append(dict(t='line', pts=[[o['k'], o['dead']] for o in obj], c='sub', w=1.5, dash=True))
    for o in obj:
        e.append(dict(t='line', pts=[[o['k'], round(o['share'] - 2 * o['se'], 4)],
                                     [o['k'], round(min(1.0, o['share'] + 2 * o['se']), 4)]], c='a', w=1.5))
        e.append(dict(t='pt', x=o['k'], y=o['share'], r=4, c='a'))
    e.append(dict(t='line', pts=[[o['k'], o['days']] for o in obj], c='b', w=2.5, mk=3, ax='R'))
    e.append(dict(t='txt', x=-0.2, y=0.905, s='dots: approved, with two standard errors', n='dots: approved', al='left',
                  bl='middle', c='a', b=True))
    e.append(dict(t='txt', x=-0.2, y=0.89, s='solid: the same share per objection, %.1f%% kept' % (100 * laws['geometric']),
                  n='solid: same share', al='left', bl='middle', c='c', b=True))
    e.append(dict(t='txt', x=-0.2, y=0.875, s='dashed: a deadline, exponential settlements', n='dashed: deadline', al='left', bl='middle',
                  c='sub'))
    e.append(dict(t='txt', x=ks[-1], y=obj[-1]['days'], s='days to approval', n='days', al='right', bl='bottom', dx=-8,
                  dy=-6, c='b', b=True, ax='R'))
    aria = ('IESG Approve ballots on drafts, 2008 to 2024, %s ballots, by the number of directors holding a blocking '
            'DISCUSS. Share approved: %s. The same share kept per objection, fitted, predicts: %s. A hard deadline with exponential settlements, fitted, predicts: '
            '%s. Median days from ballot to approval: %s.'
            % (format(period, ','), ', '.join('%.1f%% at %s' % (100 * o['share'], lb) for lb, o in zip(label, obj)),
               ', '.join('%.1f%%' % (100 * o['geo']) for o in obj), ', '.join('%.1f%%' % (100 * o['dead']) for o in obj),
               ', '.join('%d' % o['days'] for o in obj)))
    cap = ('Each objection costs time first and the design later. On %s IESG ballots from 2008 to 2024, approval falls '
           'from %.0f%% with no blocking DISCUSS to %.0f%% with %s. The median wait for approval rises from %d to %d '
           'days. The same small share lost at every objection (solid), the law of memoryless patience and of objections '
           'fatal one by one, fits. A hard deadline with exponential settlements (dashed) spares the first few objections '
           'and then collapses, and the ballots reject it. Drawn with the board\'s wide settlement times, a deadline '
           'fits as well. The approval axis starts at 75%%.'
           % (format(period, ','), 100 * obj[0]['share'], 100 * obj[-1]['share'], 'seven or more', obj[0]['days'],
              obj[-1]['days']))
    FIGS.append(Figure('iesg', s, aria, cap))


def fig_clocks():
    """Part 4: the two clocks of a review (T45): the chance a review consulting g groups decides in time, against a
    hard deadline and against memoryless patience of the same mean. The IESG's share per objection is left out: it is
    measured per director's objection, and the chart counts pairs of groups."""
    rows = [cells(r) for r in section('T45') if cells(r)[0] == 'groups']
    halves = {cells(r)[1]: int(cells(r)[2]) for r in section('T45') if cells(r)[0] == 'halves'}
    gs = [int(c[1]) for c in rows]
    dead, pat = ([number(c[i]) for c in rows] for i in (3, 4))
    s = base('chart-clocks', 320, ml=(40, 48), mr=(72, 160))
    s['X'] = dict(lo=1.7, hi=10.3, ticks=[[g, '%d' % g] for g in gs], title='groups consulted, each pair to be settled',
                  ntitle='groups')
    s['Y'] = dict(lo=0.0, hi=1.0, ticks=[[v, '%.0f%%' % (100 * v)] for v in (0, 0.25, 0.5, 0.75, 1.0)],
                  title='chance the review decides in time', ntitle='decides')
    e = s['els']
    e.append(dict(t='line', pts=[[g, v] for g, v in zip(gs, dead)], c='sub', w=2, dash=True, mk=3))
    e.append(dict(t='line', pts=[[g, v] for g, v in zip(gs, pat)], c='a', w=2.5, mk=3.5))
    e.append(dict(t='txt', x=gs[-1], y=pat[-1], s='patience, mean 13 weeks', n='patience', al='left',
                  bl='bottom', dx=8, dy=-2, c='a', b=True))
    e.append(dict(t='txt', x=gs[-1], y=dead[-1], s='hard 13-week deadline', n='deadline', al='left', bl='top', dx=8,
                  dy=2, c='sub', b=True))
    aria = ('The chance a review consulting 2 to 10 groups decides in time, one owner settling each pair in a week on '
            'average. Against a hard 13-week deadline: %s. Against patience that runs out at a random moment, 13 weeks '
            'on average: %s.'
            % tuple(', '.join('%.0f%%' % (100 * v) for v in xs) for xs in (dead, pat)))
    cap = ('Patience kills sooner and the deadline kills harder. Against a hard quarter, a review with four groups '
           'nearly always decides and one with seven almost never does. Patience of the same mean takes a share at '
           'every pair, so fewer than half of the reviews decide from %d groups, against %d under the deadline.'
           % (halves['patience'], halves['deadline']))
    FIGS.append(Figure('clocks', s, aria, cap))


def fig_spread():
    """Part 4, Proposition 10 (iii): the precision on each piece of a reviewer whose fixed attention is spread evenly
    over 1 to 16 pieces, for three precisions on the whole design (T65)."""
    curves = {}
    for r in section('T65'):
        c = cells(r)
        if c[0] == 'spread':
            curves.setdefault(number(c[1]), []).append((int(c[2]), number(c[3])))
    s = base('chart-spread', 300, ml=(40, 48), mr=(96, 170))
    s['X'] = dict(lo=0.5, hi=16.5, ticks=[[j, '%d' % j] for j in (1, 2, 4, 8, 12, 16)],
                  title='pieces the same attention is spread over', ntitle='pieces')
    s['Y'] = dict(lo=0.5, hi=0.85, ticks=[[v, '%.0f%%' % (100 * v)] for v in (0.5, 0.6, 0.7, 0.8)],
                  title='right on each piece', ntitle='right')
    e = s['els']
    for v in (0.6, 0.7, 0.8):
        e.append(dict(t='hline', y=v, c='grid'))
    colors = {0.6: 'sub', 0.7: 'b', 0.8: 'a'}
    for q in (0.8, 0.7, 0.6):
        pts = curves[q]
        e.append(dict(t='line', pts=[[j, v] for j, v in pts], c=colors[q], w=2.5 if q == 0.7 else 2, mk=2.5))
        e.append(dict(t='txt', x=pts[-1][0], y=pts[-1][1], s='%.0f%% on the whole design' % (100 * q),
                      n='%.0f%% whole' % (100 * q), al='left', bl='middle', dx=8, c=colors[q], b=q == 0.7))
    at = dict(curves[0.7])
    aria = ('Precision on each piece when a fixed attention is spread over 1 to 16 pieces. A reviewer right 80%% of '
            'the time on the whole design: %s on 2, 4, 8 and 16 pieces. Right 70%%: %s. Right 60%%: %s.'
            % tuple(', '.join('%.0f%%' % (100 * dict(curves[q])[j]) for j in (2, 4, 8, 16)) for q in (0.8, 0.7, 0.6)))
    cap = ('Attention spread thin buys less judgment, and most of the loss comes early (Proposition 10 (iii)). Take a '
           'reviewer right %.0f%% of the time on a whole design. The same attention makes them right %.0f%% on each of '
           'four pieces and %.0f%% on each of sixteen.'
           % (100 * at[1], 100 * at[4], 100 * at[16]))
    FIGS.append(Figure('spread', s, aria, cap))


def fig_loafing():
    """Part 4, Proposition 10 (iii): the majority error of a panel of n reviewers of precision 0.7 alone, errors
    correlated at 0.25, when each attends n to the minus the loafing exponent as much (T65); the best size marked, as
    T47 finds it from unrounded errors, since the curve is flat near its best and ties at the printed precision."""
    optimum = {number(cells(r)[1]): (int(cells(r)[2]), number(cells(r)[3]))
               for r in section('T47') if cells(r)[0] == 'loafing'}
    curves = {}
    for r in section('T65'):
        c = cells(r)
        if c[0] == 'loafing':
            curves.setdefault(number(c[1]), []).append((int(c[2]), number(c[3])))
    s = base('chart-loafing', 320, ml=(40, 48), mr=(96, 170))
    s['X'] = dict(lo=-1.0, hi=63.0, ticks=[[n, '%d' % n] for n in (1, 15, 31, 45, 61)],
                  title='reviewers on the panel', ntitle='reviewers')
    s['Y'] = dict(lo=0.1, hi=0.4, ticks=[[v, '%.0f%%' % (100 * v)] for v in (0.1, 0.2, 0.3, 0.4)],
                  title='the majority is wrong', ntitle='wrong')
    e = s['els']
    for v in (0.2, 0.3):
        e.append(dict(t='hline', y=v, c='grid'))
    colors = {0.0: 'b', 0.1: 'c', 0.25: 'd', 0.5: 'a'}
    names = {0.0: 'no loafing', 0.1: 'loafing 0.1', 0.25: 'loafing 0.25', 0.5: 'loafing 0.5'}
    best = {}
    for loaf in (0.0, 0.1, 0.25, 0.5):
        pts = curves[loaf]
        best[loaf] = optimum[loaf]
        e.append(dict(t='line', pts=[[n, v] for n, v in pts], c=colors[loaf], w=2))
        if best[loaf][0] != pts[-1][0]:   # a best size inside the sweep, not its edge
            e.append(dict(t='pt', x=best[loaf][0], y=best[loaf][1], r=4.5, c=colors[loaf]))
        e.append(dict(t='txt', x=pts[-1][0], y=pts[-1][1], s=names[loaf], n=names[loaf], al='left', bl='middle',
                      dx=8, c=colors[loaf], b=True))
    aria = ('The chance the majority of a panel is wrong against its size, 1 to 61 reviewers each right 70%% of the time '
            'alone with errors correlated at 0.25, when each attends less in a larger room. Without loafing the error falls '
            'with every reviewer added, to %.1f%% at %d. %s'
            % (100 * best[0.0][1], best[0.0][0],
               ' '.join('At %s the best size is %s, wrong %.1f%% of the time.'
                        % (names[x], '1 reviewer' if best[x][0] == 1 else '%d reviewers' % best[x][0], 100 * best[x][1])
                        for x in (0.1, 0.25, 0.5))))
    cap = ('A panel has a best size once its members slack off (Proposition 10 (iii)), and dots mark it. Without loafing '
           'the majority keeps improving, to %.0f%% wrong at %d reviewers. When attention falls as the panel to the '
           'power of minus 0.1, the best panel has %d reviewers, and at 0.25 it has %d. At 0.5 one reviewer alone, '
           'wrong %.0f%% of the time, beats every panel.'
           % (100 * best[0.0][1], best[0.0][0], best[0.1][0], best[0.25][0], 100 * best[0.5][1]))
    FIGS.append(Figure('loafing', s, aria, cap))


BUILDERS = [fig_cliff, fig_frontier, fig_correlation, fig_lifecycle, fig_upgrade, fig_reading, fig_region, fig_instruments, fig_capture,
            fig_energy, fig_iesg, fig_clocks, fig_spread, fig_loafing]


def figures(results_path):
    """Build every figure from the results file at results_path, in a fixed order."""
    RESULTS.clear()
    RESULTS.update(read(results_path))
    FIGS.clear()
    for build in BUILDERS:
        build()
    return list(FIGS)
