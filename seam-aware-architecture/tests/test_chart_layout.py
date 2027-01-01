"""Every chart's text reads at a phone's width and at the post's column width.

The posts draw each chart with one canvas engine from the specification figures/figspec.py writes. This module
repeats the engine's text placement in Python (text_boxes below mirrors draw(): the tick labels, the axis titles and
the txt elements, with the narrow margins, font and labels below 560 px) and checks what a reader sees: no text past
the canvas and no two texts on top of each other. Text width is estimated as in test_diagram_layout, 0.6 em regular
and 0.64 em bold, the width of DejaVu Sans, so text that fits here fits in the narrower common fonts too.
"""
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'figures'), os.path.join(HERE, '..', '..', 'tools')]

from figspec import figures  # noqa: E402

RESULTS = os.path.join(HERE, '..', 'expected', 'results.txt')
WIDTHS = (328, 360, 700)  # a phone, a larger phone, the post's column
NARROW = 560  # below this the engine takes the narrow margins, a 9 px font and the short labels
EM, EM_BOLD = 0.6, 0.64
SLACK = 1.0  # px of overlap allowed between two boxes, for rounding
INSET = 2.0  # px every text keeps from the canvas edge, since text that touches it reads as cut off


def scale(axis, v):
    if axis.get('log'):
        return (math.log(v) - math.log(axis['lo'])) / (math.log(axis['hi']) - math.log(axis['lo']))
    return (v - axis['lo']) / (axis['hi'] - axis['lo'])


def box(s, x, y, size, align='left', baseline='middle', bold=False):
    """The rectangle (x0, y0, x1, y1) a text covers when the engine draws it at (x, y)."""
    w = len(s) * size * (EM_BOLD if bold else EM)
    x0 = {'left': x, 'center': x - w / 2, 'right': x - w}[align or 'left']
    y0 = {'top': y, 'middle': y - size / 2, 'bottom': y - size}[baseline or 'middle']
    return (x0, y0, x0 + w, y0 + size)


def text_boxes(spec, W):
    """Each text the engine draws at canvas width W, as (label, rectangle)."""
    nar = W < NARROW
    fs = 9 if nar else 11
    L, R = spec['ml'][0 if nar else 1], spec['mr'][0 if nar else 1]
    T, H = spec['mt'], spec['h']
    pw, ph = W - L - R, H - T - spec['mb']

    def X(v):
        return L + pw * scale(spec['X'], v)

    def Y(v, k='L'):
        return T + ph * (1 - scale(spec['R'] if k == 'R' else spec['Y'], v))

    out = []
    for v, s in spec['Y']['ticks']:
        out.append((s, box(s, L - 5, round(Y(v)) + 0.5, fs, 'right')))
    if spec.get('R'):
        for v, s in spec['R']['ticks']:
            out.append((s, box(s, L + pw + 5, Y(v, 'R'), fs)))
    for v, s in (spec['X'].get('nticks') if nar and spec['X'].get('nticks') else spec['X']['ticks']):
        f = scale(spec['X'], v)
        out.append((s, box(s, X(v), T + ph + 6, fs, 'left' if f < 0.01 else 'right' if f > 0.99 else 'center', 'top')))

    def title(axis):
        return axis.get('ntitle') if nar and axis.get('ntitle') else axis['title']
    out.append((title(spec['Y']), box(title(spec['Y']), L, 4, fs, 'left', 'top')))
    if spec.get('R'):
        out.append((title(spec['R']), box(title(spec['R']), L + pw, 4, fs, 'right', 'top')))
    out.append((title(spec['X']), box(title(spec['X']), L + pw, H - 2, fs, 'right', 'bottom')))
    for e in spec['els']:
        if e['t'] != 'txt':
            continue
        s = e['n'] if nar and 'n' in e else e['s']
        if s:
            x, y = X(e['x']) + e.get('dx', 0), Y(e['y'], e.get('ax', 'L')) + e.get('dy', 0)
            out.append((s, box(s, x, y, fs, e.get('al'), e.get('bl'), e.get('b', False))))
    return out


def overlaps(a, b):
    return min(a[2], b[2]) - max(a[0], b[0]) > SLACK and min(a[3], b[3]) - max(a[1], b[1]) > SLACK


class ChartText(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.figs = figures(RESULTS)

    def test_no_text_runs_past_the_canvas(self):
        for f in self.figs:
            for W in WIDTHS:
                for s, (x0, y0, x1, y1) in text_boxes(f.spec, W):
                    with self.subTest(chart=f.name, W=W, text=s):
                        self.assertGreaterEqual(x0, INSET)
                        self.assertLessEqual(x1, W - INSET)
                        self.assertGreaterEqual(y0, INSET)
                        self.assertLessEqual(y1, f.spec['h'] - INSET)

    def test_no_two_texts_overlap(self):
        for f in self.figs:
            for W in WIDTHS:
                boxes = text_boxes(f.spec, W)
                for i, (s, a) in enumerate(boxes):
                    for t, b in boxes[i + 1:]:
                        with self.subTest(chart=f.name, W=W, texts=(s, t)):
                            self.assertFalse(overlaps(a, b))


if __name__ == '__main__':
    unittest.main()
