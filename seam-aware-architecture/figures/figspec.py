"""Figure specifications for the seam-aware architecture series, built from the frozen results.

Every measured number is parsed from expected/results.txt, so a figure cannot drift from the executed code. Two
figures draw a closed form at illustrative constants and read nothing: fig_inspection (detection over inspections)
and fig_nesting (a deadline against three attempts). A
specification is the plain dict of tools/svg.py; two backends draw it: the shared canvas engine in the posts and
tools/svg.py for the repository.

  figures(results_path) -> list of Figure(name, spec, aria, caption)
  media(text, tag, version=None) -> [(medium, logical parties, instance arity, how drawn)]
  trap_rows(text) -> [(amplification, amplified loads of 1..k copies, seam size or None)]   (T5)
  skew_rows(text) -> ([(n, closed-form seconds)], [(n, simulated seconds)])                 (T6)
  activation_rows(text) -> {lead, spread, closed, simulated, reload, stamped}                (T6, stamped moment)
  census_rows(text) -> [(release, entries, entries setting a medium's inside)]               (T10)
"""
from __future__ import annotations

import re

from results import parse
from svg import Figure

ROW = re.compile(r'^\s+(\S+)\s+\|P\|=(\d+)\s+n=(\d+)\s+(\S+)\s+missing=')
VERSION = re.compile(r'^  v(\d+) seed ')


def media(text: str, tag: str, version: int | None = None) -> list[tuple[str, int, int, str]]:
    """The media rows of section `tag` in a results text, in printed order; for T2, those of one version."""
    block = parse(text)[tag]
    out, current = [], None
    for line in block.splitlines()[1:]:
        v = VERSION.match(line)
        if v:
            current = int(v.group(1))
            continue
        m = ROW.match(line)
        if m and (version is None or current == version):
            out.append((m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)))
    return out


Y_LO, Y_HI, X_LO, X_HI = 0.8, 48.0, 0.3, 10.7
STEP = 0.22  # sideways spacing, in components, of points that would overlap
SPAN = 0.6  # widest a cluster may spread, so every point stays nearer its own component count


def _spread(rows):
    """x positions: points at one logical arity whose instance arities lie within 12% of each other are spread
    sideways around their true x, in printed order, so every medium stays visible."""
    xs = {}
    by_p = {}
    for i, r in enumerate(rows):
        by_p.setdefault(r[1], []).append(i)
    for p, idx in by_p.items():
        idx = sorted(idx, key=lambda i: (-rows[i][2], i))
        clusters, cur = [], [idx[0]]
        for i in idx[1:]:
            if rows[cur[-1]][2] / rows[i][2] < 1.12:
                cur.append(i)
            else:
                clusters.append(cur)
                cur = [i]
        clusters.append(cur)
        for cl in clusters:
            step = min(STEP, SPAN / (len(cl) - 1)) if len(cl) > 1 else 0
            for k, i in enumerate(sorted(cl)):
                xs[i] = round(p + (k - (len(cl) - 1) / 2) * step, 2)
    return [xs[i] for i in range(len(rows))]


def _plane(fid, title_name, rows, labels):
    """One panel of the arity plane: the regions the projection draws, then one point per medium."""
    s = dict(id=fid, h=380, ml=[34, 40], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=X_LO, hi=X_HI, ticks=[[v, str(v)] for v in range(1, 11)],
                  nticks=[[v, str(v)] for v in (1, 2, 3, 5, 8, 10)],
                  title='components sharing the medium (logical parties)', ntitle='components')
    s['Y'] = dict(lo=Y_LO, hi=Y_HI, log=True, ticks=[[v, str(v)] for v in (1, 2, 3, 5, 10, 20, 40)],
                  title='%s: processes sharing it (instance arity, log)' % title_name, ntitle='%s: processes' % title_name)
    e = s['els']
    diag = [round(Y_LO + 0.05 * i, 2) for i in range(int(round((X_HI - Y_LO) / 0.05)) + 1)]  # n = |P| curves on a log axis
    e.append(dict(t='band', pts=[[x, Y_LO, x] for x in diag], c='g', al=0.12))
    e.append(dict(t='hband', y0=Y_LO, y1=1.5, c='g', al=0.10))
    e.append(dict(t='line', pts=[[x, x] for x in diag], c='g', w=1, dash=True))
    e.append(dict(t='vline', x=2.5, c='g', dash=True))
    e.append(dict(t='txt', x=10.6, y=1.15, s='below the diagonal: impossible', n='impossible', al='right', c='sub'))
    e.append(dict(t='txt', x=X_LO, y=1.15, s=' one process: no seam', n=' no seam', al='left', dx=2, c='sub'))
    e.append(dict(t='txt', x=10.6, y=10.6, s='one copy each', n='', al='right', bl='bottom', dy=-6, c='sub'))
    e.append(dict(t='txt', x=2.5, y=Y_HI, s='3+ components: arrows lose ends', n='3+: ends lost', al='left',
                  bl='top', dx=5, dy=3, c='sub'))
    e.append(dict(t='txt', x=X_HI, y=Y_HI, s='above the diagonal: boxes lose copies', n='', al='right', bl='top',
                  dx=-4, dy=3, c='sub'))
    e.append(dict(t='pt', x=2, y=2, r=10, c='c', open=True))
    e.append(dict(t='txt', x=2, y=2, s='two components, one copy each: arrows keep ends and copies, empty',
                  n='ends and copies: empty', al='left', dx=14, c='c', b=True))
    xs = _spread(rows)
    for x, (name, p, n, drawn) in zip(xs, rows):
        if drawn == 'edges':
            e.append(dict(t='pt', x=x, y=n, r=5, c='a', open=False))
        else:
            e.append(dict(t='pt', x=x, y=n, r=5, c='b', open=drawn != 'node'))
    for name, text, short, al, above, *nudge in labels:
        i = next(k for k, r in enumerate(rows) if r[0] == name)
        p, n = rows[i][1], rows[i][2]
        near = [xs[k] for k, r in enumerate(rows) if r[1] == p and max(r[2], n) / min(r[2], n) < 1.12]
        x = max(near) if al == 'left' else min(near)
        if above:  # set above its cluster, where the row it sits on is taken
            e.append(dict(t='txt', x=min(near), y=n, s=text, n=short, al='left', bl='bottom', dx=-5, dy=-9, c='ink'))
        else:
            e.append(dict(t='txt', x=x, y=n, s=text, n=short, al=al, dx=9 if al == 'left' else -9, c='ink',
                          **({'dy': nudge[0]} if nudge else {})))
    return s


def _aria(system, rows):
    """Every medium with its two arities and how the drawing shows it."""
    words = {'node': 'drawn as a node', 'edges': 'drawn as arrows', 'absent': 'not drawn', 'no-seam': 'not a seam'}
    return ('Arity plane for %s: each medium placed by the components that share it (x) and the processes that '
            'share it (y, logarithmic). Regions: below the diagonal is impossible, one process is no seam, right of '
            'two components an arrow loses ends, and above the diagonal a box loses copies. The point of two components '
            'with one copy each, the only place where arrows can keep both ends and copies, is empty. %s.' % (
                system, '. '.join('Medium %s, %s, %s, %s' % (name, _n(p, 'component'), _n(n, 'process', 'processes'),
                                                      words[d]) for name, p, n, d in rows)))


def _n(k, one, many=None):
    """A count with its noun in the right number."""
    return '%d %s' % (k, one if k == 1 else (many or one + 's'))


MIMIR_LABELS = [
    ('overrides:/etc/mimir/overrides.yaml', 'runtime overrides', 'overrides', 'right', False),
    ('gossip:gossip-ring', 'gossip cluster', 'gossip', 'right', False),
    ('ring:ingester-partitions', 'two rings, blocks bucket (drawn)', 'rings, bucket', 'left', False),
    ('cache:memcached-metadata', 'metadata cache', 'metadata', 'right', False, -5),  # nudged: 10px above the SG ring
    ('ring:multi-zone/store-gateway', 'store-gateway ring', 'SG ring', 'right', False, 6),
    ('topic:kafka/ingest', 'Kafka topic (drawn)', 'Kafka', 'left', False),
    ('queue:ruler-query-scheduler', 'scheduler queues, the red one drawn as arrows', 'queues', 'left', False),
    ('cache:memcached-frontend', 'results cache', 'results', 'left', False),
]
CAIRN_LABELS = [
    ('kv:collectors/ring', 'blocks bucket (drawn), ingester ring', 'bucket, ring', 'left', False),
    ('kv:store-gateway', 'metadata cache (drawn), store-gateway ring', 'cache, SG ring', 'left', False),
    ('queue:query-scheduler', 'scheduler queue (drawn), 3 with its scheduler', 'queue', 'left', False),
    ('cache:index-cache', 'chunks and index caches (drawn)', 'caches', 'left', False),
    ('kv:ruler', 'rules bucket and results cache (drawn), ruler ring', '3 media', 'left', True),
]


def _census(seams):
    """Seams by their number of components: one, exactly two, three or more."""
    return (sum(1 for r in seams if r[1] == 1), sum(1 for r in seams if r[1] == 2), sum(1 for r in seams if r[1] >= 3))


def fig_arity_mimir(text):
    rows = media(text, 'T1')
    seams = [r for r in rows if r[3] != 'no-seam']
    one, two, more = _census(seams)
    labels = MIMIR_LABELS + [('ring:collectors/querier', 'one component: %d seams among copies alone' % one,
                              'one component: %d' % one, 'left', True)]
    s = _plane('chart-arity-mimir', 'Mimir 3.2.7', rows, labels)
    pair = next(r for r in seams if r[1] == 2)
    cap = ('Replication keeps every Mimir seam off the point where arrows keep ends and copies, and only one has '
           'exactly two components. Each dot is one medium of Mimir 3.2.7\'s rendered ingest-storage deployment, '
           'placed by the components and the processes that share it. Filled dots are drawn as boxes in the official '
           'diagrams, the red dot, labeled, as arrows, open dots not at all. Of %d seams, %d have a single component, '
           '%d have three or more, and only one has exactly two: the frontends\' results cache, shared by %d processes '
           'and masked by the runtime overrides.' % (len(seams), one, more, pair[2]))
    assert two == 1
    return Figure('arity-mimir', s, _aria('Mimir 3.2.7', rows), cap)


def fig_arity_cairn(text):
    rows = media(text, 'T2', version=4)
    one, two, more = _census(rows)
    s = _plane('chart-arity-cairn', 'Cairn v4', rows, CAIRN_LABELS)
    pair = next(r for r in rows if r[1] == 2)
    cap = ('Cairn v4 meets the same ground: no seam sits where arrows keep ends and copies. Each dot is one medium '
           'of Cairn v4, measured from a run. Filled dots are boxes in the version\'s diagram, open dots are left '
           'off. Of %d seams, %d have a single component, %d have three or more, and one, the scheduler queue drawn '
           'as a box, shows two components and %d processes. A run\'s calls cannot see control, so the scheduler is '
           'not counted in the queue it controls. Counted as Mimir\'s extraction counts it, the queue has three components '
           'and no seam has exactly two. Every ring is left off.' % (len(rows), one, more, pair[2]))
    assert two == 1
    return Figure('arity-cairn', s, _aria('Cairn v4', rows), cap)


TRAP = re.compile(r'^  A=(\d+) loads ([\d. ]+) seam-size (\S+)$')


def _section(text, tag):
    out, inside = [], False
    for line in text.splitlines():
        if line.startswith('T'):
            inside = line.startswith(tag + ' ')
        elif inside:
            out.append(line)
    return out


def _rows(text, tag):
    """The rows of section `tag` in `text`, stripped, blank lines left out."""
    return [line.strip() for line in _section(text, tag) if line.strip()]


def closing_row(text, tag):
    """The last row of section `tag` in `text`: the line that sums the section up."""
    return _rows(text, tag)[-1]


def trap_rows(text):
    rows = []
    for line in _section(text, 'T5'):
        m = TRAP.match(line)
        if m:
            rows.append((int(m.group(1)), [float(v) for v in m.group(2).split()],
                         None if m.group(3) == 'none' else int(m.group(3))))
    return rows


def skew_rows(text):
    got = {}
    for line in _section(text, 'T6'):
        kind, *pairs = line.split()
        if kind in ('closed', 'simulated'):
            got[kind] = [(int(a), float(b)) for a, b in (p.split(':') for p in pairs)]
    return got['closed'], got['simulated']


STAMPED = re.compile(r'^  stamped lead ([\d.]+) s, clock spread ([\d.]+) s$')


def activation_rows(text):
    got = {}
    for line in _section(text, 'T6'):
        m = STAMPED.match(line)
        if m:
            got['lead'], got['spread'] = float(m.group(1)), float(m.group(2))
            continue
        kind, *rest = line.split()
        if kind in ('stamped-closed', 'stamped-simulated'):
            got[kind.split('-')[1]] = [(int(a), float(b)) for a, b in (p.split(':') for p in rest)]
        elif kind == 'moments':
            got[rest[0]] = [float(v) for v in rest[1:]]
    return got


TRAP_COLOURS = {2: 'g', 3: 'b', 4: 'e'}


def tick_label(v):
    """An axis value as a tick prints it: exact, with no trailing zeros."""
    return '%g' % v


def grains_rows(text):
    """T3: (grain, boxes, media on three or more boxes, on two, inside one box, private) per grain, finest first."""
    pat = re.compile(r'^\s*grain (\S+)\s+boxes (\d+)\s+seams: ends-lost (\d+) copies-lost (\d+) arrow-suffices \d+ '
                     r'one-component (\d+) no-seam (\d+)')
    rows = [(m.group(1),) + tuple(int(m.group(k)) for k in range(2, 7))
            for m in map(pat.match, _section(text, 'T3')) if m]
    if not rows:
        raise ValueError('no T3 grain rows')
    return rows


_GRAIN_NAMES = {'microservices': 'each component', 'targets': 'each target', 'read-write': 'read-write mode',
                'monolithic': 'one box'}


def fig_grains(text):
    rows = grains_rows(text)
    total = rows[0][2] + rows[0][3] + rows[0][4] + rows[0][5]
    by_name = {r[0]: r for r in rows}
    s = dict(id='chart-grains', h=300, ml=[30, 40], mr=[70, 166], mt=24, mb=48, els=[])
    s['X'] = dict(lo=0.4, hi=len(rows) + 0.6,
                  ticks=[[k, '%s (%d)' % (_GRAIN_NAMES[r[0]], r[1])] for k, r in enumerate(rows, start=1)],
                  nticks=[[k, str(r[1])] for k, r in enumerate(rows, start=1)],
                  title='the drawing, with its number of boxes', ntitle='boxes in the drawing')
    s['Y'] = dict(lo=0, hi=total, ticks=[[v, str(v)] for v in range(0, total + 1, 7)], title='seams of Mimir 3.2.7',
                  ntitle='seams')
    e = s['els']
    parts = ((2, 'b', 0.4, 'on three or more boxes', '3 or more'), (3, 'e', 0.4, 'on two boxes', '2 boxes'),
             (4, 'g', 0.2, 'inside one box', '1 box'))
    for k, r in enumerate(rows, start=1):
        y = 0
        for i, c, al, _, _ in parts:
            if r[i]:
                e.append(dict(t='rect', x0=round(k - 0.34, 2), x1=round(k + 0.34, 2), y0=y, y1=y + r[i], c=c, al=al))
                e.append(dict(t='txt', x=k, y=y + r[i] / 2, s=str(r[i]), n=str(r[i]), al='center', bl='middle',
                              c='ink', b=True))
            y += r[i]
    last = rows[0]
    y = 0
    for i, c, _, name, short in parts:
        e.append(dict(t='txt', x=len(rows) + 0.6, y=y + last[i] / 2 if last[i] else y, s=name, n=short, al='left',
                      bl='middle', dx=6, c=c if c != 'g' else 'sub', b=c != 'g'))
        y += last[i]
    named = ' '.join('%s, %d %s: %d on three or more boxes, %d on two and %d inside one box.' % (
        _GRAIN_NAMES[r[0]].capitalize(), r[1], 'box' if r[1] == 1 else 'boxes', r[2], r[3], r[4]) for r in rows)
    aria = ('Stacked bar chart. The x axis lists four drawings of the Mimir 3.2.7 deployment, from each component in '
            'its own box to one box for the whole system. Each bar stacks the same %d seams by how many of the '
            'drawing\'s boxes their parties fall in. %s' % (total, named))
    cap = ('A coarser drawing puts more seams where no line reaches. Each bar is one drawing of the Mimir 3.2.7 '
           'deployment, from each component in its own box to one box for the whole system, and stacks the same %d '
           'seams by how many boxes their parties fall in. A seam inside one box leaves the drawing and stays a seam: '
           '%d with every component drawn, %d with the read, write and backend targets, and all %d in one box. No '
           'grouping puts a seam on the private point.' % (total, rows[0][4], by_name['read-write'][4], rows[-1][4]))
    return Figure('grains', s, aria, cap)


def fig_trap(text):
    rows = trap_rows(text)
    s = dict(id='chart-trap', h=340, ml=[34, 40], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=0.5, hi=10.5, ticks=[[v, str(v)] for v in range(1, 11)], nticks=[[v, str(v)] for v in (1, 4, 7, 10)],
                  title='copies of one component sending into the medium', ntitle='copies')
    s['Y'] = dict(lo=0, hi=1.75, ticks=[[0, '0'], [0.5, '0.5'], [1, '1'], [1.5, '1.5']],
                  title='retried load over what the full medium serves', ntitle='load over capacity')
    e = s['els']
    e.append(dict(t='hband', y0=1, y1=1.75, c='a', al=0.07))
    e.append(dict(t='hline', y=1, c='a', dash=True))
    e.append(dict(t='txt', x=0.5, y=1.75, s=' trapped: the overflow keeps the medium full', n=' trapped', al='left',
                  bl='top', dx=2, dy=3, c='sub'))
    for a, loads, size in rows:
        c = TRAP_COLOURS[a]
        e.append(dict(t='line', pts=[[k + 1, v] for k, v in enumerate(loads)], c=c, w=2, mk=3))
        end = 'never trapped' if size is None else 'trapped from %d copies' % size
        y = 1.5 - 0.12 * (max(TRAP_COLOURS) - a)  # a key stacked in the empty corner of the band, largest first
        e.append(dict(t='txt', x=0.5, y=y, s='%d attempts in all: %s' % (a, end), n='%d: %s' % (
            a, 'never' if size is None else 'from %d' % size), al='left', dx=8, c=c, b=True))
    for a, loads, size in rows:
        if size is not None:
            e.append(dict(t='pt', x=size, y=loads[size - 1], r=8, c=TRAP_COLOURS[a], open=True))
    copies = len(rows[0][1])
    rate = rows[0][1][0] / rows[0][0]
    by = {a: size for a, _, size in rows}
    aria = ('Line chart. The x axis counts copies of one component sending into a shared medium, 1 to %d, each sending '
            'first attempts at %d%% of what the medium serves while full. The y axis is the load after retries over '
            'that capacity, with the trapped region above 1 shaded. Three lines, one per number of attempts: %s.' % (
                copies, round(rate * 100), ', '.join('%d attempts reach 1 at %s' % (a, '%d copies' % n if n else 'no count')
                                                      for a, n in sorted(by.items()))))
    cap = ('One copy never fills the medium, and %d together keep it full. Ten copies of one component each send first '
           'attempts at %d%% of what a shared medium serves while full, and every attempt that fails is sent again, '
           'up to a fixed number of attempts in all. After a trigger fills the medium it stays full once the retried '
           'load reaches what it serves: with three attempts that takes %d copies, with four it takes %d, and with two '
           'the ten copies never get there. The trap belongs to the seam, so no test of a single copy can find it.' % (
               by[3], round(rate * 100), by[3], by[4]))
    return Figure('trap', s, aria, cap)


def fig_skew(text):
    closed, simulated = skew_rows(text)
    period = 10
    s = dict(id='chart-skew', h=340, ml=[34, 40], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=0, hi=41, ticks=[[1, '1'], [10, '10'], [20, '20'], [30, '30'], [40, '40']],
                  title='copies rereading the medium on independent %d-second timers' % period, ntitle='copies')
    s['Y'] = dict(lo=0, hi=11, ticks=[[v, str(v)] for v in (0, 2, 4, 6, 8, 10)],
                  title='mean seconds the copies disagree after a change', ntitle='seconds of disagreement')
    e = s['els']
    e.append(dict(t='hline', y=period, c='g', dash=True))
    e.append(dict(t='txt', x=41, y=period, s='the period: %d s' % period, n='%d s' % period, al='right', bl='bottom',
                  dy=-4, c='sub'))
    e.append(dict(t='line', pts=[[n, y] for n, y in closed], c='b', w=2))
    e.append(dict(t='txt', x=5, y=dict(closed)[5], s='closed form: %d(n-1)/(n+1)' % period, n='closed form',
                  al='left', bl='top', dx=8, dy=6, c='b', b=True))
    for n, y in simulated:
        e.append(dict(t='pt', x=n, y=y, r=5, c='a', open=True))
    mimir = dict(simulated)[31]
    e.append(dict(t='txt', x=31, y=mimir, s="Mimir's runtime overrides: 31 readers", n='Mimir: 31', al='right',
                  bl='top', dx=-10, dy=16, c='ink'))
    e.append(dict(t='txt', x=20, y=dict(simulated)[20], s='dots: means of 20,000 seeded draws', n='dots: seeded draws',
                  al='left', bl='top', dx=6, dy=36, c='a'))
    aria = ('Line chart. The x axis counts copies that reread a shared medium on independent %d-second timers, 1 to '
            '40. The y axis is the mean number of seconds they disagree after a change. The closed-form curve rises '
            'from 0 at one copy through %.1f at two and %.1f at ten toward the dashed %d-second period. Open dots, '
            'means of seeded draws at %s copies, sit on the curve. At 31 copies, the readers of Mimir\'s runtime '
            'overrides, the window is %.1f seconds.' % (period, dict(closed)[2], dict(closed)[10], period,
                                                      ', '.join(str(n) for n, _ in simulated), dict(closed)[31]))
    cap = ('The more copies read a medium, the longer they disagree after it changes, up to the whole reload period. '
           'Each copy rereads on an independent %d-second timer, so a change reaches n copies at n independent moments, and '
           'they disagree for the range of those moments, whose mean is %d(n-1)/(n+1) seconds. The dots are '
           'means of 20,000 seeded draws. Mimir\'s runtime overrides have 31 readers: after an edit, for about %.1f '
           'seconds on average, some apply the old limits and some the new, from the reload timers alone.' % (
               period, period, dict(closed)[31]))
    return Figure('skew', s, aria, cap)


def fig_activation(text):
    a = activation_rows(text)
    closed, _ = skew_rows(text)
    period, lead, spread = 10, a['lead'], a['spread']
    reload, stamped = a['reload'], a['stamped']
    n = len(reload)
    rows = {1: (reload, 'b'), 0: (stamped, 'e')}
    s = dict(id='chart-activation', h=260, ml=[14, 20], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=-0.5, hi=13.5, ticks=[[v, str(v)] for v in range(0, 13, 2)], nticks=[[v, str(v)] for v in (0, 4, 8, 12)],
                  title='seconds after the change is written', ntitle='seconds after the write')
    s['Y'] = dict(lo=-0.7, hi=1.9, ticks=[], title='', ntitle='')
    e = s['els']
    e.append(dict(t='vline', x=0, c='sub', dash=True))
    e.append(dict(t='vline', x=period, c='g', dash=True))
    e.append(dict(t='txt', x=period, y=-0.7, s='reload period ends: %d s' % period, n='%d s' % period, al='right',
                  bl='bottom', dx=-4, dy=-4, c='sub'))
    e.append(dict(t='txt', x=0, y=1.9, s='change written', n='written', al='left', bl='top', dx=4, dy=2, c='sub'))
    for y, (pts, c) in rows.items():
        if max(pts) - min(pts) > 0.1:  # a band narrower than a dot would draw as a stray line
            e.append(dict(t='rect', x0=min(pts), x1=max(pts), y0=y - 0.2, y1=y + 0.2, c=c, al=0.14))
        for x in pts:
            e.append(dict(t='pt', x=x, y=y, r=4, c=c))
    e.append(dict(t='txt', x=0, y=1.5, s='own %d-second reload timers: %d copies switch over %.1f s' % (
        period, n, max(reload) - min(reload)), n='own timers: over %.1f s' % (max(reload) - min(reload)),
        al='left', dx=2, c='b', b=True))
    width_ms = 1000 * (max(stamped) - min(stamped))
    e.append(dict(t='txt', x=0, y=0, s='stamped to take effect at %d s: all %d within %.1f ms' % (
        lead, n, width_ms), n='stamped: within %.1f ms' % width_ms, al='left', bl='middle', dx=4, c='e', b=True))
    mean_reload, mean_stamped = dict(closed)[n], dict(a['closed'])[n]
    aria = ('Strip chart. The x axis is seconds after a change is written, 0 to 13. Top row: %d dots, the moments '
            'copies on independent %d-second reload timers start using the change, spread from %.1f to %.1f seconds. '
            'Bottom row: %d dots, the moments the same copies switch at a stamped moment %d seconds after the write, by '
            'clocks spread over %d milliseconds, all within %.1f milliseconds of each other and drawn as one cluster. A '
            'dashed line marks the end of the reload period at %d seconds.' % (
                n, period, min(reload), max(reload), n, lead, round(1000 * spread), width_ms, period))
    cap = ('Stamping a change with the moment it takes effect buys agreement with a delay. The same %d copies receive '
           'one change. Switching on independent %d-second reload timers, they start using it over %.1f seconds on '
           'average: the top row. Told to switch %d seconds after the write, by clocks that disagree by up to %d '
           'milliseconds, they switch within %.1f milliseconds of each other on average and never more than %d: the '
           'bottom row. That spread is wider than the few milliseconds chrony documents for machines synchronized over '
           'the Internet. The '
           'cost is that every copy waits until %d seconds, past the end of the slowest reload. Dots are one seeded '
           'draw.' % (n, period, mean_reload, lead, round(1000 * spread), 1000 * mean_stamped, round(1000 * spread),
                      lead))
    return Figure('activation', s, aria, cap)


def census_rows(text):
    for line in _section(text, 'T10'):
        if line.startswith('  by release (entries/media): '):
            return [(r, int(n), int(m)) for r, n, m in
                    (re.match(r'(\S+) (\d+)/(\d+)', cell).groups() for cell in re.findall(r'\S+ \d+/\d+', line.split(': ', 1)[1]))]
    raise ValueError('no T10 by-release line')


def _minor(release):
    return '.'.join(release.split('.')[:2])


def window_rows(text):
    """T18: (a, b, lifetime, exposure, drawn exposure, both or None, drawn both) per line."""
    rows = []
    for line in _section(text, 'T18'):
        m = re.match(r'  a=(\d+)\s+b=(\d+)\s+lifetime ([\d.]+) T: exposure ([\d.]+), drawn ([\d.]+) \([\d.]+\); '
                     r'both (\S+), drawn ([\d.]+)', line)
        if m:
            g = m.groups()
            rows.append((int(g[0]), int(g[1]), float(g[2]), float(g[3]), float(g[4]),
                         None if g[5] == '-' else float(g[5]), float(g[6])))
    if not rows:
        raise ValueError('no T18 rows')
    return rows


def window_exact(text):
    """T18's exact curves for a = b = 1, 2, ...: {'exposure': [...], 'both': [...]}."""
    out = {}
    for line in _section(text, 'T18'):
        m = re.match(r'  exact, a = b = 1 to \d+: (exposure|both) (.*)$', line)
        if m:
            out[m.group(1)] = [float(v) for v in m.group(2).split()]
    if set(out) != {'exposure', 'both'}:
        raise ValueError('no T18 exact curves')
    return out


def fig_window(text):
    rows = window_rows(text)
    eq = [r for r in rows if r[0] == r[1] and r[2] == 0.0]
    s = dict(id='chart-window', h=330, ml=[40, 40], mr=[12, 12], mt=28, mb=40, els=[])
    s['X'] = dict(lo=0.0, hi=25.0, ticks=[[n, str(n)] for n in (1, 4, 8, 12, 16, 20, 24)],
                  title='copies of each party', ntitle='copies each')
    s['Y'] = dict(lo=0.0, hi=1.12, ticks=[[v / 4, '%.2f' % (v / 4)] for v in range(5)], title='share of the period T',
                  ntitle='share of T')
    e = s['els']
    exact = window_exact(text)
    e.append(dict(t='line', pts=[[n, v] for n, v in enumerate(exact['exposure'], start=1)], c='b', w=2))
    e.append(dict(t='line', pts=[[n, v] for n, v in enumerate(exact['both'], start=1)], c='e', w=2))
    for r in eq:
        e.append(dict(t='pt', x=r[0], y=r[4], c='b', r=3.5, open=True))
        e.append(dict(t='pt', x=r[0], y=r[6], c='e', r=3.5, open=True))
    e.append(dict(t='txt', x=24.6, y=eq[-1][3] + 0.07, s='a failing configuration live', n='some live', al='right',
                  c='b', b=True))
    e.append(dict(t='txt', x=24.6, y=eq[-1][5] - 0.08, s='both mixed configurations live', n='both live', al='right',
                  c='e', b=True))
    e.append(dict(t='txt', x=0.4, y=1.07, s='lines exact, circles from seeded draws', n='circles: seeded draws',
                  al='left', c='sub'))
    aria = ('Line chart. The x axis is the number of copies of each of the two parties, from 1 to 24. The y axis is a '
            'share of the period over which the copies switch. The upper line is the expected time some mixed '
            'configuration is live, the lower line the expected time both are live together. Circles are the means of '
            'seeded draws. %s' % ' '.join('%d %s: %.2f and %.2f.' % (r[0], 'copy' if r[0] == 1 else 'copies', r[3], r[5])
                                           for r in eq))
    lt = [r for r in rows if r[2] > 0]
    cap = ('A simultaneous change keeps a failing configuration live for most of the period its copies switch over, '
           'and the share grows with the copies. Each party has the same number of copies, each switching at an '
           'independent uniform moment. The upper line is the view skew of What an Arrow Carries for both parties\' copies together, '
           '%.2f of the period with three copies each. The lower line is the time both mixed configurations are live at '
           'once, zero with one copy each and %.2f with three. A writer whose data outlives the change adds the data\'s '
           'lifetime: with three writers, eight readers and a lifetime of %g periods the expected exposure is %.2f '
           'periods.' % (next(r[3] for r in eq if r[0] == 3), next(r[5] for r in eq if r[0] == 3), lt[-1][2], lt[-1][3]))
    return Figure('window', s, aria, cap)

def fig_census(text):
    rows = census_rows(text)
    first, rest = rows[0], rows[1:]
    minors = sorted({_minor(r) for r, _, _ in rest}, key=lambda v: tuple(map(int, v.split('.'))))
    after = sum(m for _, _, m in rest)  # integer sum
    mean = after / len(minors)
    s = dict(id='chart-census', h=320, ml=[34, 40], mr=[10, 16], mt=24, mb=48, els=[])
    n = len(rows)
    labels = {i + 1: r for i, (r, _, _) in enumerate(rows)}
    s['X'] = dict(lo=0.3, hi=n + 0.7, ticks=[[k, _minor(labels[k])] for k in (1, 5, 9, 13, 17, 19, 21)],
                  nticks=[[k, _minor(labels[k])] for k in (1, 9, 17, 21)], title='Mimir release, 2.0.0 to 3.2.7',
                  ntitle='release')
    s['Y'] = dict(lo=0, hi=45, ticks=[[v, str(v)] for v in (0, 10, 20, 30, 40)],
                  title='[CHANGE] entries that mention a default', ntitle='entries')
    e = s['els']
    for k, (_, entries, media) in enumerate(rows, start=1):
        e.append(dict(t='rect', x0=k - 0.38, x1=k + 0.38, y0=0, y1=entries, c='g', al=0.3))
        if media:
            e.append(dict(t='rect', x0=k - 0.38, x1=k + 0.38, y0=0, y1=media, c='b', al=0.85))
    e.append(dict(t='hline', y=mean, c='b', dash=True))
    e.append(dict(t='txt', x=n + 0.7, y=26, s='dashed: their mean after %s, %.2f a minor release' % (first[0], mean),
                  n='dashed: %.2f after %s' % (mean, first[0]), al='right', c='b'))
    e.append(dict(t='txt', x=1.6, y=first[1], s='%s, the first release after the fork: %d of %d set a medium' % (
        first[0], first[2], first[1]), n='%s: %d of %d' % (first[0], first[2], first[1]), al='left', bl='top', dx=4,
        dy=2, c='ink'))
    e.append(dict(t='txt', x=n + 0.7, y=36, s='gray: every entry that mentions a default', n='gray: every entry',
                  al='right', c='sub'))
    e.append(dict(t='txt', x=n + 0.7, y=31, s="blue: those that set a shared medium's inside", n='blue: a medium',
                  al='right', c='b', b=True))
    total = sum(x for _, x, _ in rows)  # integer sum
    media = sum(m for _, _, m in rows)  # integer sum
    aria = ("Bar chart. The x axis lists Mimir's %d release groups from %s to 3.2.7: %s, the %d minor releases after "
            'it and one group of patch releases. The y axis counts [CHANGE] '
            'entries that mention a default. Gray bars count every such entry, %d in all. Blue bars count those that '
            "set a shared medium's inside, %d in all. %s has %d entries, %d of them on a medium. After it, blue bars "
            'range from 0 to %d, and a dashed line marks their mean over the %d minor releases, %.2f.' % (
                n, first[0], first[0], len(minors), total, media, first[0], first[1], first[2],
                max(m for _, _, m in rest), len(minors), mean))
    cap = ("Mimir's builders changed the inside of a shared medium in most releases, a few entries at a time. Each bar "
           'is one release group from %s to 3.2.7: in gray, the [CHANGE] entries of its changelog that mention a '
           "default, and in blue, those that set a shared medium's inside, such as a cache's size or a bucket's timing. "
           '%s, the first release after the fork from Cortex, set %d. The %d minor releases after it set %d between '
           'them, %.2f each on average, the dashed line, and %d set none.' % (
               first[0], first[0], first[2], len(minors), after, mean,
               len([v for v in minors if not any(m for r, _, m in rest if _minor(r) == v)])))
    return Figure('census', s, aria, cap)


def commons_rows(text):
    """T15's points: (policy, k or cap, answered per second, median seconds), means over the seeds."""
    rows = []
    for line in _section(text, 'T15'):
        m = re.match(r'  (\w+)\s+(k|cap)=(\d+) answered/s ([\d.]+) \[[^]]*\] median s ([\d.]+)', line)
        if m:
            rows.append((m.group(1), m.group(2), int(m.group(3)), float(m.group(4)), float(m.group(5))))
    if not rows:
        raise ValueError('no T15 rows')
    return rows


def fig_commons(text):
    rows = commons_rows(text)
    pick = lambda pol: [(n, a, md) for p, key, n, a, md in rows if p == pol and key == 'k']  # noqa: E731
    caps = [(n, a, md) for p, key, n, a, md in rows if p == 'owner' and key == 'cap']
    none = pick('none')[0]
    copy, pooled = pick('copy'), pick('pooled')
    s = dict(id='chart-commons', h=330, ml=[40, 44], mr=[12, 18], mt=24, mb=48, els=[])
    s['X'] = dict(lo=0, hi=1.5, ticks=[[v, tick_label(v)] for v in (0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5)],
                  nticks=[[v, tick_label(v)] for v in (0, 0.5, 1.0, 1.5)], title='median round trip, seconds',
                  ntitle='median, s')
    s['Y'] = dict(lo=50, hi=81, ticks=[[v, str(v)] for v in (50, 55, 60, 65, 70, 75, 80)],
                  title='queries answered per second', ntitle='answered/s')
    e = s['els']
    front = sorted(caps, key=lambda r: r[0])
    e.append(dict(t='line', pts=[[md, a] for _, a, md in front], c='c', w=2))
    e.append(dict(t='line', pts=[[front[-1][2], front[-1][1]], [none[2], none[1]]], c='g', w=1.5, dash=True))
    for n, a, md in front:
        e.append(dict(t='pt', x=md, y=a, c='c', r=4))
    e.append(dict(t='pt', x=none[2], y=none[1], c='g', r=5))
    e.append(dict(t='txt', x=none[2], y=none[1], s="Mimir's default, a cap of 100", n='default, cap 100', al='right',
                  bl='top', dx=-6, dy=6, c='sub'))
    lo, hi = front[0], front[-1]
    e.append(dict(t='txt', x=lo[2], y=lo[1], s='cap %d' % lo[0], n='%d' % lo[0], al='right', bl='middle', dx=-7, c='c',
                  b=True))
    e.append(dict(t='txt', x=hi[2], y=hi[1], s='cap %d' % hi[0], n='cap %d' % hi[0], al='left', bl='bottom', dx=6, dy=-4,
                  c='c'))
    e.append(dict(t='line', pts=[[md, a] for _, a, md in copy], c='b', w=2, mk=3))
    e.append(dict(t='line', pts=[[md, a] for _, a, md in pooled], c='d', w=1.5, dash=True, mk=3))
    for n, a, md in copy:
        e.append(dict(t='txt', x=md, y=a, s='k=%d' % n, n='%d' % n, al='left', bl='top', dx=6, dy=2, c='b'))
    e.append(dict(t='txt', x=1.5, y=62, s='green: the owner caps outstanding requests', n='green: owner cap', al='right',
                  c='c', b=True))
    e.append(dict(t='txt', x=1.5, y=58.5, s='blue: Envoy\'s limit on each of k frontend copies', n='blue: limit per copy',
                  al='right', c='b', b=True))
    e.append(dict(t='txt', x=1.5, y=55, s='orange, dashed: one limit pooled over the k copies', n='orange: pooled',
                  al='right', c='d'))
    aria = ('Scatter chart with lines. The x axis is the median round trip in seconds from 0 to 1.5. The y axis is '
            'queries answered per second from 50 to 81. A green line joins the owner\'s caps from %d to %d, from %.1f '
            'answered per second at %.3f seconds to %.1f at %.3f. A gray dashed segment continues to Mimir\'s default, '
            'a cap of 100, at %.1f per second and %.3f seconds. A blue line joins the per-copy limits for k from 1 to 8, '
            'from %.1f at %.3f to %.1f at %.3f, and an orange dashed line joins the pooled limits, ending at %.1f and '
            '%.3f. Every blue and orange point lies below or to the right of the green line.' % (
                lo[0], hi[0], lo[1], lo[2], hi[1], hi[2], none[1], none[2], copy[0][1], copy[0][2], copy[-1][1],
                copy[-1][2], pooled[-1][1], pooled[-1][2]))
    cap = ('More copies of a controller answer more queries at a longer delay, and a cap held by the queue\'s owner '
           'answers as many at a shorter one. Each point is the mean of five seeds on Cairn\'s query path, 16 workers offered 1.5 '
           'times their capacity. In green, the owner caps outstanding requests at %d to %d. In blue, every frontend '
           'copy runs Envoy\'s adaptive limit, for k from 1 to 8 copies. In orange, the copies pool one limit. Mimir\'s '
           'default, a cap of 100, answers about as many as any policy at the longest median, %.2f seconds.' % (
               lo[0], hi[0], none[2]))
    return Figure('commons', s, aria, cap)



def divided_rows(text):
    """T16's arms: (membership, rejoin, {window: mean ratio}, predicted, apart, seeds)."""
    rows = []
    for line in _section(text, 'T16'):
        m = re.match(r'  (\w+)\s+rejoin\s+(\d+) s: held ([\d.]+) \[[^]]*\] cut ([\d.]+) \[[^]]*\] \(predicted ([\d.]+) '
                     r'\[[^]]*\] of the rate\) after ([\d.]+) \[[^]]*\]; apart after the heal (\d+) of (\d+)', line)
        if m:
            g = m.groups()
            rows.append((g[0], int(g[1]), {'held': float(g[2]), 'cut': float(g[3]), 'after': float(g[5])}, float(g[4]),
                         int(g[6]), int(g[7])))
    if not rows:
        raise ValueError('no T16 rows')
    return rows


def fig_divided(text):
    order = [('seen', 0), ('seen', 60), ('bounded', 0), ('bounded', 60)]
    rows = sorted(divided_rows(text), key=lambda r: order.index((r[0], r[1])))
    colours = {('seen', 0): 'b', ('seen', 60): 'e', ('bounded', 0): 'c', ('bounded', 60): 'd'}
    names = {('seen', 0): "Mimir's count", ('seen', 60): "Mimir's count, 60 s rejoin",
             ('bounded', 0): 'bounded count', ('bounded', 60): 'bounded count, 60 s rejoin'}
    windows = ('before', 'held', 'cut', 'after')
    s = dict(id='chart-divided', h=330, ml=[40, 44], mr=[12, 18], mt=24, mb=48, els=[])
    s['X'] = dict(lo=0.4, hi=6.2, ticks=[[1, 'before the cut'], [2, 'early in the cut'], [3, 'later in the cut'],
                                         [4, 'after the heal']],
                  nticks=[[1, 'before'], [2, 'held'], [3, 'cut'], [4, 'after']], title='window', ntitle='window')
    top = max(max(r[2].values()) for r in rows)
    s['Y'] = dict(lo=0, hi=max(2.0, round(top + 0.25, 1)), ticks=[[v, '%.1f' % v] for v in (0, 0.5, 1.0, 1.5, 2.0)],
                  title='admitted rate over its level before the cut', ntitle='admitted / before')
    e = s['els']
    e.append(dict(t='hline', y=1.0, c='g', dash=True))
    w = 0.18
    for j, (mem, rj, ratio, pred, apart, n) in enumerate(rows):
        c = colours[(mem, rj)]
        off = (j - 1.5) * w
        for i, win in enumerate(windows, start=1):
            v = 1.0 if win == 'before' else ratio[win]
            e.append(dict(t='rect', x0=i + off - w * 0.42, x1=i + off + w * 0.42, y0=0, y1=v, c=c, al=0.85))
        e.append(dict(t='line', pts=[[3 + off - w * 0.5, pred], [3 + off + w * 0.5, pred]], c='ink', w=2))
        e.append(dict(t='txt', x=6.2, y=1.95 - 0.15 * j, s=names[(mem, rj)], n=names[(mem, rj)].replace(', 60 s rejoin', ', rejoin'),
                      al='right', c=c, b=True))
    e.append(dict(t='txt', x=6.2, y=1.95 - 0.15 * len(rows), s='black ticks: predicted', n='ticks: predicted',
                  al='right', c='ink'))
    seen0 = next(r for r in rows if r[0] == 'seen' and r[1] == 0)
    bnd0 = next(r for r in rows if r[0] == 'bounded' and r[1] == 0)
    seen60 = next(r for r in rows if r[0] == 'seen' and r[1] == 60)
    aria = ('Grouped bar chart. The x axis has four windows: before the cut, early in the cut (minutes 2 to 3), later in '
            'the cut (minutes 4 to 20) and after the heal. The y axis is the admitted rate over its level before the cut, from 0 to 2. '
            "Four bars per window: Mimir's count and the bounded count, each without and with a 60 second rejoin. Black ticks "
            "over the later window mark each arm's prediction from the counts. "
            "During the cut Mimir's count admits %.2f times its level and the bounded count %.2f. After the heal Mimir's "
            'count without a rejoin stays at %.2f, and with the rejoin returns to %.2f.' % (
                seen0[2]['cut'], bnd0[2]['cut'], seen0[2]['after'], seen60[2]['after']))
    cap = ("A limit divided over a split view admits more than the limit, and without a rejoin it keeps doing so after the "
           'network heals. Each bar is the mean of %d seeds on Cairn, one of three distributors cut off from the gossip '
           'cluster for 20 minutes while a tenant offers about twice its rate. The bounded count holds the level for its '
           'hold time, then stays under its bound of one and a half times. Without a rejoin the split outlived the heal in %d '
           'of %d seeds.' % (seen0[5], seen0[4], seen0[5]))
    return Figure('divided', s, aria, cap)



def coverage_rows(text):
    """T13's drawings: (system, drawing, parties covered, parties), with the media no run-time instrument covered."""
    rows, missed = [], None
    for line in _section(text, 'T13'):
        m = re.match(r'  (cairn|mimir) (\S+)\s+(\d+) of (\d+) parties', line)
        if m:
            rows.append((m.group(1), m.group(2), int(m.group(3)), int(m.group(4))))
            last = m.group(1), m.group(2)
        elif line.startswith('      not covered: ') and last == ('cairn', 'run-time'):
            missed = line.split(': ', 1)[1].split()
    if not rows:
        raise ValueError('no T13 rows')
    return rows, missed or []


def fig_coverage(text):
    rows, missed = coverage_rows(text)
    get = {(sy, d): (c, n) for sy, d, c, n in rows}
    bars = [(1, 'cairn', 'configuration', 'configuration', 'config'), (2, 'cairn', 'mimir-traces', 'traces', 'traces'),
            (3, 'cairn', 'ebpf', 'eBPF', 'eBPF'), (4, 'cairn', 'placement', 'placement', 'hosts'),
            (5, 'cairn', 'run-time', 'run time', 'all'),
            (7, 'mimir', 'mimir-traces', 'traces', 'traces'), (8, 'mimir', 'ebpf', 'eBPF', 'eBPF')]
    s = dict(id='chart-coverage', h=320, ml=[40, 44], mr=[10, 16], mt=30, mb=48, els=[])
    s['X'] = dict(lo=0.3, hi=8.7, ticks=[[x, lab] for x, _, _, lab, _ in bars], nticks=[[x, n] for x, _, _, _, n in bars],
                  title='instrument', ntitle='instrument')
    s['Y'] = dict(lo=0, hi=112, ticks=[[v, '%d%%' % v] for v in (0, 25, 50, 75, 100)],
                  title="parties joined to a node for their medium", ntitle='parties covered')
    e = s['els']
    for x, sy, d, _, _ in bars:
        c, n = get[(sy, d)]
        v = 100.0 * c / n
        e.append(dict(t='rect', x0=x - 0.36, x1=x + 0.36, y0=0, y1=v, c='b' if sy == 'cairn' else 'd', al=0.85))
        e.append(dict(t='txt', x=x, y=v, s='%d of %d' % (c, n), n='%d' % c, al='center', bl='bottom', dy=-3, c='ink'))
    tn, mn = get[('cairn', 'configuration')][1], get[('mimir', 'ebpf')][1]
    e.append(dict(t='txt', x=3, y=108, s='Cairn v6, %d parties' % tn, n='Cairn, %d' % tn, al='center', c='b', b=True))
    e.append(dict(t='txt', x=7.5, y=108, s='Mimir 3.2.7, %d parties' % mn, n='Mimir, %d' % mn, al='center', c='d', b=True))
    tr, tm, te = get[('cairn', 'run-time')], get[('cairn', 'mimir-traces')], get[('cairn', 'ebpf')]
    mm, me = get[('mimir', 'mimir-traces')], get[('mimir', 'ebpf')]
    aria = ('Bar chart in two groups. The y axis is the share of the parties of all seams that a drawing joins to a node '
            'for their medium. Cairn v6, %d parties: configuration %d, a service graph from the spans Mimir emits %d, '
            'eBPF %d, placement %d, all run-time instruments together %d. Mimir 3.2.7, %d parties: the service graph from '
            'its traces %d, '
            'eBPF %d.' % (tn, get[('cairn', 'configuration')][0], tm[0], te[0], get[('cairn', 'placement')][0], tr[0],
                          mn, mm[0], me[0]))
    kinds = {m.split(':', 1)[0] for m in missed}
    names = [n for k, n in (('overrides', 'the runtime overrides'), ('gossip', 'the gossip cluster'),
                            ('ring', 'the rings that cluster carries')) if k in kinds]
    cap = ("What runs shows the network half of a system's media, and in Cairn configuration named the rest. Each bar is "
           "one instrument's coverage by Definition 4 of What an Arrow Carries, on Cairn after 16 simulated hours and on "
           "Mimir's register from that post. "
           'In Cairn every run-time instrument missed the same %d media, %s and %s, which hold %d of the '
           '%d parties.' % (len(missed), ', '.join(names[:-1]), names[-1], tn - tr[0], tn))
    return Figure('coverage', s, aria, cap)



def blame_rows(text):
    """T14 per fault: (fault, target, detected, seeds, walk on a party, magnitude on a party, register top-1, register
    top-3), the top-3 counted from the seed lines; and the node rankers' picks on the busiest party."""
    rows, picks, top3 = [], None, {}
    for line in _section(text, 'T14'):
        m = re.match(r'  (\w+)\s+seed \d+ .* register (\S+)$', line)
        if m:
            top3.setdefault(m.group(1), []).append(m.group(2).split(','))
        m = re.match(r'  (\w+)\s+target (\S+): detected (\d+) of (\d+); first pick a party: walk (\d+), magnitude (\d+); '
                     r'register names it (\d+)', line)
        if m:
            g = m.groups()
            hits = sum(g[1] in r for r in top3.get(g[0], [])) if g[1] != '-' else 0
            rows.append((g[0], g[1], int(g[2]), int(g[3]), int(g[4]), int(g[5]), int(g[6]), hits))
        m = re.match(r"  node rankers' first picks on detected media faults: (\d+), of which (\d+) on a party", line)
        if m:
            picks = int(m.group(1)), int(m.group(2))
    if not rows:
        raise ValueError('no T14 rows')
    return rows, picks


def fig_blame(text):
    rows, picks = blame_rows(text)
    label = {'none': ('no fault', 'none'), 'bucket': ('bucket slow', 'bucket'), 'cache': ('cache cut off', 'cache'),
             'overrides': ('limit cut', 'limit'), 'gossip': ('zone cut', 'zone'), 'log': ('brokers lost', 'log'),
             'cpu': ('CPU hog', 'CPU')}
    n = rows[0][3]
    s = dict(id='chart-blame', h=330, ml=[34, 40], mr=[10, 16], mt=28, mb=48, els=[])
    s['X'] = dict(lo=0.4, hi=len(rows) + 0.6, ticks=[[i, label[r[0]][0]] for i, r in enumerate(rows, start=1)],
                  nticks=[[i, label[r[0]][1]] for i, r in enumerate(rows, start=1)], title='fault injected',
                  ntitle='fault')
    s['Y'] = dict(lo=0, hi=n + 2.3, ticks=[[v, str(v)] for v in range(n + 1)], title='seeds, of %d' % n, ntitle='seeds')
    e = s['els']
    series = (('detected', 2, 'g'), ('walk: first pick on target', 4, 'b'), ('magnitude: first pick on target', 5, 'e'),
              ('register: medium in top three', 7, 'c'))
    w = 0.19
    for i, r in enumerate(rows, start=1):
        for j, (_, col, c) in enumerate(series):
            off = (j - 1.5) * w
            v = r[col]
            e.append(dict(t='rect', x0=i + off - w * 0.42, x1=i + off + w * 0.42, y0=0, y1=v or 0.06, c=c,
                          al=0.85 if v else 0.5))
    for j, (name, _, c) in enumerate(series):
        e.append(dict(t='txt', x=0.5 + (j % 2) * (len(rows) / 2.0), y=n + 1.95 - (j // 2) * 0.55, s=name,
                      n=name.split(':')[0], al='left', c=c, b=c != 'g'))
    media = [r for r in rows if r[0] not in ('none', 'cpu') and r[2]]
    seen = sum(r[2] for r in media)  # integer sum
    aria = ('Grouped bar chart. The x axis lists the faults: %s. The y axis counts seeds out of %d. For each fault, four '
            'bars: seeds where some component crossed the anomaly threshold, seeds where the random walk put the '
            'fault\'s target first, a party of the faulty medium or the hogged component, seeds where the magnitude '
            'ranking did, and seeds where the register rule had the faulty medium among its first three. %s' % (
                ', '.join(label[r[0]][0] for r in rows), n, ' '.join(
                    '%s: %d, %d, %d, %d.' % (label[r[0]][0], r[2], r[4], r[5], r[7]) for r in rows)))
    cap = ('Rankers of components named a party of every medium fault they saw, and missed the fault inside a '
           'component. Each group is one fault injected into Cairn in steady state, %d seeds each, with a quiet run as '
           'the control and a CPU hog on one ingester\'s host as the fault inside a component. The register\'s rule '
           'put the faulty medium first in %d of the %d detected media faults and among its first three in %d.' % (
               n, sum(r[6] for r in media), seen, sum(r[7] for r in media)))  # integer sum
    if picks:
        cap += (' Of the %d first picks the two node rankers made on those faults, %d fell on the party of the faulty '
                'medium that touches the most media.' % picks)
    return Figure('blame', s, aria, cap)



def reach_rows(text):
    """T17: (causes, shown, shared) from the header and the shared classes as (causes, reach)."""
    m = re.search(r'^T17 .*?, (\d+) causes in (\d+) classes; (\d+) causes share', text, re.M)
    head = tuple(int(g) for g in m.groups()) if m else None
    classes = []
    for line in _section(text, 'T17'):
        m = re.match(r'  (\S.*?)\s+reach (\S+)$', line)
        if m:
            classes.append((m.group(1).split(), m.group(2).split(',')))
    if head is None or not classes:
        raise ValueError('no T17 rows')
    return head, classes


SHORT = {'alertmanager': 'alertmgr', 'distributor': 'distrib', 'ruler-querier': 'ruler-q', 'store-gateway': 'store-gw',
         'partition ring': 'partition'}


def _cause_label(cause):
    kind, name = cause.split(':', 1)
    return name + ' itself' if kind == 'component' else name


def probe_rows(text):
    """T21: the medium (utilization, knee, local slope) and per amplitude the slope error, detection and risk."""
    m = re.search(r'^T21 .*?utilization ([\d.]+), knee ([\d.]+) .*?local slope ([\d.]+);', text, re.M)
    rows = []
    for line in _section(text, 'T21'):
        r = re.match(r'  u=([\d.]+): .*?rmse ([\d.]+); detected ([\d.]+); risk ([\d.]+)$', line)
        if r:
            rows.append({'u': float(r.group(1)), 'rmse': float(r.group(2)), 'detected': float(r.group(3)),
                         'risk': float(r.group(4))})
    if m is None or not rows:
        raise ValueError('no T21 rows')
    return {'rho0': float(m.group(1)), 'knee': float(m.group(2)), 'slope': float(m.group(3))}, rows


def fig_probe(text):
    """Definition 9 on a single-server medium (T21): per probe amplitude, the error of the slope it implies (left,
    log) and the risk it takes (right, log); probes past the least error are dominated and drawn open."""
    head, rows = probe_rows(text)
    best = min(rows, key=lambda r: r['rmse'])
    s = dict(id='chart-probe', h=330, ml=[46, 40], mr=[46, 40], mt=24, mb=42, els=[])
    top = max(r['u'] for r in rows)
    s['X'] = dict(lo=0, hi=round(top + 0.02, 2), ticks=[[v / 10, '%.1f' % (v / 10)] for v in range(0, int(top * 10) + 1)],
                  nticks=[[v / 10, '%.1f' % (v / 10)] for v in range(0, int(top * 10) + 1, 2)],
                  title='probe amplitude, share of capacity', ntitle='amplitude')
    s['Y'] = dict(lo=2, hi=60, log=True, ticks=[[v, str(v)] for v in (2, 5, 10, 20, 50)],
                  title='error of the implied slope', ntitle='slope error', col='b')
    s['R'] = dict(lo=0.0002, hi=0.6, log=True, ticks=[[0.001, '0.1%'], [0.01, '1%'], [0.1, '10%']],
                  title='halves past the delay cap', ntitle='risk', col='a')
    e = s['els']
    e.append(dict(t='vline', x=best['u'], c='g', dash=True))
    e.append(dict(t='line', pts=[[r['u'], r['rmse']] for r in rows], c='b', w=2))
    e.append(dict(t='line', pts=[[r['u'], max(r['risk'], 0.0002)] for r in rows], c='a', w=2, ax='R'))
    for r in rows:
        e.append(dict(t='pt', x=r['u'], y=r['rmse'], r=4, c='b', open=r['u'] > best['u']))
        e.append(dict(t='pt', x=r['u'], y=max(r['risk'], 0.0002), r=4, c='a', ax='R', open=r['u'] > best['u']))
    e.append(dict(t='txt', x=best['u'], y=60, s='least error: u = %.2f' % best['u'], n='least error',
                  al='left', bl='top', dx=6, dy=4, c='sub'))
    e.append(dict(t='txt', x=rows[0]['u'], y=rows[0]['rmse'], s='slope error', n='error', al='left', bl='bottom',
                  dx=8, dy=-2, c='b'))
    last = rows[-1]
    e.append(dict(t='txt', x=rows[0]['u'], y=max(rows[0]['risk'], 0.0002), s='risk', n='risk', al='left', bl='top',
                  dx=8, dy=6, c='a', ax='R'))
    dominated = [r for r in rows if r['u'] > best['u']]
    aria = ('Line chart with two log axes. The x axis is the amplitude of a square-wave probe on a single-server medium '
            'at utilization %.1f with its knee at %.2f. The left axis is the root mean squared error of the slope the '
            'probe implies, against a local slope of %.2f. It falls from %.1f at amplitude %.2f to %.2f at %.2f and '
            'rises to %.1f at %.2f. The right axis is the share of probe halves whose mean delay passed the cap, rising '
            'from %.2f percent to %.1f percent. The %d probes above %.2f are drawn open: each has more error and more '
            'risk than the probe at %.2f.' % (
                head['rho0'], head['knee'], head['slope'], rows[0]['rmse'], rows[0]['u'], best['rmse'], best['u'],
                last['rmse'], last['u'], 100 * rows[0]['risk'], 100 * last['risk'], len(dominated), best['u'],
                best['u']))
    cap = ('Past a point, a larger probe teaches less about the medium and risks more. A square wave of amplitude u on a '
           'single-server medium at utilization %.1f, with its knee at %.2f, implies a slope whose error falls as the '
           'response rises out of the noise, reaches its least, %.2f, near u = %.2f, and grows again as the curvature '
           'toward the knee bends the response. The share of halves past the delay cap rises all the way, from %.2f%% '
           'to %.1f%%. The open points are dominated, and the frontier of Definition 9 for reading the slope ends at '
           'u = %.2f, %.0f%% of the way to the knee.' % (
               head['rho0'], head['knee'], best['rmse'], best['u'], 100 * rows[0]['risk'], 100 * last['risk'],
               best['u'], 100 * best['u'] / (head['knee'] - head['rho0'])))
    return Figure('probe', s, aria, cap)


def fig_reach(text):
    (causes, shown, shared), classes = reach_rows(text)
    comps = sorted({c for _, reach in classes for c in reach})
    row = {c: len(comps) - i for i, c in enumerate(comps)}
    gap = 0.8
    xs, x, centers = [], 1.0, []
    for members, reach in classes:
        start = x
        for cause in members:
            xs.append((x, cause, reach))
            x += 1.0
        centers.append(((start + x - 1.0) / 2.0, members, reach))
        x += gap
    top = len(comps)
    s = dict(id='chart-reach', h=360, ml=[96, 96], mr=[12, 8], mt=30, mb=30, els=[])
    s['X'] = dict(lo=0.4, hi=x - gap + 0.6, ticks=[], title='causes, grouped by class', ntitle='causes by class')
    s['Y'] = dict(lo=-1.9, hi=top + 1.4, ticks=[[row[c], c] for c in comps], title='components whose anomaly it moves',
                  ntitle='anomaly moved')
    e = s['els']
    for cx, cause, reach in xs:
        own = cause.startswith('component:')
        for c in reach:
            e.append(dict(t='rect', x0=cx - 0.38, x1=cx + 0.38, y0=row[c] - 0.38, y1=row[c] + 0.38,
                          c='e' if own else 'b', al=0.9))
    for k, (cx, members, reach) in enumerate(centers):
        name = 'partition ring' if len(reach) > 1 else reach[0]
        e.append(dict(t='txt', x=cx, y=-0.35 - 0.8 * (k % 2), s=name, n=SHORT.get(name, name), al='center', c='ink'))
    e.append(dict(t='txt', x=0.5, y=top + 0.95, s='a medium', n='medium', al='left', c='b', b=True))
    e.append(dict(t='txt', x=0.5 + (x - gap) * 0.22, y=top + 0.95, s="a component's own fault", n='own fault',
                  al='left', c='e', b=True))
    aria = ('Matrix chart. Each column is one cause, grouped into %d classes. Each row is a component, and a filled '
            'cell means the cause acts on that component\'s anomaly. Within a class every column is identical. %s' % (
                len(classes), ' '.join('Class %d, reach %s: %s.' % (k + 1, ', '.join(reach), ', '.join(
                    _cause_label(c) for c in members)) for k, (_, members, reach) in enumerate(centers))))
    cap = ('Mimir 3.2.7 has %d causes a fault can sit in, its media and its components, and %d of them share a '
           'signature with another. Each column is one cause and each filled cell a component whose anomaly its state '
           'moves. Columns in one group are identical, so no rule on the components\' symptoms can tell them apart, '
           'and %d classes leave at most %d of the %d causes named in every model. Seven groups join a component to '
           'media only it touches. The eighth holds the two keys of the partition ring.' % (
               causes, shared, shown, shown, causes))
    return Figure('reach', s, aria, cap)

def frontier_rows(text):
    """T19: the target, and the spare servers of an even split into k = 1, 2, ... cells, exact and by the square root."""
    m = re.search(r'^T19 .*?target probability of waiting ([\d.]+)', text, re.M)
    curves = {}
    for line in _section(text, 'T19'):
        c = re.match(r'  spare, k = 1 to \d+: (exact|square root) (.*)$', line)
        if c:
            curves[c.group(1)] = [float(v) for v in c.group(2).split()]
    if m is None or set(curves) != {'exact', 'square root'}:
        raise ValueError('no T19 rows')
    return float(m.group(1)), curves['exact'], curves['square root']


def pareto_splits(spare):
    """The splits on Definition 12's frontier: k such that no split into more cells needs as little spare or less."""
    out, best = [], float('inf')
    for k in range(len(spare), 0, -1):
        if spare[k - 1] < best:
            out.append(k)
            best = spare[k - 1]
    return sorted(out)


def fig_frontier(text):
    """Definition 12 for a load of 100 servers: each even split into k cells staffed exactly by Erlang C (T19), the
    splits on the frontier joined, the dominated ones open, and Halfin and Whitt's square-root rule dashed."""
    alpha, exact, root = frontier_rows(text)
    front = pareto_splits(exact)
    dominated = [k for k in range(1, len(exact) + 1) if k not in front]
    s = dict(id='chart-frontier', h=330, ml=[34, 40], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=0, hi=105, ticks=[[v, '%d%%' % v] for v in (0, 25, 50, 75, 100)],
                  nticks=[[v, '%d%%' % v] for v in (0, 50, 100)],
                  title="share of the load one cell's failure reaches", ntitle='share one failure reaches')
    s['Y'] = dict(lo=0, hi=86, ticks=[[v, str(v)] for v in (0, 20, 40, 60, 80)],
                  title='spare servers the cells need together', ntitle='spare servers')
    e = s['els']
    e.append(dict(t='line', pts=[[100.0 / k, root[k - 1]] for k in range(len(root), 0, -1)], c='sub', w=1.5, dash=True))
    e.append(dict(t='line', pts=[[100.0 / k, exact[k - 1]] for k in sorted(front, reverse=True)], c='b', w=2))
    for k in front:
        e.append(dict(t='pt', x=100.0 / k, y=exact[k - 1], r=4, c='b'))
    for k in dominated:
        e.append(dict(t='pt', x=100.0 / k, y=exact[k - 1], r=4, c='b', open=True))
    for k, name in ((1, 'one pool'), (4, 'four cells'), (10, 'ten cells')):
        e.append(dict(t='txt', x=100.0 / k, y=exact[k - 1], s='%s: %d spare' % (name, round(exact[k - 1])),
                      n='%d: %d' % (k, round(exact[k - 1])), al='right' if k == 1 else 'left', bl='bottom',
                      dx=-6 if k == 1 else 6, dy=-6, c='ink'))
    e.append(dict(t='txt', x=105, y=86, s='filled: on the frontier; open: dominated; dashed: square-root rule',
                  n='open: dominated; dashed: rule', al='right', bl='top', dy=4, c='sub'))
    aria = ('Scatter chart with lines. The x axis is the share of the load one cell\'s failure reaches, from 0 to 100 '
            'percent, and the y axis is the spare servers the cells need together, for a load of 100 servers staffed exactly '
            'to a %.0f percent chance of waiting. Splits into 1 to %d even cells: %s. Splits on the frontier are '
            'filled and joined, and %s are dominated by a split into more cells that needs no more spare. A dashed line '
            'shows the square-root rule, from 10 spare for one pool to %.0f for %d cells.' % (
                100 * alpha, len(exact), ', '.join('%d %s %d spare' % (k, 'cell' if k == 1 else 'cells', round(v)) for k, v in enumerate(exact, start=1)),
                ', '.join(str(k) for k in dominated), root[-1], len(root)))
    cap = ('Exact staffing makes the cost of a smaller blast radius higher than the square-root rule says, and makes '
           'some splits a waste. A load of 100 servers, each cell staffed by the Erlang C formula for a %.0f%% chance '
           'that a request waits, needs %d spare servers as one pool, %d in four cells and %d in ten, where the rule '
           'gives %d, %d and %d. Servers come whole, so %d of the %d splits need at least as much spare as some '
           'split into more cells: eight cells need %d spare and nine need %d. The filled points are the frontier of '
           'Definition 12.' % (100 * alpha, round(exact[0]), round(exact[3]), round(exact[9]), round(root[0]),
                               round(root[3]), round(root[9]), len(dominated),
                               len(exact), round(exact[7]), round(exact[8])))
    return Figure('frontier', s, aria, cap)


def fig_inspection(text):
    """The owner's inspections: detection gamma * (1 - (1 - q) ** nu) for a coverage of 0.8 and three catches."""
    gamma, catches = 0.8, ((0.9, 'c'), (0.6, 'b'), (0.3, 'e'))
    s = dict(id='chart-inspection', h=320, ml=[34, 40], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=0.6, hi=8.4, ticks=[[v, str(v)] for v in range(1, 9)], nticks=[[v, str(v)] for v in (1, 2, 4, 6, 8)],
                  title='inspections before the seam opens', ntitle='inspections')
    s['Y'] = dict(lo=0, hi=1.0, ticks=[[v, '%.1f' % v] for v in (0, 0.2, 0.4, 0.6, 0.8, 1.0)],
                  title='probability the opening is caught', ntitle='probability caught')
    e = s['els']
    e.append(dict(t='hline', y=gamma, c='a', dash=True))
    e.append(dict(t='txt', x=8.4, y=gamma, s='coverage %.1f: no schedule goes higher' % gamma, n='coverage %.1f' % gamma,
                  al='right', bl='bottom', dy=-4, c='sub'))
    e.append(dict(t='vline', x=2, c='g', dash=True))
    e.append(dict(t='txt', x=2, y=0.04, s='two inspections', n='two', al='left',
                  bl='bottom', dx=4, c='sub'))
    for q, c in catches:
        pts = [[v, gamma * (1 - (1 - q) ** v)] for v in range(1, 9)]
        e.append(dict(t='line', pts=pts, c=c, w=2, mk=3))
    for j, (q, c) in enumerate(catches):  # a key stacked in the empty corner below the lines
        e.append(dict(t='txt', x=8.4, y=0.34 - 0.08 * j, s='catch %.1f per inspection' % q, n='catch %.1f' % q,
                      al='right', bl='middle', c=c, b=True))
    rows = {q: gamma * (1 - (1 - q) ** 2) for q, _ in catches}
    aria = ('Line chart. The x axis counts inspections before a seam opens, 1 to 8. The y axis is the probability the '
            'opening is caught. A dashed line at 0.8 marks the coverage. Three lines, for a catch per inspection of '
            '0.9, 0.6 and 0.3, rise toward 0.8 and never cross it. At two inspections they stand at %.2f, %.2f and '
            '%.2f.' % (rows[0.9], rows[0.6], rows[0.3]))
    cap = ('No number of inspections lifts a line past the dashed coverage. The check sees this seam at all with '
           'probability 0.8, and each inspection that can see it catches the opening with the probability on its line. '
           'At two inspections a catch of 0.3 gives %.2f, and the parameters are chosen to '
           'show the shape of the formula.' % rows[0.3])
    return Figure('inspection', s, aria, cap)


def retries_rows(text):
    """T22: the chain (product, budget share, bound), the rows per failure probability, and the exact curves."""
    m = re.search(r'^T22 .*?product (\d+); budget share ([\d.]+) per hop, bound ([\d.]+); (\d+) requests', text, re.M)
    rows, curves = [], {}
    for line in _section(text, 'T22'):
        r = re.match(r'  p=([\d.]+): exact ([\d.]+), one hop of \d+ ([\d.]+); drawn ([\d.]+) \([\d.]+\), success ([\d.]+); '
                     r'with budget '
                     r'([\d.]+), success ([\d.]+)$', line)
        if r:
            rows.append(dict(zip(('p', 'exact', 'one', 'drawn', 'success', 'held', 'held_success'),
                                 map(float, r.groups()), strict=True)))
        c = re.match(r'  curve, (success share|nested|one hop): (.*)$', line)
        if c:
            curves[{'success share': 'share', 'nested': 'nested', 'one hop': 'one'}[c.group(1)]] = [
                float(v) for v in c.group(2).split()]
    if m is None or not rows or set(curves) != {'share', 'nested', 'one'}:
        raise ValueError('no T22 rows')
    return ({'product': int(m.group(1)), 'budget': float(m.group(2)), 'bound': float(m.group(3)),
             'requests': int(m.group(4))}, rows, curves)


def fig_retries(text):
    """Nested retries (T22): attempts at the last hop per request against the share of its attempts that succeed, on
    two log axes running from health to outage; three hops of four exactly, one hop of four, and a budget per hop."""
    head, rows, curves = retries_rows(text)
    lo = min(curves['share'])
    s = dict(id='chart-retries', h=330, ml=[40, 34], mr=[12, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=1, hi=lo, log=True, ticks=[[1, '100%'], [0.1, '10%'], [0.01, '1%'], [0.001, '0.1%']],
                  nticks=[[1, '100%'], [0.01, '1%'], [0.001, '0.1%']],
                  title='share of last-hop attempts that succeed', ntitle='attempts that succeed')
    s['Y'] = dict(lo=0.8, hi=100, log=True, ticks=[[v, str(v)] for v in (1, 2, 4, 8, 16, 32, 64)],
                  title='attempts at the last hop per request', ntitle='attempts per request')
    e = s['els']
    e.append(dict(t='hline', y=head['product'], c='g', dash=True))
    e.append(dict(t='line', pts=list(zip(curves['share'], curves['one'], strict=True)), c='g', w=1.5, dash=True))
    e.append(dict(t='line', pts=list(zip(curves['share'], curves['nested'], strict=True)), c='b', w=2))
    e.append(dict(t='hline', y=head['bound'], c='c', w=2))
    shown = [r for r in rows if r['p'] < 1]
    for r in shown:
        e.append(dict(t='pt', x=1 - r['p'], y=r['drawn'], r=4, c='b', open=True))
    for r in shown:
        e.append(dict(t='pt', x=1 - r['p'], y=r['held'], r=4, c='c', open=True))
    e.append(dict(t='txt', x=1, y=head['product'], s='the product, %d' % head['product'], n=str(head['product']),
                  al='left', bl='bottom', dx=4, dy=-3, c='sub'))
    mid = min(range(len(curves['share'])), key=lambda i: abs(curves['share'][i] - 0.1))
    e.append(dict(t='txt', x=curves['share'][mid], y=curves['nested'][mid], s='three hops of four', n='3 hops of 4',
                  al='left', bl='top', dx=10, dy=6, c='b'))
    e.append(dict(t='txt', x=lo, y=curves['one'][-1], s='one hop of four', n='1 hop of 4', al='right', bl='top',
                  dx=-2, dy=6, c='g'))
    e.append(dict(t='txt', x=lo, y=head['bound'], s='budget of %d%% per hop' % round(100 * head['budget']),
                  n='budget', al='right', bl='bottom', dx=-2, dy=-3, c='c'))
    half = next((r for r in rows if abs(r['p'] - 0.5) < 1e-9), rows[0])
    worst = max(shown, key=lambda r: r['p'])
    aria = ('Line chart with two log axes. The x axis is the share of attempts at the last hop that succeed, from 100 '
            'percent at the left to %.2f percent at the right. The y axis is the attempts that reach the last hop per '
            'request. Three hops of four attempts each give a curve that stays near one hop of four while most '
            'attempts succeed and climbs toward %d as they fail: %.1f at half and %.1f when one attempt in %d '
            'succeeds. One hop of four flattens at 4. A budget of %d percent per hop holds the attempts at %.3f. '
            'Circles mark the means of %s seeded requests per row.' % (
                100 * lo, head['product'], half['exact'], worst['exact'], round(1 / (1 - worst['p'])),
                round(100 * head['budget']), head['bound'], '{:,}'.format(head['requests'])))
    cap = ('Nested retries multiply only in an outage. Three hops that each make up to four attempts send the last '
           'hop %.1f attempts per request when half its attempts fail, close to the %.2f of one hop, and climb '
           'toward the product of %d only as success disappears, %.1f when one attempt in %d succeeds. A budget of '
           'a tenth at every hop holds the last hop at %.3f attempts at every level of failure, and when half the '
           'attempts fail it serves %.0f%% of requests where the unbudgeted chain serves all of them.' % (
               half['exact'], half['one'], head['product'], worst['exact'], round(1 / (1 - worst['p'])), head['bound'],
               100 * half['held_success']))
    return Figure('retries', s, aria, cap)


def episodes_rows(text):
    """T23: the setting, each share's episodes needed and its rows, and the closed-form curves."""
    m = re.search(r'^T23 .*?load share ([\d.]+), two-sided Fisher z tests at ([\d.]+), power ([\d.]+); (\d+) seeded',
                  text, re.M)
    shares, curves = [], {}
    for line in _section(text, 'T23'):
        h = re.match(r'  s=([\d.]+): .*episodes needed (\d+)$', line)
        if h:
            shares.append({'share': float(h.group(1)), 'need': int(h.group(2)), 'rows': []})
        r = re.match(r'    n=(\d+): closed ([\d.]+); drawn marginal ([\d.]+) \([\d.]+\), kept ([\d.]+) \([\d.]+\)$', line)
        if r and shares:
            shares[-1]['rows'].append({'n': int(r.group(1)), 'closed': float(r.group(2)),
                                       'marginal': float(r.group(3)), 'kept': float(r.group(4))})
        c = re.match(r'  curve, (episodes|s=([\d.]+)): (.*)$', line)
        if c:
            key = 'n' if c.group(1) == 'episodes' else float(c.group(2))
            curves[key] = [int(v) if key == 'n' else float(v) for v in c.group(3).split()]
    if m is None or not shares or 'n' not in curves or any(sh['share'] not in curves for sh in shares):
        raise ValueError('no T23 rows')
    return ({'load': float(m.group(1)), 'alpha': float(m.group(2)), 'power': float(m.group(3)),
             'runs': int(m.group(4))}, shares, curves)


def spoken_list(items):
    """Items joined as a sentence reads them: 'a', 'a and b', 'a, b and c'."""
    return items[0] if len(items) == 1 else ', '.join(items[:-1]) + ' and ' + items[-1]


def fig_episodes(text):
    """Episodes FCI needs (T23): the closed-form power of the marginal test against the episodes, one curve per
    medium share, with the shares of seeded samples in which every test rejected and FCI kept the pair."""
    head, shares, curves = episodes_rows(text)
    colors = ('a', 'e', 'c', 'b')
    s = dict(id='chart-episodes', h=330, ml=[40, 34], mr=[12, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=5, hi=3200, log=True, ticks=[[v, str(v)] for v in (10, 30, 100, 300, 1000, 3000)],
                  nticks=[[v, str(v)] for v in (10, 100, 1000)], title='episodes, each with the medium in a new state',
                  ntitle='episodes')
    s['Y'] = dict(lo=0, hi=1.0, ticks=[[v / 5, '%d%%' % (20 * v)] for v in range(6)],
                  title='share of samples in which the pair stays joined', ntitle='pair stays joined')
    e = s['els']
    e.append(dict(t='hline', y=head['power'], c='g', dash=True))
    for k, sh in enumerate(shares):
        c = colors[k % len(colors)]
        e.append(dict(t='line', pts=list(zip(curves['n'], curves[sh['share']], strict=True)), c=c, w=2))
    for k, sh in enumerate(shares):
        for r in sh['rows']:
            e.append(dict(t='pt', x=r['n'], y=r['kept'], r=4, c=colors[k % len(colors)], open=True))
    for k, sh in enumerate(shares):
        e.append(dict(t='txt', x=sh['need'], y=head['power'], s='s = %g, %d' % (sh['share'], sh['need']),
                      n='%g' % sh['share'], al='right', bl='bottom', dx=-9, dy=-4, c=colors[k % len(colors)]))
    e.append(dict(t='txt', x=5, y=head['power'], s='power %g' % head['power'], n='%g' % head['power'], al='left',
                  bl='bottom', dx=4, dy=-3, c='sub'))
    first, last = shares[0], shares[-1]
    kept_at = {sh['share']: next(r['kept'] for r in sh['rows'] if r['n'] == sh['need']) for sh in shares
               if any(r['n'] == sh['need'] for r in sh['rows'])}
    aria = ('Line chart with a log x axis. The x axis is the number of episodes, from 5 to 3,200. The y axis is the '
            'share of samples in which an independence test finds the dependence between two parties of a medium, '
            'from 0 to 100 percent. One curve per share of the parties\' anomaly that the medium drives, from %g to '
            '%g, gives the power of the test given nothing, and a dashed line marks a power of %g. The curves cross '
            'it at %s episodes. Circles mark the shares of %s seeded samples in which every test of the skeleton '
            'search rejected, so that FCI kept the pair, and they sit under the curves where the episodes are few and on '
            'them where they are many.' % (
                first['share'], last['share'], head['power'],
                spoken_list([str(sh['need']) for sh in reversed(shares)]), '{:,}'.format(head['runs'])))
    cap = ('A medium that drives a small share of its parties\' anomalies needs hundreds of incidents before causal '
           'discovery can see it. Each curve is the closed-form power of the test given nothing, which sees the '
           'weakest correlation, for one share of the anomaly the medium drives. At a power of %g, a share of %g '
           'needs %d episodes and a share of %g needs %d. Circles are the shares of %s seeded samples in which '
           'every test rejected and FCI kept the parties joined, %.0f%% to %.0f%% at the count.' % (
               head['power'], first['share'], first['need'], last['share'], last['need'],
               '{:,}'.format(head['runs']), 100 * min(kept_at.values()), 100 * max(kept_at.values())))
    return Figure('episodes', s, aria, cap)

def fig_nesting(text):
    """The nesting condition T(j-1) > a(j) T(j) + B(j): three attempts of one unit with a quarter unit of backoff
    between them, under a caller that waits 4 units and one that waits 2.6."""
    attempts, timeout, backoff = 3, 1.0, 0.25
    starts = [k * (timeout + backoff) for k in range(attempts)]
    inner = attempts * timeout + (attempts - 1) * backoff
    rows = ((1, 4.0, 'caller waits longer than the attempts and their backoff', 'nested'),
            (0, 2.6, 'caller gives up in the third attempt', 'broken'))
    s = dict(id='chart-nesting', h=240, ml=[14, 20], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=-0.1, hi=4.6, ticks=[[v, str(v)] for v in range(0, 5)], nticks=[[v, str(v)] for v in range(0, 5)],
                  title="time, in units of one attempt's timeout", ntitle='time, in timeouts')
    s['Y'] = dict(lo=-0.75, hi=1.95, ticks=[], title='', ntitle='')
    e = s['els']
    for y, outer, label, short in rows:
        e.append(dict(t='rect', x0=0, x1=outer, y0=y - 0.34, y1=y + 0.34, c='g', al=0.12))
        e.append(dict(t='txt', x=outer, y=y + 0.34, s="caller's timeout", n='caller', al='right', bl='bottom', dy=-2,
                      c='sub'))
        for x in starts:
            end = x + timeout
            if x < outer:
                e.append(dict(t='rect', x0=x, x1=min(end, outer), y0=y - 0.16, y1=y + 0.16, c='b', al=0.85))
            if end > outer:
                e.append(dict(t='rect', x0=max(x, outer), x1=end, y0=y - 0.16, y1=y + 0.16, c='e', al=0.85))
        e.append(dict(t='txt', x=0, y=y + 0.58, s=label, n=short, al='left', bl='middle', c='ink', b=True))
    e.append(dict(t='txt', x=inner, y=-0.16, s='work after the caller gave up', n='after it gave up', al='right',
                  bl='top', dy=4, c='e'))
    aria = ('Timeline in two rows. Time runs from 0 to 4.6 units of one attempt\'s timeout. In each row three attempts '
            'of one unit, separated by a quarter unit of backoff, end at %.1f units. Top row: the caller\'s timeout, a '
            'shaded band, lasts 4 units and covers all three attempts. Bottom row: the caller\'s timeout lasts 2.6 '
            'units, and the part of the third attempt after it is drawn in a second color as work after the caller '
            'gave up.' % inner)
    cap = ('A deadline nests when the caller waits longer than every attempt of the call below it, backoff included. '
           'Three attempts of one timeout each, with a quarter timeout of backoff between them, need %.1f timeouts. A '
           'caller that waits 4 covers them. A caller that waits 2.6 gives up during the third attempt, and the work '
           'after that point is spent on an answer nobody reads, which the Deadline Nesting Check catches by '
           'testing the inequality at every hop of a declared chain.' % inner)
    return Figure('nesting', s, aria, cap)



LOOKBACK = re.compile(r'^(\w+)\s+acked (\d+); missing at hours (\d+) to (\d+): ([\d ]+); failed (.+); partition left (yes|no)$')
LOOKBACK_ROWS = (  # bands in the order the settings are raised, each with the arms that share its outcome
    (('defaults', 'lookback_raised'), 'defaults, or the lookback alone at 25 h', 'defaults'),
    (('store_after_raised',), 'with it the store cut-off at 24 h', '+ store cut-off'),
    (('copied',), 'and the two delays the configuration copies', '+ copied delays'),
    (('copied_and_retained', 'ingesters_raised'), "and the ingesters' retention, with or without the idle timeout",
     '+ retention'),
    (('all_raised',), 'all seven at 25 h', 'all seven'),
    (('all_but_idle_timeout',), 'all seven but the idle timeout', 'all but idle timeout'),
)


def lookback_rows(text):
    """T11 by arm: 'acked', the samples acknowledged in the audited hour; 'missing', {hour after the downscale: samples
    a querier did not return}; 'failed', the hours a query failed ('-' for none); 'left', whether the partition was
    left in the ring. A row in another shape, or with more or fewer hours than its range, is a ValueError."""
    out = {}
    for row in _rows(text, 'T11'):
        m = LOOKBACK.match(row)
        if not m:
            raise ValueError('not a T11 row: ' + row)
        first, last = int(m.group(3)), int(m.group(4))
        missing = [int(x) for x in m.group(5).split()]
        if len(missing) != last - first + 1:
            raise ValueError('T11 row with %d hours, not %d to %d: %s' % (len(missing), first, last, row))
        out[m.group(1)] = {'acked': int(m.group(2)), 'missing': dict(zip(range(first, last + 1), missing, strict=True)),
                           'failed': m.group(6), 'left': m.group(7) == 'yes'}
    return out


def _runs(missing):
    """Contiguous hours with the same nonzero count, as (first hour, last hour, count)."""
    out, hours = [], sorted(missing)
    for h in hours:
        n = missing[h]
        if n and out and out[-1][1] == h - 1 and out[-1][2] == n:
            out[-1] = (out[-1][0], h, n)
        elif n:
            out.append((h, h, n))
    return out


def fig_lookback(text):
    rows = lookback_rows(text)
    acked = {r['acked'] for r in rows.values()}
    assert len(acked) == 1, acked
    acked = acked.pop()
    part = {n for r in rows.values() for n in r['missing'].values() if 0 < n < acked}
    assert len(part) == 1, part
    part = part.pop()
    s = dict(id='chart-lookback', h=360, ml=[14, 20], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=9.5, hi=26.5, ticks=[[v, str(v)] for v in range(10, 27, 2)],
                  nticks=[[v, str(v)] for v in (10, 14, 18, 22, 26)],
                  title='hours after the partition went inactive', ntitle='hours after')
    n = len(LOOKBACK_ROWS)
    s['Y'] = dict(lo=-0.75, hi=n + 0.35, ticks=[], title='', ntitle='')
    e = s['els']
    e.append(dict(t='vline', x=13, c='g', dash=True))
    e.append(dict(t='txt', x=13, y=-0.75, s='13 h, the defaults', n='13 h', al='left', bl='bottom', dx=4, dy=-2,
                  c='sub'))
    e.append(dict(t='vline', x=24, c='g', dash=True))
    e.append(dict(t='txt', x=24, y=-0.75, s='24 h, the store cut-off', n='24 h', al='right', bl='bottom', dx=-4,
                  dy=-2, c='sub'))
    e.append(dict(t='txt', x=9.5, y=n + 0.35, s='blue: the partition\'s %s samples missing' % format(part, ','),
                  n='blue: the partition', al='left', bl='top', c='b', b=True))
    e.append(dict(t='txt', x=26.5, y=n + 0.35, s='red: all %s missing' % format(acked, ','), n='red: all',
                  al='right', bl='top', c='a', b=True))
    described = []
    for i, (arms, label, short) in enumerate(LOOKBACK_ROWS):
        outcome = {tuple(sorted(rows[a]['missing'].items())) for a in arms}
        assert len(outcome) == 1, (arms, outcome)
        y = n - 1 - i
        runs = _runs(rows[arms[0]]['missing'])
        for first, last, count in runs:
            e.append(dict(t='rect', x0=first - 0.5, x1=last + 0.5, y0=y - 0.17, y1=y + 0.17,
                          c='a' if count == acked else 'b', al=0.85))
        tail = '' if runs else ': nothing missing'
        e.append(dict(t='txt', x=9.5, y=y + 0.22, s=label + tail, n=short + tail, al='left', bl='bottom', c='ink',
                      row=1))
        described.append('%s, %s' % (label, ', '.join(
            '%s from hour %d to %d' % ('all missing' if c == acked else 'the partition missing', a, b)
            for a, b, c in runs) or 'nothing missing'))
    aria = ('Strip chart. The x axis is hours after one partition of four went inactive, 10 to 26. Six rows, one per '
            'group of raised settings, each marking the hours when a querier asked for the hour before failed to '
            'return the partition\'s %s samples, in blue, or all %s, in red. %s. Dashed lines mark 13 and 24 hours.'
            % (format(part, ','), format(acked, ','), '. '.join(d[0].upper() + d[1:] for d in described)))
    cap = ('Each raised setting moves a step of the loss, and only all seven together remove it. One partition of four '
           'went inactive an hour into the run, and every hour from 10 to 26 hours later a querier was asked for the '
           'hour before, %s acknowledged samples with %s of them on that partition. The rows raise the settings in '
           'the order of the text, and arms with the same outcome share a row. One seed for each setting, with '
           'Mimir\'s real time constants.' % (format(acked, ','), format(part, ',')))
    return Figure('lookback', s, aria, cap)


DECOUPLING = re.compile(r'^v(\d) readers=(\d+)\s+busiest ingester ([\d.]+) \[([\d.]+), ([\d.]+)\] push p99 s ([\d.]+) '
                        r'\[([\d.]+), ([\d.]+)\] strong wait p99 s (-|([\d.]+) \[([\d.]+), ([\d.]+)\]) probe p50 s ')


def decoupling_rows(text):
    """T12: (version, extra readers) -> {'busy', 'push', 'wait'}: the busiest ingester's CPU share, the writers' push
    p99 and the strong reads' wait p99 at the ingesters, each (median, lowest seed, highest seed) over the seeds; the
    wait None where reads are not strong (v5). Every row but the closing one must have this shape, or it is a
    ValueError."""
    out = {}
    for row in _rows(text, 'T12')[:-1]:
        m = DECOUPLING.match(row)
        if not m:
            raise ValueError('not a T12 row: ' + row)
        g = m.groups()
        f = lambda i: tuple(float(x) for x in g[i:i + 3])  # noqa: E731
        out[int(g[0]), int(g[1])] = {'busy': f(2), 'push': f(5), 'wait': None if g[8] == '-' else f(9)}
    return out


DECOUPLING_SERIES = ((5, 'push', 'a', "version 5: writers' push, 99th percentile", 'v5 push'),
                     (6, 'push', 'b', "version 6: writers' push, 99th percentile", 'v6 push'),
                     (6, 'wait', 'e', 'version 6: strong-read wait, 99th percentile', 'v6 wait'))


def fig_decoupling(text):
    rows = decoupling_rows(text)
    loads = sorted({h for _, h in rows})
    s = dict(id='chart-decoupling', h=340, ml=[40, 44], mr=[10, 16], mt=24, mb=42, els=[])
    s['X'] = dict(lo=-6, hi=70, ticks=[[h, str(h)] for h in loads], title='extra readers asking every second',
                  ntitle='extra readers')
    s['Y'] = dict(lo=0.004, hi=10, log=True, ticks=[[0.01, '10 ms'], [0.1, '0.1 s'], [1, '1 s'], [10, '10 s']],
                  title='seconds, logarithmic', ntitle='seconds, log')
    e = s['els']
    for v, key, c, label, short in DECOUPLING_SERIES:
        pts = [(h, rows[v, h][key]) for h in loads]
        for h, (_, lo, hi) in pts:
            e.append(dict(t='line', pts=[[h, lo], [h, hi]], c=c, w=1))
        e.append(dict(t='line', pts=[[h, m[0]] for h, m in pts], c=c, w=2, mk=3))
        if key == 'wait':  # above its first point, clear of the whiskers further right
            e.append(dict(t='txt', x=loads[0], y=pts[0][1][0], s=label, n=short, al='left', bl='bottom', dx=-4,
                          dy=-10, c=c, b=True))
        else:
            last = pts[-1][1]
            e.append(dict(t='txt', x=loads[-1], y=last[1] if v == 5 else last[0], s=label, n=short, al='right',
                          bl='top' if v == 5 else 'bottom', dy=8 if v == 5 else -8, c=c, b=True))
    p5, p6, w6 = ([rows[v, h][k][0] for h in loads] for v, k, _, _, _ in DECOUPLING_SERIES)
    aria = ('Line chart with a logarithmic y axis in seconds, from 4 milliseconds to 10 seconds, against extra readers '
            '%s. Medians over five seeds, each with a vertical line from the lowest seed to the highest. Version 5\'s '
            'writers\' 99th-percentile push latency: %s seconds. Version 6\'s: %s seconds at every load. Version 6\'s '
            '99th-percentile strong-read wait at the ingesters: %s seconds.' % (
                ', '.join(map(str, loads)), ', '.join('%.2f' % x for x in p5), '%.3f' % p6[0],
                ', '.join('%.1f' % x for x in w6)))
    cap = ('Decoupling moved the cost of heavy reads from the writers to the strong reads. In version 5 the ingesters '
           'serve writes and reads alike, and the writers\' push tail rose from %.2f to %.2f seconds when extra '
           'readers arrived. In version 6 the log acknowledges every write in %d milliseconds whatever the load. The '
           'reads that wait for the ingesters to consume took the cost, their tail rising from %.1f to %.1f seconds. '
           'Medians over five seeds, with the spread of the seeds as vertical lines.' % (
               p5[0], p5[-1], round(1000 * p6[0]), w6[0], w6[-1]))
    return Figure('decoupling', s, aria, cap)


def figures(results_path: str) -> list[Figure]:
    """Every figure, in post order, from the results file at results_path."""
    with open(results_path, encoding='utf-8') as f:
        text = f.read()
    return [fig_arity_mimir(text), fig_arity_cairn(text), fig_grains(text), fig_trap(text), fig_skew(text), fig_activation(text),
            fig_window(text), fig_lookback(text), fig_census(text), fig_decoupling(text),
            fig_coverage(text), fig_episodes(text), fig_blame(text), fig_reach(text), fig_probe(text),
            fig_commons(text), fig_divided(text), fig_inspection(text), fig_frontier(text), fig_nesting(text),
            fig_retries(text)]

