#!/usr/bin/env python3
"""Review telemetry: score records of real design reviews, or an agent panel's benchmark counts, against the
series' falsification criteria.

A review record (README.md, review-record.schema.json) holds one decision: the members, each verdict with its
phase and position, the later outcome and how it was judged, and optionally the machine reference and when it
was heard, the residual list, the settlements and the attention budget. The scorer validates the records and
computes each criterion's statistic with the model's own estimators, so a team's numbers are comparable with
the posts' predictions. It reports which criteria the records can test and what the others need.

An agent panel is scored from the count record Part 2 reads (data/model_errors.json, written by
model/correlation.py's build_record): accuracy tiers, the latent correlation within each tier, its error floor,
and whether each upgrade lowers the floor.

Usage:
  telemetry/score.py reviews.json [--json]
  telemetry/score.py --panel counts.json [--tiers 4] [--above 0.5] [--json]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Any, Optional

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model'))

from calibration import bernoulli_fit
from correlation import load_counts, pair_counts, tetrachoric_from_counts
from pipeline import settle_in_time
from sensors import error_floor
from upgrade import upgrade_improves

ORDERS = ('blind', 'sequential')
VERDICTS = ('adopt', 'reject')
PHASES = ('blind', 'open')
OUTCOMES = ('better', 'worse', 'unknown')
HEARD = ('first', 'after')
SOURCES = ('model', 'debate', 'advocate', 'mediator', 'critic')
KINDS = ('person', 'agent')
ENDED = ('decided', 'stalled')
FEW = 30   # fewer decisions with outcomes than this cannot refute a criterion against its sampling error


# ---------- validation ----------

def problems(data: Any) -> list[str]:
    """Every problem in a file of review records, one line each, naming the review and the field; empty when the
    records are valid. data: the parsed JSON, an object with a list `reviews`."""
    if not isinstance(data, dict) or not isinstance(data.get('reviews'), list):
        return ['the file must be an object with a list "reviews"']
    out = []
    seen = set()
    for i, r in enumerate(data['reviews']):
        rid = r.get('id', '#%d' % i) if isinstance(r, dict) else '#%d' % i
        if not isinstance(r, dict):
            out.append('%s: a review must be an object' % rid)
            continue
        if rid in seen:
            out.append('%s: id repeats an earlier review' % rid)
        seen.add(rid)
        out += ['%s: missing %s' % (rid, k) for k in ('id', 'title', 'date', 'adopted', 'order', 'members', 'verdicts')
                if k not in r]
        if 'adopted' in r and not isinstance(r['adopted'], bool):
            out.append('%s: adopted must be true or false' % rid)
        if 'order' in r and r['order'] not in ORDERS:
            out.append('%s: order must be one of %s' % (rid, ', '.join(ORDERS)))
        names = set()
        for m in r.get('members') or []:
            if not isinstance(m, dict) or 'id' not in m:
                out.append('%s: a member needs an id' % rid)
                continue
            names.add(m['id'])
            if m.get('kind', 'person') not in KINDS:
                out.append('%s: member %s: kind must be one of %s' % (rid, m['id'], ', '.join(KINDS)))
        for v in r.get('verdicts') or []:
            who = v.get('member')
            if who not in names:
                out.append('%s: verdict by %s, who is not a member' % (rid, who))
            if v.get('verdict') not in VERDICTS:
                out.append('%s: verdict of %s must be one of %s' % (rid, who, ', '.join(VERDICTS)))
            if v.get('phase', 'blind') not in PHASES:
                out.append('%s: phase of %s must be one of %s' % (rid, who, ', '.join(PHASES)))
            if v.get('position') is not None and not isinstance(v['position'], int):
                out.append('%s: position of %s must be a whole number or null' % (rid, who))
        o = r.get('outcome')
        if o is not None and (not isinstance(o, dict) or o.get('design') not in OUTCOMES):
            out.append('%s: outcome.design must be one of %s' % (rid, ', '.join(OUTCOMES)))
        ref = r.get('reference')
        if ref is not None:
            if ref.get('verdict') not in VERDICTS:
                out.append('%s: reference.verdict must be one of %s' % (rid, ', '.join(VERDICTS)))
            if ref.get('heard') not in HEARD:
                out.append('%s: reference.heard must be one of %s' % (rid, ', '.join(HEARD)))
            if ref.get('source') not in SOURCES:
                out.append('%s: reference.source must be one of %s' % (rid, ', '.join(SOURCES)))
        for s in r.get('settlements') or []:
            if not isinstance(s.get('minutes'), (int, float)) or s['minutes'] < 0:
                out.append('%s: a settlement needs minutes, zero or more' % rid)
        k = r.get('disagreements')
        if k is not None and (isinstance(k, bool) or not isinstance(k, int) or k < 0):
            out.append('%s: disagreements must be a whole number, zero or more' % rid)
        if 'ended' in r and r['ended'] not in ENDED:
            out.append('%s: ended must be one of %s' % (rid, ', '.join(ENDED)))
        if r.get('ended') == 'stalled' and r.get('adopted') is True:
            out.append('%s: a stalled review cannot be adopted' % rid)
    return out


# ---------- review statistics ----------

def _known(reviews: list[dict]) -> list[dict]:
    """The reviews whose design was later judged better or worse."""
    return [r for r in reviews if (r.get('outcome') or {}).get('design') in ('better', 'worse')]


def _error(verdict: str, design: str) -> bool:
    """A verdict is an error when it adopts a worse design or rejects a better one."""
    return (verdict == 'adopt') != (design == 'better')


def error_vectors(reviews: list[dict]) -> dict[str, list[bool]]:
    """Each member's errors, True where the member's verdict disagreed with the later outcome, in the order of the
    reviews with a known outcome on which the member gave a verdict."""
    out: dict[str, list[bool]] = {}
    for r in _known(reviews):
        for v in r['verdicts']:
            out.setdefault(v['member'], []).append(_error(v['verdict'], r['outcome']['design']))
    return out


def _pair_rhos(reviews: list[dict]) -> list[float]:
    """The latent correlation of each pair's errors over the reviews both judged, by the tetrachoric estimator
    Part 2 uses; pairs it cannot estimate (a member who never errs, or always does) are left out, as there."""
    by_review = [{v['member']: _error(v['verdict'], r['outcome']['design']) for v in r['verdicts']} for r in _known(reviews)]
    members = sorted({m for d in by_review for m in d})
    rhos = []
    for i, a in enumerate(members):
        for b in members[i + 1:]:
            both = [(not d[a], not d[b]) for d in by_review if a in d and b in d]
            if not both:
                continue
            try:
                rhos.append(tetrachoric_from_counts(*pair_counts([x for x, _ in both], [y for _, y in both])))
            except ValueError:
                continue
    return rhos


def _rate(k: int, n: int) -> Optional[float]:
    return k / n if n else None


def _whole(x: float):
    """x as a whole number when it is one, so that reports print minutes as people write them."""
    return int(x) if float(x).is_integer() else x


def review_statistics(reviews: list[dict]) -> dict:
    """Every statistic the criteria read, from valid review records (see problems): member errors, the majority's
    and the decision's error, the mean latent correlation and the floor it implies, adoption by vote order and by
    when the reference was heard, dissent under anonymity, departures from a reference heard after, the residual
    list's catch, and attention against the budget. Rates are None where no record carries what they need."""
    known = _known(reviews)
    errs = error_vectors(reviews)
    member_error = {m: math.fsum(v) / len(v) for m, v in sorted(errs.items())}
    majority = [sum(v['verdict'] == 'adopt' for v in r['verdicts']) * 2 > len(r['verdicts']) for r in known]
    rhos = _pair_rhos(reviews)
    rho = math.fsum(rhos) / len(rhos) if rhos else None
    p = math.fsum(member_error.values()) / len(member_error) if member_error else None
    floor = error_floor(p, max(rho, 1e-9)) if p is not None and rho is not None and p < 0.5 else None
    by_order = {o: {'worse': 0, 'worse_adopted': 0, 'better': 0, 'better_adopted': 0} for o in ORDERS}
    by_heard: dict[str, dict] = {}
    for r in known:
        d = r['outcome']['design']
        by_order[r['order']][d] += 1
        by_order[r['order']][d + '_adopted'] += r['adopted']
        ref = r.get('reference')
        if ref:
            cell = by_heard.setdefault(ref['source'], {h: {'worse': 0, 'worse_adopted': 0, 'better': 0, 'better_adopted': 0}
                                                       for h in HEARD})[ref['heard']]
            cell[d] += 1
            cell[d + '_adopted'] += r['adopted']
    dissent: dict[str, list[int]] = {}
    for r in reviews:
        if 'anonymous' not in r:
            continue
        endorsed = {m['id']: bool(m.get('endorsed_incumbent')) for m in r['members']}
        for v in r['verdicts']:
            key = '%s, %s' % ('anonymous' if r['anonymous'] else 'open', 'endorsed' if endorsed.get(v['member']) else 'not endorsed')
            cell = dissent.setdefault(key, [0, 0])
            cell[0] += (v['verdict'] == 'adopt') != r['adopted']
            cell[1] += 1
    after = [r for r in reviews if (r.get('reference') or {}).get('heard') == 'after']
    blind = [(v['verdict'], r['reference']['verdict']) for r in after for v in r['verdicts'] if v.get('phase', 'blind') == 'blind']
    flawed = [r for r in reviews if r.get('flaw')]
    in_list = sum(r['flaw'] in (r.get('listed') or []) for r in flawed)
    added = sum(r['flaw'] in (r.get('added') or []) and r['flaw'] not in (r.get('listed') or []) for r in flawed)  # integer sum
    clock = clock_statistics(reviews)
    spent = [r for r in reviews if 'budget_minutes' in r or r.get('settlements')]
    minutes = [math.fsum(s['minutes'] for s in r.get('settlements') or []) for r in spent]
    return {
        'reviews': len(reviews), 'with_outcome': len(known),
        'member_error': member_error,
        'majority_error': _rate(sum(m != (r['outcome']['design'] == 'better') for m, r in zip(majority, known)), len(known)),
        'decision_error': _rate(sum(r['adopted'] != (r['outcome']['design'] == 'better') for r in known), len(known)),
        'latent_rho': rho, 'pairs': len(rhos), 'floor': floor,
        'by_order': by_order, 'by_reference_heard': by_heard,
        'dissent': {k: {'dissents': c[0], 'verdicts': c[1], 'rate': c[0] / c[1]} for k, c in sorted(dissent.items())},
        'departure_rate': _rate(sum(a != b for a, b in blind), len(blind)),
        'clock': clock,
        'residual': {'flaws': len(flawed), 'in_list': in_list, 'added_by_holders': added, 'missed': len(flawed) - in_list - added},
        'attention': {'reviews': len(spent), 'settlements': sum(len(r.get('settlements') or []) for r in spent),  # integer sum
                      'minutes': _whole(math.fsum(minutes)),
                      'budget_minutes': _whole(math.fsum(r.get('budget_minutes', 0) for r in spent)),
                      'over_budget': sum(m > r['budget_minutes'] for m, r in zip(minutes, spent) if 'budget_minutes' in r)},
    }


PATIENCE = [0.5 + 0.0005 * i for i in range(1001)]   # share kept per disagreement, the grid searched
DEADLINE = [0.5 * i for i in range(1, 121)]          # window in mean settlement times, the grid searched


def clock_statistics(reviews: list[dict]) -> dict:
    """F23 on records that state how many disagreements a decision raised and whether it ended in a verdict or
    stalled: decisions by that count, and, given two counts or more, the two laws of Part 4's Proposition 8 fitted
    by maximum likelihood as Part 4 fits the IESG's ballots: a constant share kept per disagreement, the law of
    memoryless patience and of disagreements fatal one by one, and a hard deadline, in mean settlement times."""
    timed = [r for r in reviews if r.get('ended') in ENDED and isinstance(r.get('disagreements'), int)]
    by: dict[str, dict] = {}
    for r in sorted(timed, key=lambda r: r['disagreements']):
        cell = by.setdefault(str(r['disagreements']), {'reviews': 0, 'decided': 0})
        cell['reviews'] += 1
        cell['decided'] += r['ended'] == 'decided'
    out: dict = {'reviews': len(timed), 'by_disagreements': by}
    if len(by) >= 2:
        ks = [r['disagreements'] for r in timed]
        ys = [r['ended'] == 'decided' for r in timed]
        ll, base, q = bernoulli_fit(ks, ys, lambda k, q: q ** k, PATIENCE)
        out['constant_share'] = {'kept_per_disagreement': q, 'decided_with_none': base, 'log_likelihood': ll}
        ll, base, x = bernoulli_fit(ks, ys, lambda k, x: settle_in_time(k, x, 1.0), DEADLINE)
        out['deadline'] = {'window_in_settlements': x, 'decided_with_none': base, 'log_likelihood': ll}
    return out


# ---------- criteria ----------

def _criterion(cid: str, name: str, section: str, needs: str, testable: bool, observed: Any, n: int) -> dict:
    """One criterion's entry; n is the number of records its statistic rests on."""
    note = '' if not testable else ('few records: %d, fewer than %d cannot refute it' % (n, FEW) if n < FEW else '')
    return {'id': cid, 'name': name, 'prediction': section, 'testable': testable, 'needs': '' if testable else needs,
            'observed': observed if testable else None, 'note': note}


def criteria(reviews: list[dict]) -> list[dict]:
    """The falsification criteria review records can test, each with whether these records can, what it needs
    when they cannot, the observed statistic, and the section of reproduce.py whose prediction it is compared with
    (docs/FALSIFICATION.md). Criteria that need a designed study rather than review records are listed as such."""
    s = review_statistics(reviews)
    n = s['with_outcome']
    known = _known(reviews)
    orders = {r['order'] for r in known}
    def heard(source: str) -> set:
        return {r['reference']['heard'] for r in known if (r.get('reference') or {}).get('source') == source}
    after = sum((r.get('reference') or {}).get('heard') == 'after' for r in reviews)
    anon = {r.get('anonymous') for r in reviews if 'anonymous' in r}
    endorsed = any(m.get('endorsed_incumbent') for r in reviews for m in r['members'])
    out = [
        _criterion('F1', 'Correlated experience sets a floor', 'T1, T2',
                   'later outcomes on reviews with at least three members', n > 0 and s['pairs'] > 0,
                   {'majority_error': s['majority_error'], 'floor': s['floor'], 'latent_rho': s['latent_rho']}, n),
        _criterion('F2', 'Sequential votes lock in', 'T3, T8', 'outcomes on both blind and sequential reviews',
                   orders >= set(ORDERS), s['by_order'], n),
        _criterion('F3', 'The endorsed senior stays silent', 'T4',
                   'reviews with and without an anonymous channel, and members marked endorsed_incumbent',
                   anon >= {True, False} and endorsed, s['dissent'], len(reviews)),
        _criterion('F23', 'The clock: a constant share or a cliff', 'T44, T45, T49',
                   'decisions that record their disagreements and whether they were decided or stalled, at two counts '
                   'of disagreements or more', len(s['clock']['by_disagreements']) >= 2, s['clock'], s['clock']['reviews']),
        _criterion('F14', 'A debate heard first captures the panel', 'T31',
                   'outcomes on reviews with a debate as reference, heard first on some and after on others',
                   heard('debate') >= set(HEARD), s['by_reference_heard'].get('debate'), n),
        _criterion('F15', 'A persuasive single advocate captures the review', 'T31',
                   'outcomes on reviews with an advocate as reference, heard first on some and after on others',
                   heard('advocate') >= set(HEARD), s['by_reference_heard'].get('advocate'), n),
        _criterion('F20', 'The residual surfaces unwritten facts', 'T39, T41',
                   'reviews that record the flawed piece, the listed pieces and the pieces holders added',
                   s['residual']['flaws'] > 0, s['residual'], s['residual']['flaws']),
        _criterion('F25', 'The departure rate shows capture', 'T39', 'a reference heard after blind verdicts',
                   s['departure_rate'] is not None, {'departure_rate': s['departure_rate']}, after),
        _criterion('F22', 'Holders find what the list misses', 'T42',
                   'reviews that record the flawed piece, the listed pieces and the pieces holders added',
                   s['residual']['flaws'] > 0, s['residual'], s['residual']['flaws']),
    ]
    study = ('F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F12', 'F13', 'F16', 'F17', 'F18', 'F19', 'F21', 'F24')
    out += [{'id': c, 'name': '', 'prediction': '', 'testable': False, 'needs': 'a designed study; see docs/FALSIFICATION.md',
             'observed': None, 'note': ''} for c in study]
    out += [{'id': c, 'name': '', 'prediction': '', 'testable': False, 'needs': 'an agent panel: score.py --panel',
             'observed': None, 'note': ''} for c in ('F10', 'F11')]
    return out


# ---------- agent panels ----------

def panel_tiers(path: str, tiers: int = 4, above: float = 0.5) -> list[dict]:
    """An agent panel's count record (Part 2's format) split by accuracy into `tiers` of equal size among the models
    more accurate than `above`, as Part 2 splits HELM. Each tier: its models, mean error, mean latent correlation
    over its pairs with every cell nonzero, the error floor, and whether moving up from the tier below lowers it
    (upgrade_improves) and raises the correlation."""
    rec = load_counts(path)
    acc = {m: v['accuracy'] for m, v in rec['models'].items()}
    strong = sorted((m for m in acc if acc[m] > above), key=lambda m: acc[m])
    k = len(strong) // tiers
    if k < 2:
        raise ValueError('need at least two models above %.2f per tier' % above)
    groups = [strong[i * k:(i + 1) * k] if i < tiers - 1 else strong[(tiers - 1) * k:] for i in range(tiers)]
    out = []
    for g in groups:
        members = set(g)
        rhos = []
        for key, c in rec['pairs'].items():
            a, b = key.split('|')
            if a in members and b in members and c['n10'] * c['n01'] * c['n11'] * c['n00'] > 0:
                rhos.append(tetrachoric_from_counts(c['n11'], c['n10'], c['n01'], c['n00']))
        p = 1.0 - math.fsum(acc[m] for m in g) / len(g)
        rho = math.fsum(rhos) / len(rhos)
        tier = {'models': g, 'error': p, 'latent_rho': rho, 'floor': error_floor(p, rho)}
        if out:
            tier['upgrade_lowers_floor'] = upgrade_improves(out[-1]['error'], out[-1]['latent_rho'], p, rho)
            tier['correlation_rises'] = rho > out[-1]['latent_rho']
        out.append(tier)
    return out


# ---------- command line ----------

def _fmt(x: Any) -> str:
    return '-' if x is None else ('%.4f' % x if isinstance(x, float) else str(x))


def render(reviews: list[dict]) -> str:
    """The text report: the headline statistics, then each criterion."""
    s = review_statistics(reviews)
    lines = ['%d reviews, %d with a judged outcome' % (s['reviews'], s['with_outcome']),
             'member error: %s' % ', '.join('%s %.2f' % kv for kv in s['member_error'].items()),
             'majority error %s, decision error %s, latent rho %s over %d pairs, floor %s'
             % (_fmt(s['majority_error']), _fmt(s['decision_error']), _fmt(s['latent_rho']), s['pairs'], _fmt(s['floor'])),
             'attention: %(settlements)d settlements, %(minutes)s minutes against %(budget_minutes)s budgeted; '
             'reviews over budget: %(over_budget)d' % s['attention']]
    if 'constant_share' in s['clock']:
        c = s['clock']
        lines.append('clock: %d decisions; a constant share keeps %.4f per disagreement (log-likelihood %.2f), a deadline '
                     'of %.1f settlements gives %.2f' % (c['reviews'], c['constant_share']['kept_per_disagreement'],
                                                 c['constant_share']['log_likelihood'], c['deadline']['window_in_settlements'],
                                                 c['deadline']['log_likelihood']))
    lines.append('')
    for c in criteria(reviews):
        if c['testable']:
            lines.append('%-4s testable  %s (compare %s)%s' % (c['id'], c['name'], c['prediction'],
                                                             ('; ' + c['note']) if c['note'] else ''))
        else:
            lines.append('%-4s not yet   needs %s' % (c['id'], c['needs']))
    return '\n'.join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    """The command line: score review records, or with --panel an agent panel's count record. Returns 0, or 2 for
    records that fail validation, with each problem on standard error."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('file')
    ap.add_argument('--panel', action='store_true')
    ap.add_argument('--tiers', type=int, default=4)
    ap.add_argument('--above', type=float, default=0.5)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    if args.panel:
        tiers = panel_tiers(args.file, args.tiers, args.above)
        if args.json:
            print(json.dumps(tiers, indent=2))
        else:
            for i, t in enumerate(tiers):
                more = '' if i == 0 else '  upgrade lowers the floor: %s, correlation rises: %s' % (
                    'yes' if t['upgrade_lowers_floor'] else 'no', 'yes' if t['correlation_rises'] else 'no')
                print('tier %d  %d models  error %.4f  latent rho %.4f  floor %.4f%s'
                      % (i + 1, len(t['models']), t['error'], t['latent_rho'], t['floor'], more))
        return 0
    with open(args.file, encoding='utf-8') as f:
        data = json.load(f)
    found = problems(data)
    if found:
        print('\n'.join('score: %s' % p for p in found), file=sys.stderr)
        return 2
    reviews = data['reviews']
    print(json.dumps({'statistics': review_statistics(reviews), 'criteria': criteria(reviews)}, indent=2)
          if args.json else render(reviews))
    return 0


if __name__ == '__main__':
    sys.exit(main())
