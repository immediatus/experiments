"""Every diagram reads at a phone's width and at the post's column width.

The engine places boxes and edges from fractions of a panel, shrinks a label until it fits its box and draws edges
from centre to centre. This module repeats that arithmetic in Python (layout below mirrors boxes(), exit() and the
label placement of the engine in figures/diagrams.py) and checks what a reader sees: every label at 10 px or more,
no box on top of another, no edge passing behind a box it does not end at, and no edge label over a box. Text width
is estimated per character for a wide sans-serif, 0.6 em regular and 0.64 em bold (DejaVu Sans, the Linux default,
runs that wide; Arial and Helvetica run narrower), so a label that fits here fits in every common font.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures')]

import model_path  # noqa: F401
from diagrams import DIAGRAMS  # noqa: E402

WIDTHS = (328, 700)
FLOOR = 10
EM, EM_BOLD = 0.6, 0.64
PAD, GAP, TOP, BOT, INSET = 8, 18, 50, 30, 21


def width(s, size, bold=False):
    return len(s) * size * (EM_BOLD if bold else EM)


def fit(s, max_w, size, bold=False):
    f = size
    while f > 8:
        if width(s, f, bold) <= max_w:
            break
        f -= 1
    return f


def panels(spec, W):
    """Each panel's (index, px, py, pw) at canvas width W, as draw() places them."""
    n = len(spec['panels'])
    cols = min(n, spec['cols']) if W >= spec['bp'] else 1
    pw = (W - 2 * PAD - (cols - 1) * GAP) / cols if cols > 1 else min(W - 2 * PAD, spec['nmax'])
    out = []
    for i in range(n):
        c, r = i % cols, i // cols
        px = PAD + c * (pw + GAP) if cols > 1 else (W - pw) / 2
        out.append((i, px, r * (spec['ph'] + GAP), pw))
    return out


def boxes(spec, p, px, py, pw):
    dh = spec['ph'] - TOP - BOT - 2 * INSET
    out = {}
    for n in p['nodes']:
        max_w = n.get('w', spec['nw']) * pw
        f1 = fit(n['label'], max_w - 14, 12, True)
        w = width(n['label'], f1, True)
        f2 = None
        if n.get('l2'):
            f2 = fit(n['l2'], max_w - 14, 11)
            w = max(w, width(n['l2'], f2))
        w = min(max_w, w + 18)
        h = 38 if n.get('l2') else 26
        cx = max(px + w / 2 + 1, min(px + pw - w / 2 - 1, px + n['x'] * pw))
        cy = py + TOP + INSET + n['y'] * dh
        out[n['id']] = dict(cx=cx, cy=cy, w=w, h=h, k=n['k'], f1=f1, f2=f2, n=n)
    return out


def rect(b, grow=0.0):
    return (b['cx'] - b['w'] / 2 - grow, b['cy'] - b['h'] / 2 - grow, b['cx'] + b['w'] / 2 + grow,
            b['cy'] + b['h'] / 2 + grow)


def exit_point(b, dx, dy):
    m = 3
    if b['k'] == 'med':
        r = b['h'] / 2
        a = max(0.0, b['w'] / 2 - r)
        ty = r / abs(dy) if dy else 1e9
        if abs(dx * ty) <= a:
            t = ty
        else:
            cx = a if dx > 0 else -a
            dc = dx * cx
            t = dc + max(0.0, dc * dc - cx * cx + r * r) ** 0.5
        t += m
    else:
        tx = (b['w'] / 2 + m) / abs(dx) if dx else 1e9
        tz = (b['h'] / 2 + m) / abs(dy) if dy else 1e9
        t = min(tx, tz)
    return b['cx'] + dx * t, b['cy'] + dy * t


def segment(B, e):
    a, b = B[e['a']], B[e['b']]
    dx, dy = b['cx'] - a['cx'], b['cy'] - a['cy']
    d = (dx * dx + dy * dy) ** 0.5
    dx, dy = dx / d, dy / d
    return exit_point(a, dx, dy), exit_point(b, -dx, -dy)


def crosses(p, q, r):
    """Whether segment pq enters the open rectangle r (Liang-Barsky clipping)."""
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for pk, qk in ((-dx, p[0] - r[0]), (dx, r[2] - p[0]), (-dy, p[1] - r[1]), (dy, r[3] - p[1])):
        if pk == 0:
            if qk <= 0:
                return False
            continue
        t = qk / pk
        if pk < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 >= t1:
            return False
    return True


def overlap(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def label_rect(B, e):
    s, t = segment(B, e)
    f = e.get('t', 0.5)
    x, y = s[0] + (t[0] - s[0]) * f, s[1] + (t[1] - s[1]) * f
    lines = e['label'].split('|')
    w = max(width(s_, 11) for s_ in lines)
    h = 14 * len(lines)
    return (x - w / 2 - 3, y - h / 2 - 1, x + w / 2 + 3, y + h / 2 + 1)


def each_panel():
    for name, spec in DIAGRAMS.items():
        for W in WIDTHS:
            for i, px, py, pw in panels(spec, W):
                p = spec['panels'][i]
                yield name, W, i, p, pw, boxes(spec, p, px, py, pw)


class Legible(unittest.TestCase):
    def test_every_node_label_is_drawn_at_ten_pixels_or_more(self):
        small = ['%s@%d p%d: %s (%d px)' % (name, W, i, txt, f)
                 for name, W, i, p, pw, B in each_panel() for b in B.values()
                 for txt, f in ((b['n']['label'], b['f1']), (b['n'].get('l2'), b['f2'])) if txt and f < FLOOR]
        self.assertEqual(small, [])

    def test_every_title_subtitle_and_result_is_drawn_at_ten_pixels_or_more(self):
        small = []
        for name, W, i, p, pw, B in each_panel():
            for key, size, bold in (('title', 13, True), ('sub', 11, False), ('result', 12, True)):
                if p.get(key) and fit(p[key], pw - 8, size, bold) < FLOOR:
                    small.append('%s@%d p%d %s: %s' % (name, W, i, key, p[key]))
        self.assertEqual(small, [])


class Clear(unittest.TestCase):
    def test_no_box_overlaps_another(self):
        hits = []
        for name, W, i, p, pw, B in each_panel():
            ids = list(B)
            for a in range(len(ids)):
                for b in range(a + 1, len(ids)):
                    if overlap(rect(B[ids[a]], 1), rect(B[ids[b]], 1)):
                        hits.append('%s@%d p%d: %s, %s' % (name, W, i, ids[a], ids[b]))
        self.assertEqual(hits, [])

    def test_no_edge_passes_behind_a_box_it_does_not_end_at(self):
        hits = []
        for name, W, i, p, pw, B in each_panel():
            for e in p['edges']:
                s, t = segment(B, e)
                for k, b in B.items():
                    if k not in (e['a'], e['b']) and crosses(s, t, rect(b, 1)):
                        hits.append('%s@%d p%d: %s-%s behind %s' % (name, W, i, e['a'], e['b'], k))
        self.assertEqual(hits, [])

    def test_no_two_edges_cross(self):
        """Two edges that do not share a box never cross: a crossing reads as a junction the model does not have."""
        def side(o, a, b):
            v = (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
            return (v > 1e-9) - (v < -1e-9)
        hits = []
        for name, W, i, p, pw, B in each_panel():
            es = p['edges']
            for a in range(len(es)):
                for b in range(a + 1, len(es)):
                    e, f = es[a], es[b]
                    if {e['a'], e['b']} & {f['a'], f['b']}:
                        continue
                    (p1, p2), (q1, q2) = segment(B, e), segment(B, f)
                    if side(p1, p2, q1) * side(p1, p2, q2) < 0 and side(q1, q2, p1) * side(q1, q2, p2) < 0:
                        hits.append('%s@%d p%d: %s-%s crosses %s-%s' % (name, W, i, e['a'], e['b'], f['a'], f['b']))
        self.assertEqual(hits, [])

    def test_no_edge_label_sits_on_a_box(self):
        hits = []
        for name, W, i, p, pw, B in each_panel():
            for e in p['edges']:
                if e.get('label'):
                    r = label_rect(B, e)
                    hits += ['%s@%d p%d: "%s" on %s' % (name, W, i, e['label'], k)
                             for k, b in B.items() if overlap(r, rect(b))]
        self.assertEqual(hits, [])

    def test_no_two_edge_labels_overlap(self):
        hits = []
        for name, W, i, p, pw, B in each_panel():
            rs = [(e['label'], label_rect(B, e)) for e in p['edges'] if e.get('label')]
            for a in range(len(rs)):
                for b in range(a + 1, len(rs)):
                    if overlap(rs[a][1], rs[b][1]):
                        hits.append('%s@%d p%d: "%s" and "%s"' % (name, W, i, rs[a][0], rs[b][0]))
        self.assertEqual(hits, [])


if __name__ == '__main__':
    unittest.main()
