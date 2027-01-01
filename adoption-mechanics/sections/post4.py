"""Sections of Post 4, the attention budget: the decision window measured on the IESG's public ballots: T44; the two
clocks of a review: T45; the attention budget as rational inattention: T47; the Rust project's design proposals: T49;
the robustness of T44: T52; the energy budget under a joint sweep of its constants: T54; the timing test bounded for
censoring: T58; the deadline refitted with the measured clearing times: T60; the meeting settling only its
disagreeing pairs: T63; the attention curves behind the attention figure: T65."""
import json
import math
import random
from statistics import median, quantiles

from attention import attention_threshold, inattentive_runs, information, loafing_panel, precision_from_information
from calibration import (
    bernoulli_fit,
    chi_square_tail,
    deviance_bootstrap,
    fate_summary,
    log_slope,
    slower_share,
    slower_share_interval,
)
from datafiles import path as datafile
from energy import review_energy
from pipeline import (
    bikeshed,
    empirical_deadline,
    laplace_empirical,
    laplace_exponential,
    patience_survival,
    settle_in_time,
)

TRIALS = 20000


PERIODS = ((2008, 2024), (2008, 2015), (2016, 2024))
TOP = 7   # objections pooled from this count up


def _iesg_rows(first: int, last: int) -> list[dict]:
    """The stored IESG Approve ballots on drafts created from year `first` to `last`, both included."""
    with open(datafile('ietf_iesg_ballots.json'), encoding='utf-8') as f:
        return [r for r in json.load(f)['rows'] if first <= r['year'] <= last]


def _by_objections(rows: list[dict]) -> dict[int, list[dict]]:
    """Ballots grouped by the number of directors who held a DISCUSS, from TOP up pooled at TOP."""
    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(min(r['objections'], TOP), []).append(r)
    return out


LAWS = (('geometric', lambda k, q: q ** k, [0.95 + 0.0005 * i for i in range(101)]),
        ('deadline', lambda k, x: settle_in_time(k, x, 1.0), [0.5 * i for i in range(2, 121)]))


def t44():
    print('T44 the decision window measured on the IESG\'s public ballots (IETF Datatracker, Approve ballots on drafts, '
          'retrieved 2026-11-28): each DISCUSS is a disagreement the document must settle, cleared when its director '
          'moves to Yes, No Objection, Abstain or Recuse; approval is the IESG approving the document before any later '
          'ballot on it. Rows "period": first | last | ballots | approved | DISCUSS cleared | left (No Record) | still '
          'open | clearing days: median, quartiles, mean | mean over median (1.44 for an exponential) | exponent of the '
          'growth of median days to approval over 1 to 6 objections | unapproved ballots | of them with a DISCUSS still '
          'open | DISCUSS cleared by Abstain, which drops the block and may keep the disagreement. Rows "law", per period, two laws of approval against objections k fitted by maximum likelihood to '
          'every ballot: approval with none times q to the k (geometric: memoryless patience, Proposition 8), or times '
          'the chance k settlements of mean one fit a deadline x (deadline): law | first | last | log-likelihood | '
          'approval with none | q or x | deviance against one free rate per count of objections | its degrees of '
          'freedom | the chance of a deviance that large if the law holds. Rows "objections", for the first period: '
          'objections (%d: %d or more) | ballots | share approved | its standard error | geometric law | deadline law '
          '(each the mean over the ballots of the group) | median clearing days | median days to approval. Rows '
          '"clearing", for the first period: objections | DISCUSS cleared | median clearing days | the same per '
          'objection; and the exponent of median clearing days against objections over 1 to 6 (0 if each objection is '
          'settled on its own, 1 if one owner divides its time among them). Rows "timing", for the first period: the '
          'objections counted (all, 1 to 3, 4 or more) | the chance that a ballot never approved cleared its objections '
          'more slowly than an approved ballot with as many objections, by the mean of log(1 + clearing days) over its '
          'cleared objections (one half if objections are fatal independently of time, above one half if patience runs '
          'out with time) | pairs compared | ballots never approved among them' % (TOP, TOP))
    fits = {}
    for first, last in PERIODS:
        rows = _iesg_rows(first, last)
        groups = _by_objections(rows)
        cleared = [d for r in rows for d in r['cleared']]
        q1, q2, q3 = quantiles(cleared, n=4, method='inclusive')
        mean = math.fsum(cleared) / len(cleared)
        days = {k: median(r['days_to_approval'] for r in g if r['approved']) for k, g in groups.items()}
        growth = log_slope(list(range(1, 7)), [days[k] - days[0] for k in range(1, 7)])
        dead = [r for r in rows if not r['approved']]
        print('  period | %d | %d | %d | %d | %d | %d | %d | %.1f | %.1f | %.1f | %.1f | %.2f | %.2f | %d | %d | %d'
              % (first, last, len(rows), sum(r['approved'] for r in rows), len(cleared), sum(r['left'] for r in rows),  # integer sum
                 sum(r['open'] for r in rows), q2, q1, q3, mean, mean / q2, growth, len(dead),  # integer sum
                 sum(r['open'] > 0 for r in dead), sum(r['abstained'] for r in rows)))  # integer sum
        ks, ys = [r['objections'] for r in rows], [r['approved'] for r in rows]
        saturated = _saturated(ks, ys)
        free = len(set(ks)) - 2
        for name, law, grid in LAWS:
            ll, b, theta = bernoulli_fit(ks, ys, law, grid)
            deviance = 2 * (saturated - ll)
            print('  law | %s | %d | %d | %.2f | %.4f | %.4f | %.2f | %d | %.4f'
                  % (name, first, last, ll, b, theta, deviance, free, chi_square_tail(deviance, free)))
            fits.setdefault((first, last), {})[name] = (law, b, theta)
    rows = _iesg_rows(*PERIODS[0])
    fit = fits[PERIODS[0]]
    for k, g in sorted(_by_objections(rows).items()):
        share = sum(r['approved'] for r in g) / len(g)  # integer sum
        predicted = [math.fsum(fit[name][1] * fit[name][0](r['objections'], fit[name][2]) for r in g) / len(g)
                     for name, _, _ in LAWS]
        clearing = [d for r in g for d in r['cleared']]
        days = median(r['days_to_approval'] for r in g if r['approved'])
        print('  objections | %d | %d | %.4f | %.4f | %.4f | %.4f | %s | %.0f'
              % (k, len(g), share, math.sqrt(share * (1 - share) / len(g)), predicted[0], predicted[1],
                 '%.1f' % median(clearing) if clearing else '-', days))
    medians = {}
    for k in range(1, TOP + 1):
        clearing = [d for r in rows if r['objections'] == k for d in r['cleared']]
        medians[k] = median(clearing)
        print('  clearing | %d | %d | %.1f | %.2f' % (k, len(clearing), medians[k], medians[k] / k))
    print('  clearing exponent | %.3f' % log_slope(list(range(1, 7)), [medians[k] for k in range(1, 7)]))
    for label, keep in (('all', lambda k: k >= 1), ('1 to 3', lambda k: 1 <= k <= 3), ('4 or more', lambda k: k >= 4)):
        strata = _speeds(rows, keep)
        share, pairs = slower_share(strata)
        print('  timing | %s | %.4f | %d | %d' % (label, share, pairs, sum(len(d) for d, _ in strata.values())))  # integer sum


def _speeds(rows: list[dict], keep) -> dict:
    """For each count of objections that `keep` admits, the settling speed of each ballot never approved and of each
    approved one, as slower_share takes them: the mean of log(1 + clearing days) over the ballot's cleared
    objections, for ballots that cleared at least one."""
    out: dict[int, tuple[list, list]] = {}
    for r in rows:
        if keep(r['objections']) and r['cleared']:
            speed = math.fsum(math.log1p(d) for d in r['cleared']) / len(r['cleared'])
            out.setdefault(r['objections'], ([], []))[0 if not r['approved'] else 1].append(speed)
    return out


def _saturated(ks: list[int], approved: list[bool]) -> float:
    """The log-likelihood of one free approval rate for each count of objections: the ceiling any law can reach."""
    groups: dict[int, list[int]] = {}
    for k, y in zip(ks, approved):
        c = groups.setdefault(k, [0, 0])
        c[0] += 1
        c[1] += bool(y)
    return math.fsum(a * math.log(a / n) + (n - a) * math.log(1 - a / n) for n, a in groups.values() if 0 < a < n)


def _iesg_shape() -> list[float]:
    """The IESG's clearing times, 2008 to 2024, rescaled to a mean of one: the measured shape of a settlement."""
    cleared = [d for r in _iesg_rows(*PERIODS[0]) for d in r['cleared']]
    mean = math.fsum(cleared) / len(cleared)
    return [d / mean for d in cleared]


def t45():
    print('T45 the two clocks of a review: a review consulting g groups must settle the g(g - 1)/2 pairwise '
          'disagreements one at a time, each taking a week on average, against a hard deadline of 13 weeks or against '
          'patience that runs out at a memoryless moment, 13 weeks on average (Proposition 8). Rows "groups": g | pairs '
          '| deadline, exponential settlements | patience, exponential settlements | patience, settlements shaped like '
          'the IESG\'s clearing times (T44) rescaled to a mean of one week | the IESG\'s own factor per objection '
          '(T44, geometric law) applied per pair. Rows "halves": the clock | the fewest groups at which the chance of '
          'deciding falls below one half. Rows "triviality": the law of triviality of T27 at steepness 0 and 0.75 under '
          'each clock, a quarter of a week per settlement: clock | steepness | pieces 1, 2, 4, 8: decides and accepted; '
          '4,000 draws, seed 1')
    shape = laplace_empirical(_iesg_shape())
    rows = _iesg_rows(*PERIODS[0])
    _, law, grid = LAWS[0]
    _, _, q = bernoulli_fit([r['objections'] for r in rows], [r['approved'] for r in rows], law, grid)
    clocks = (('deadline', lambda n: settle_in_time(n, 13.0, 1.0)),
              ('patience', lambda n: patience_survival(n, 13.0, laplace_exponential(1.0))),
              ('patience, measured shape', lambda n: patience_survival(n, 13.0, shape)),
              ('the IESG\'s factor', lambda n: q ** n))
    for g in range(2, 11):
        n = g * (g - 1) // 2
        print('  groups | %d | %d | %s' % (g, n, ' | '.join('%.4f' % f(n) for _, f in clocks)))
    for name, f in clocks:
        print('  halves | %s | %d' % (name, next(g for g in range(2, 100) if f(g * (g - 1) // 2) < 0.5)))
    for law in ('deadline', 'patience'):
        for steepness in (0.0, 0.75):
            print('  triviality | %s | %.2f | %s' % (law, steepness, ' '.join(
                '%.4f' % bikeshed(p, 4000, 1, steepness=steepness, law=law)[2] for p in (1, 2, 4, 8))))


def t47():
    print('T47 the attention budget as rational inattention (Proposition 10): information in nats about a binary '
          'question with an even prior. Rows "member": precision | nats it takes | the public log-odds at which the '
          'member stops attending and follows the room | the cost per nat that makes that precision optimal. Rows '
          '"spread": a reviewer of precision 0.7 alone whose attention is spread evenly over 1, 2, 4 and 8 pieces | '
          'precision on each. Rows "loafing": attention falling as n to the minus the given exponent in a room of n, '
          'against a reviewer of precision 0.7 alone, errors correlated at 0.25: exponent | the best odd panel size '
          'up to 61 | its majority error | the majority error at 15 | at 61. Rows "first speaker" (Proposition 10 (iv)): '
          'precision | the share of 30-member sequences of rationally inattentive members whose public belief ends on '
          'the wrong side | the mean number who bought any information; 20,000 runs, seed 9; and, for comparison, the '
          'majority error of 15 members answering blind, errors correlated at 0.25')
    for q in (0.6, 0.7, 0.8):
        x = attention_threshold(q)
        print('  member | %.1f | %.4f | %.4f | %.4f' % (q, information(q), x, 1.0 / x))
    nats = information(0.7)
    print('  spread | %s' % ' '.join('%.4f' % precision_from_information(nats / m) for m in (1, 2, 4, 8)))
    for loaf in (0.0, 0.1, 0.25, 0.5):
        sizes = list(range(1, 62, 2))
        errors = [loafing_panel(n, 0.7, 0.25, loaf) for n in sizes]
        k = errors.index(min(errors))
        print('  loafing | %.2f | %d | %.4f | %.4f | %.4f' % (loaf, sizes[k], errors[k], loafing_panel(15, 0.7, 0.25, loaf),
                                                            errors[-1]))
    for q in (0.6, 0.7, 0.8):
        wrong, attending = inattentive_runs(30, q, 20000, 9)
        print('  first speaker | %.1f | %.4f | %.2f | %.4f' % (q, wrong, attending, loafing_panel(15, q, 0.25, 0.0)))


def _rfcs(first: int, last: int) -> list[dict]:
    """The stored Rust RFC rows opened from year `first` to `last`, both included."""
    with open(datafile('rust_rfcs.json'), encoding='utf-8') as f:
        return [r for r in json.load(f)['rows'] if first <= r['year'] <= last]


def t49():
    print('T49 the Rust project\'s design proposals (GitHub, rust-lang/rfcs, pull requests that are proposals, retrieved '
          '2026-11-29): a proposal is accepted when merged; rejected when closed after a final comment period or the '
          'label closed; postponed by label; died when closed with no recorded decision. Rows "period", proposals routed '
          'to at least one team: first | last | decided | accepted | rejected | postponed | died | share of the '
          'failures with no recorded decision | median days open: accepted, rejected, died | median comments: '
          'accepted, rejected, died. Row "unrouted": decided proposals routed to no team, left out above | accepted. '
          'Rows "teams", 2017 to 2024: teams routed to (3: 3 or more) | decided | share accepted | its standard error | '
          'share that died')
    for first, last in ((2017, 2024), (2017, 2020), (2021, 2024)):
        s = fate_summary([r for r in _rfcs(first, last) if r['teams'] > 0])
        days, comments = s['median_days'], s['median_comments']
        print('  period | %d | %d | %d | %d | %d | %d | %d | %.4f | %.1f %.1f %.1f | %.0f %.0f %.0f'
              % (first, last, s['decided'], s['accepted'], s['rejected'], s['postponed'], s['died'], s['without_a_no'],
                 days['accepted'], days['rejected'], days['died'], comments['accepted'], comments['rejected'],
                 comments['died']))
    rows = _rfcs(2017, 2024)
    u = fate_summary([r for r in rows if r['teams'] == 0])
    print('  unrouted | %d | %d' % (u['decided'], u['accepted']))
    for k in (1, 2, 3):
        g = fate_summary([r for r in rows if min(r['teams'], 3) == k])
        share = g['accepted'] / g['decided']
        print('  teams | %d | %d | %.4f | %.4f | %.4f' % (k, g['decided'], share, math.sqrt(share * (1 - share) / g['decided']),
                                                       g['died'] / g['decided']))


def t52():
    print('T52 the robustness of T44: the deviance of each law against one free rate per count of objections, with its '
          'parametric bootstrap p-value (approvals redrawn 200 times from the fitted law at the observed counts and the '
          'law refitted, so the sparse counts at many objections are handled exactly) beside the chi-square tail of T44: '
          'law | first | last | deviance | chi-square p | bootstrap p; then the timing share of T44 with a 95% percentile '
          'bootstrap interval, ballots resampled within each count of objections 2,000 times: objections counted | share '
          '| low | high; seed 1')
    seed = 1
    for first, last in PERIODS:
        rows = _iesg_rows(first, last)
        ks, ys = [r['objections'] for r in rows], [r['approved'] for r in rows]
        free = len(set(ks)) - 2
        for name, law, grid in LAWS:
            deviance, p = deviance_bootstrap(ks, ys, law, grid, boots=200, seed=seed)
            seed += 1
            print('  bootstrap | %s | %d | %d | %.2f | %.4f | %.4f'
                  % (name, first, last, deviance, chi_square_tail(deviance, free), p))
    rows = _iesg_rows(*PERIODS[0])
    for label, keep in (('all', lambda k: k >= 1), ('1 to 3', lambda k: 1 <= k <= 3), ('4 or more', lambda k: k >= 4)):
        strata = _speeds(rows, keep)
        share, _ = slower_share(strata)
        lo, hi = slower_share_interval(strata, boots=2000, seed=seed)
        seed += 1
        print('  timing interval | %s | %.4f | %.4f | %.4f' % (label, share, lo, hi))


def t54():
    print('T54 the energy budget under a joint sweep of its constants: 2,000 draws, each at once the share of the 15 '
          'reviewers holding an opinion on the whole design U(0.1, 0.3), its growth exponent as pieces shrink '
          'U(0.5, 1.0), the chance a holder accepts a sound piece U(0.8, 0.95), the mean time of one settlement '
          'U(0.1, 0.5) weeks in a 13-week window, the share of holders who know the flaw U(0.2, 0.6), the share of '
          'disputes resolved correctly U(0.7, 1.0), and the clock, a hard deadline or memoryless patience, each with '
          'chance one half; the meeting against the unrouted protocol (exact computation). Rows: pieces | share of '
          'draws in which the protocol\'s gap between better and worse designs is wider | share in which it needs '
          'fewer settlements | median gap of the meeting | median gap of the protocol; seed 1')
    rng = random.Random(1)
    draws = []
    for _ in range(2000):
        draws.append(dict(share_whole=rng.uniform(0.1, 0.3), steepness=rng.uniform(0.5, 1.0),
                          accept=rng.uniform(0.8, 0.95), mean_settle=rng.uniform(0.1, 0.5),
                          catch=rng.uniform(0.2, 0.6), verify=rng.uniform(0.7, 1.0),
                          law=rng.choice(('deadline', 'patience'))))
    for pieces in (1, 2, 4, 8):
        wider, fewer, gaps_m, gaps_p = 0, 0, [], []
        for kw in draws:
            m_good, m_bad = review_energy(pieces, 'meeting', True, **kw), review_energy(pieces, 'meeting', False, **kw)
            p_good, p_bad = review_energy(pieces, 'residual', True, **kw), review_energy(pieces, 'residual', False, **kw)
            gm, gp = m_good['adopted'] - m_bad['adopted'], p_good['adopted'] - p_bad['adopted']
            wider += gp > gm
            fewer += p_good['settlements'] < m_good['settlements']
            gaps_m.append(gm)
            gaps_p.append(gp)
        print('  %d | %.4f | %.4f | %.4f | %.4f' % (pieces, wider / 2000, fewer / 2000, median(gaps_m), median(gaps_p)))


def _speeds_censored(rows: list[dict], keep) -> dict:
    """As _speeds, except that a ballot still holding an objection when it ended counts as infinitely slow: the upper
    bound on its settling speed when the open objections would have cleared after every cleared one."""
    out: dict[int, tuple[list, list]] = {}
    for r in rows:
        if not keep(r['objections']):
            continue
        if r['open'] > 0:
            speed = math.inf
        elif r['cleared']:
            speed = math.fsum(math.log1p(d) for d in r['cleared']) / len(r['cleared'])
        else:
            continue
        out.setdefault(r['objections'], ([], []))[0 if not r['approved'] else 1].append(speed)
    return out


def t58():
    print('T58 the timing test of T44 bounded for censoring: objections still open when a ballot ended have no clearing '
          'time, so T44 leaves them out, which makes ballots that died look faster (a bias against patience). Counting '
          'every ballot that ended with an objection open as slower than any other gives the opposite bound. Rows: '
          'objections counted | share, open objections left out (T44) | share, open objections slowest | its 95% '
          'bootstrap interval, 2,000 resamples | ballots never approved among the pairs; seed 1')
    rows = _iesg_rows(*PERIODS[0])
    seed = 1
    for label, keep in (('all', lambda k: k >= 1), ('1 to 3', lambda k: 1 <= k <= 3), ('4 or more', lambda k: k >= 4)):
        low, _ = slower_share(_speeds(rows, keep))
        strata = _speeds_censored(rows, keep)
        high, _ = slower_share(strata)
        lo, hi = slower_share_interval(strata, boots=2000, seed=seed)
        seed += 1
        print('  censoring | %s | %.4f | %.4f | %.4f | %.4f | %d' % (label, low, high, lo, hi,
                                                                    sum(len(d) for d, _ in strata.values())))  # integer sum


def t60():
    print('T60 the hard deadline refitted with the measured clearing times: T44 fits the deadline with exponential '
          'settlements, but the IESG\'s clearing times are far wider, and for wide times the chance that k settlements '
          'fit a deadline falls by nearly the same share per settlement. Here each settlement is drawn from the measured '
          'clearing times of 2008 to 2024 (2-day bins up to 3,000 days) and the deadline x, in days, is fitted by '
          'maximum likelihood with the approval rate at no objection, as in T44. Rows: law | first | last | '
          'log-likelihood | approval with none | x or q | deviance | parametric bootstrap p (200 redraws); seed 1')
    cleared = [d for r in _iesg_rows(*PERIODS[0]) for d in r['cleared']]
    measured = empirical_deadline(cleared, bin_width=2.0, cap=3000.0)
    grid = [10.0 * i for i in range(1, 301)]
    seed = 1
    for first, last in PERIODS:
        rows = _iesg_rows(first, last)
        ks, ys = [r['objections'] for r in rows], [r['approved'] for r in rows]
        sat = _saturated(ks, ys)
        for name, law, g in (('geometric', LAWS[0][1], LAWS[0][2]), ('measured deadline', measured, grid)):
            ll, base, theta = bernoulli_fit(ks, ys, law, g)
            _, p = deviance_bootstrap(ks, ys, law, g, boots=200, seed=seed)
            seed += 1
            print('  law | %s | %d | %d | %.2f | %.4f | %.4f | %.2f | %.4f'
                  % (name, first, last, ll, base, theta, 2 * (sat - ll), p))


def t63():
    print('T63 the meeting settling only its disagreements: Part 1\'s meeting bills every pair of opinion holders a '
          'settlement, the star only the holders who depart from the reference. Here the meeting settles only the pairs '
          'that disagree, one holder accepting and one rejecting a piece, and every objection is still a veto; the '
          'constants of T39, a hard 13-week window. Rows: review | pieces | settlements | chance of deciding in time | '
          'adoption of a better design | of a worse design')
    for label, protocol in (('meeting, every pair', 'meeting'), ('meeting, disagreeing pairs', 'dispute'),
                            ('unrouted protocol', 'residual')):
        for pieces in (1, 2, 4, 8):
            good, bad = review_energy(pieces, protocol, True), review_energy(pieces, protocol, False)
            print('  %s | %d | %.2f | %.4f | %.4f | %.4f'
                  % (label, pieces, good['settlements'], good['in_time'], good['adopted'], bad['adopted']))


def t65():
    print('T65 the attention curves of Proposition 10 (iii), drawn in the attention figure. Rows "spread": a reviewer '
          'whose whole attention makes them right with the given precision on the whole design, spread evenly over '
          '1 to 16 pieces | precision | pieces | precision on each. Rows "loafing": the majority error of a panel of n '
          'reviewers of precision 0.7 alone, errors correlated at 0.25, each attending n to the minus the exponent as '
          'much | exponent | odd panel sizes 1 to 61 | majority error')
    for q in (0.6, 0.7, 0.8):
        nats = information(q)
        for pieces in range(1, 17):
            print('  spread | %.1f | %d | %.4f' % (q, pieces, precision_from_information(nats / pieces)))
    for loaf in (0.0, 0.1, 0.25, 0.5):
        for n in range(1, 62, 2):
            print('  loafing | %.2f | %d | %.4f' % (loaf, n, loafing_panel(n, 0.7, 0.25, loaf)))

