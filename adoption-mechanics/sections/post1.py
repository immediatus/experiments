"""Sections of Post 1, the human ledger: T1 to T10; the life of a design: T26; cross-communication: T27; review traces: T28;
stochastic members: T46; strategic voting at unanimous gates: T48; vote trading across issues: T50; the conclusions under a joint sweep of the constants: T53; voting orders each at its own bar: T56; hand-off candor at its own bar: T61; the same under louder gates: T64. T7, the write-back, is quoted in Post 2."""
import math
import random
from statistics import median

from actuator import band_exponent, hysteresis_band, in_hull, package_gain, setter_proposal, win_set_nonempty
from career import ACCURACY_VALUE, ENDORSEMENT_WEIGHT, voice_margin
from cascades import cascade_share
from pipeline import (
    Committee,
    bar_sweep,
    bikeshed,
    committee_run,
    partition_divergence,
    review_traces,
    stage_fates,
    verdict_margin,
    veto_crowding,
    widest_gap,
    window_survival,
)
from sensors import effective_n, error_floor, indicator_correlation, majority_error, variance_floor
from stochastic import logit_blind, logit_rate, logit_runs
from strategic import logit_unanimity, sincere_unanimity, strategic_unanimity
from writeback import learn, naive_limit

TRIALS = 20000


def t1():
    print('T1 independent opinions in an equal-weight average of n members: of latent scores whose errors correlate at '
          'rho, and of right/wrong votes, whose correlation phi at an error of 0.30 is lower; n | rho | phi | effective '
          'n of scores | effective n of votes; then the ceilings 1/rho and 1/phi and the variance floor of the scores')
    for rho in (0.1, 0.25, 0.5):
        phi = indicator_correlation(0.30, rho)
        for n in (1, 3, 5, 10, 15, 30, 100):
            print('  %d | %.2f | %.4f | %.3f | %.3f' % (n, rho, phi, effective_n(n, rho), effective_n(n, phi)))
        print('  large n | %.2f | %.4f | ceiling of scores %.2f | ceiling of votes %.2f | variance floor %.3f'
              % (rho, phi, 1.0 / rho, 1.0 / phi, variance_floor(1.0, rho)))


def t2():
    print('T2 majority error of a correlated panel (one-factor model; a tie counts as wrong) against the '
          'large-panel floor Phi(Phi^-1(p)/sqrt(rho)): p | rho | floor | simulated at n = 15, 51, 201 '
          '(20,000 trials, seed 7)')
    for p, rho in ((0.30, 0.10), (0.30, 0.25), (0.20, 0.35), (0.15, 0.60), (0.10, 0.60), (0.30, 0.40)):
        sims = ' | '.join('%.4f' % majority_error(n, p, rho, TRIALS, 7) for n in (15, 51, 201))
        print('  %.2f | %.2f | %.4f | %s' % (p, rho, error_floor(p, rho), sims))


def t3():
    print('T3 runs of 30 members, true state +1, binary signals of the given precision: share of runs ending '
          'in a wrong cascade, by precision and probing weight (log-odds a member puts on revealing their '
          'signal; 0 is the classic model); closed form for probing 0 and independent signals '
          '(1-q)^2/(1-2q(1-q)); 20,000 runs, seed 1')
    for q in (0.6, 0.7, 0.8):
        row = ' | '.join('%.4f' % cascade_share(30, q, w, TRIALS, 1) for w in (0.0, 0.5, 1.0, 2.0))
        print('  %.1f | %s | closed form %.4f' % (q, row, (1 - q) ** 2 / (1 - 2 * q * (1 - q))))


def t4():
    print('T4 the career plane: voice margin (payoff of voicing a signal against the consensus minus silence) '
          'by ability self-certainty kappa and sunk endorsement of the incumbent, at horizon 0.9 and conformity '
          '0.15 (a senior) and 0.7 and 0.6 (a junior); value of accuracy %.2f, endorsement weight %.2f; dissent '
          'toward the successor, then in the incumbent\'s defence; then the endorsed senior under swept constants'
          % (ACCURACY_VALUE, ENDORSEMENT_WEIGHT))
    for toward in (True, False):
        for label, delta, gamma in (('senior', 0.9, 0.15), ('junior', 0.7, 0.6)):
            for e in (False, True):
                row = ' | '.join('%+.3f' % voice_margin(k, e, delta, gamma, toward_successor=toward)
                                 for k in (0.1, 0.3, 0.5, 0.7, 0.9))
                print('  %s | %s | endorsed %s | kappa 0.1, 0.3, 0.5, 0.7, 0.9: %s'
                      % ('toward successor' if toward else 'defending incumbent', label, 'yes' if e else 'no', row))
    for av in (0.1, 0.25, 0.5):
        for ew in (0.5, 1.0, 1.5, 2.0):
            print('  sweep | accuracy value %.2f | endorsement weight %.1f | senior endorsed, kappa 0.9: %+.3f'
                  % (av, ew, voice_margin(0.9, True, 0.9, 0.15, accuracy_value=av, endorsement_weight=ew)))


def t5():
    print('T5 veto gates of the running case (ideal points of architecture board, engineering manager, security, product): '
          'whether any change beats the status quo for every gate, by status quo position; then absorption '
          '(a fifth gate with its ideal point inside the hull), removal of one exterior gate, which gates prefer the '
          'design to the status quo inside the hull, and, from the status quo (1.0, 0.0), the compromise each gate proposes '
          'when it sets the agenda, whether it lies in the hull and which gates then veto the design; then, with the engineering manager\'s gate removed, each remaining gate\'s verdict on a revised design at (2.1, 0.28)')
    gates = list(Committee().gate_ideals)
    print('  gates | ideal points %s | design %s' % (', '.join('(%.1f, %.1f)' % g for g in gates),
                                                    '(%.1f, %.1f)' % Committee().design))
    for sq in ((0.0, 0.0), (1.0, 0.0), (1.5, 0.0), (2.0, 0.2), (2.2, 0.3), (3.5, 0.0)):
        print('  status quo %s | win-set %s' % (sq, 'nonempty' if win_set_nonempty(sq, gates) else 'empty'))
    inner = gates + [(2.05, 0.15)]
    for sq in ((0.0, 0.0), (2.0, 0.2)):
        print('  absorption | status quo %s | 4 gates %s | 5 gates %s'
              % (sq, win_set_nonempty(sq, gates), win_set_nonempty(sq, inner)))
    for i, z in enumerate(gates):
        rest = gates[:i] + gates[i + 1:]
        print('  remove gate at %s | status quo (2.0, 0.2) | win-set %s'
              % (z, 'nonempty' if win_set_nonempty((2.0, 0.2), rest) else 'empty'))
    design, sq = Committee().design, (2.0, 0.2)
    for z in gates:
        closer = (design[0] - z[0]) ** 2 + (design[1] - z[1]) ** 2 < (sq[0] - z[0]) ** 2 + (sq[1] - z[1]) ** 2
        print('  gate at %s | status quo (2.0, 0.2) | %s the design' % (z, 'prefers' if closer else 'vetoes'))
    names = ('architecture', 'engineering manager', 'security', 'product')
    for k, name in enumerate(names):
        x = setter_proposal((1.0, 0.0), gates, k)
        vetoes = [nm for nm, z in zip(names, gates)
                  if not (design[0] - z[0]) ** 2 + (design[1] - z[1]) ** 2 < (x[0] - z[0]) ** 2 + (x[1] - z[1]) ** 2]
        print('  compromise | status quo (1.0, 0.0) | %s sets the agenda | proposes (%.4f, %.4f) | in the hull %s | '
              'win-set after %s | gates then vetoing the design %s'
              % (name, x[0], x[1], 'yes' if in_hull(x, gates, eps=1e-7) else 'no',
                 'nonempty' if win_set_nonempty(x, gates) and not in_hull(x, gates, eps=1e-7) else 'empty',
                 ', '.join(vetoes) or 'none'))
    revised, rest = (2.1, 0.28), [z for z in gates if z != (1.5, -0.5)]
    for z in rest:
        closer = (revised[0] - z[0]) ** 2 + (revised[1] - z[1]) ** 2 < (sq[0] - z[0]) ** 2 + (sq[1] - z[1]) ** 2
        print('  revised design (2.1, 0.28) | engineering manager gate removed | status quo (2.0, 0.2) | gate at %s %s it'
              % (z, 'prefers' if closer else 'vetoes'))


def t6():
    print('T6 hysteresis band: abandon and adopt thresholds of the merit advantage (units of one review '
          "period's step), by sunk switching cost, at two review cadences (step deviation 1.0 with discount 0.95 "
          'per step, and step 0.5 with the discount per unit time unchanged, 0.95^0.25) and loss aversion 1 and '
          '2.25, loss weighting the periods the successor trails; then the fitted exponent of band width against cost; '
          'then the adoption threshold against the flow that repays the cost at once (option value against the '
          'Marshallian trigger); then the adopt threshold at cost 0.2 against the step size of the walk; then loss '
          'aversion applied instead to the cost of leaving the status quo')
    for sigma, disc in ((1.0, 0.95), (0.5, 0.95 ** 0.25)):
        for la in (1.0, 2.25):
            for c in (0.0125, 0.05, 0.2, 0.8):
                lo, hi = hysteresis_band(c, la, sigma, disc, tol=1e-7)
                print('  step %.1f | discount %.4f | loss aversion %.2f | cost %.4f | %.4f | %.4f | width %.4f'
                      % (sigma, disc, la, c, lo, hi, hi - lo))
        print('  exponent | step %.1f | %.3f' % (sigma, band_exponent([0.0125, 0.025, 0.05, 0.1], loss_aversion=1.0,
                                                                     sigma=sigma, discount=disc, tol=1e-7)))
    for c in (0.05, 0.2, 0.8):
        lo, hi = hysteresis_band(c, 1.0, 1.0, 0.95, tol=1e-7)
        print('  marshallian | step 1.0 | cost %.4f | flow that repays the cost at once (1 - discount) * cost %.4f | adopt '
              'threshold %.4f | ratio %.1f' % (c, (1 - 0.95) * c, hi, hi / ((1 - 0.95) * c)))
    for sigma in (0.8, 1.0, 1.25, 0.3, 0.1, 0.03):
        lo, hi = hysteresis_band(0.2, 1.0, sigma, 0.95, tol=1e-7)
        print('  step size | step %.2f | cost 0.2000 | adopt threshold %.4f | ratio to the Marshallian trigger %.1f | '
              'exponent over costs 0.1, 0.2, 0.4 %.3f'
              % (sigma, hi, hi / ((1 - 0.95) * 0.2),
                 band_exponent([0.1, 0.2, 0.4], loss_aversion=1.0, sigma=sigma, discount=0.95, tol=1e-7)))
    for c in (0.0125, 0.05, 0.2, 0.8):
        lo, hi = hysteresis_band(c, 2.25, 1.0, 0.95, tol=1e-7, loss_on='switch')
        print('  loss on the switch | step 1.0 | loss aversion 2.25 | cost %.4f | %.4f | %.4f | width %.4f'
              % (c, lo, hi, hi - lo))


def t7():
    print('T7 write-back: belief about a true driver of +1 after 2,000 recorded reasons with faithfulness phi '
          'and stories biased toward the incumbent (-0.8), noise 0.3, seed 5: naive learning (reasons taken as '
          'causes) | its limit phi*1+(1-phi)*(-0.8) | calibrated learning (the bias known and removed)')
    for phi in (0.2, 0.26, 0.3, 0.39, 0.5, 0.74, 1.0):
        print('  %.2f | %+.4f | %+.4f | %+.4f' % (phi, learn(2000, phi, 1.0, -0.8, 0.3, True, 5),
                                                   naive_limit(phi, 1.0, -0.8),
                                                   learn(2000, phi, 1.0, -0.8, 0.3, False, 5)))


def t8():
    print('T8 composition: adoption of the running case with the champion speaking first or silent, with '
          'sequential voting (cascades) or a blind simultaneous poll, by signal precision and correlation: '
          'precision | rho | silence cost without cascades | silence cost with cascades | interaction; '
          '20,000 trials, seed 1')
    for q in (0.6, 0.7, 0.8):
        for r in (0.0, 0.25, 0.5):
            def f(s, c, q=q, r=r):
                return committee_run(Committee(precision=q, rho=r, first_speaker_silent=s, cascades=c), TRIALS, 1)
            a = f(False, False) - f(True, False)
            b = f(False, True) - f(True, True)
            print('  %.1f | %.2f | %+.4f | %+.4f | %+.4f' % (q, r, a, b, b - a))


LEVERS = (
    ('baseline: champion silent, sequential vote, 3 layers, 4 gates, switching cost 0.2', {}),
    ('reversible pilot: switching cost 0.02', {'c_switch': 0.02}),
    ('one exterior gate removed', {'gate_ideals': ((2.0, 0.5), (1.5, -0.5), (2.5, -0.2))}),
    ('blind simultaneous poll', {'cascades': False}),
    ('champion insured: speaks first', {'first_speaker_silent': False}),
    ('decorrelated panel: rho 0.10', {'rho': 0.10}),
    ('flatter chain: 2 layers', {'layers': 2}),
)


def t9():
    print('T9 the running case, one lever per step in actuator-first order (each step keeps the earlier '
          'ones): step | adoption of a better design | adoption of a worse design | gap; then the same levers '
          "with the status quo inside the gates' hull (2.0, 0.2); 20,000 trials, seed 1")
    kw = {'first_speaker_silent': True}
    for name, change in LEVERS:
        kw.update(change)
        good = committee_run(Committee(**kw), TRIALS, 1)
        bad = committee_run(Committee(design_better=False, **kw), TRIALS, 1)
        print('  %s | %.4f | %.4f | %.4f' % (name, good, bad, good - bad))
    print('  monte carlo | standard error of each share at most %.4f' % (0.25 / TRIALS) ** 0.5)
    kw = {'first_speaker_silent': True, 'status_quo': (2.0, 0.2)}
    for name, change in LEVERS:
        kw.update(change)
        print('  status quo in hull | %s | %.4f' % (name, committee_run(Committee(**kw), TRIALS, 1)))


def t10():
    print('T10 sensitivity of the running case baseline (champion silent) to its constants, one at a time: '
          'constant | value | adoption of a better design | of a worse design; and divergence of groups holding '
          'separate state (15 members, rho 0.25, error 0.3): groups | share of trials with different verdicts, with '
          'the correlation shared across groups and with 0.12 of it local to each group; then the tally the gates '
          'read, a sequence against a blind poll: mean net share of endorsements; 20,000 trials')
    for field_name, values in (('gate_noise', (0.15, 0.3, 0.5)), ('merit_scale', (1.0, 1.5, 2.0)),
                               ('candor', (0.75, 0.85, 0.95)), ('loss_aversion', (1.0, 2.25, 3.0)),
                               ('precision', (0.6, 0.7, 0.8)), ('rho', (0.0, 0.25, 0.5))):
        for v in values:
            good = committee_run(Committee(first_speaker_silent=True, **{field_name: v}), TRIALS, 1)
            bad = committee_run(Committee(first_speaker_silent=True, design_better=False, **{field_name: v}), TRIALS, 1)
            print('  %s | %s | %.4f | %.4f' % (field_name, v, good, bad))
    for g in (1, 2, 3, 5):
        print('  partitions | %d | %.4f' % (g, partition_divergence(g, 15, 0.25, TRIALS, 2)))
    for g in (2, 3, 5):
        print('  partitions, 0.12 of the 0.25 local to each group | %d | %.4f'
              % (g, partition_divergence(g, 15, 0.25, TRIALS, 2, local=0.12)))
    for cascades in (True, False):
        for better in (True, False):
            c = Committee(first_speaker_silent=True, cascades=cascades, design_better=better)
            rng = random.Random(1)
            tally = math.fsum(verdict_margin(c, rng) for _ in range(TRIALS)) / TRIALS
            print('  tally | %s | %s design | mean net endorsement share %.4f'
                  % ('sequence' if cascades else 'blind poll', 'better' if better else 'worse', tally))


GROUPS = ((5, 0.8), (5, 0.65), (5, 0.65))   # the pilot team holds the most evidence; platform and product less
ROOM_SHARE = 0.12                            # of the 0.25 latent correlation, the part local to each group's room
LIFE = (
    ('groups decide apart', {}, True),
    ('the groups meet in one room', {}, False),
    ('one room, the champion speaks first', {'first_speaker_silent': False}, False),
    ('one room, the champion speaks first, the status quo among the approvers\' priorities',
     {'first_speaker_silent': False, 'status_quo': (2.0, 0.2)}, False),
)


def t26():
    print('T26 the life of a design: where reviews of a better and a worse design end, in the team review (its verdict '
          'does not favor the design), the managers\' hand-off (the unweakened verdict would have cleared every approver, '
          'the relayed one does not), at the approvals, or adopted; groups deciding apart are a pilot team of 5 at '
          'precision 0.8 and two groups of 5 at 0.65, with 0.12 of the 0.25 correlation local to each group, and stop the '
          'design when any group does not favor it; then the same groups with the evidence split three ways at the same mean '
          'precision; 20,000 reviews, seed 1')
    for name, change, apart in LIFE:
        for better in (True, False):
            c = Committee(design_better=better, **dict({'first_speaker_silent': True}, **change))
            f = stage_fates(c, TRIALS, 1, groups=GROUPS if apart else None, local=ROOM_SHARE if apart else 0.0)
            print('  %s | %s design | dies in review %.4f | dies in hand-off %.4f | dies at approvals %.4f | adopted %.4f'
                  % (name, 'better' if better else 'worse', f['review'], f['handoff'], f['approvals'], f['adopted']))
    for shares in (((5, 0.7), (5, 0.7), (5, 0.7)), GROUPS, ((5, 0.9), (5, 0.6), (5, 0.6))):
        for better in (True, False):
            f = stage_fates(Committee(design_better=better, first_speaker_silent=True), TRIALS, 1, groups=shares, local=ROOM_SHARE)
            print('  groups decide apart, evidence %s | %s design | dies in review %.4f | adopted %.4f'
                  % (' / '.join('%.2f' % q for _, q in shares), 'better' if better else 'worse', f['review'], f['adopted']))


def t27():
    print('T27 death by cross-communication, three ways: the chance a review consulting g groups decides within a '
          '13-week window when one owner settles the g(g - 1)/2 pairwise disagreements one at a time, each taking an '
          'exponential time of the given mean; where reviews of a better and a worse design end when each of the three '
          'groups of T26 votes after hearing the earlier groups\' conclusions, carried as a lead of the given number of '
          'signals per conclusion; and, with extra groups holding a veto whose ideal points lie between the status quo '
          'and the approvers\' centroid with the given scatter, the share of draws in which the status quo is in the '
          'approvers\' hull and in which every approver prefers the design; and the law of triviality: a design of 15 '
          'reviewers split into 1, 2, 4 or 8 pieces, each reviewer holding an opinion on a piece with chance '
          '0.2 times pieces to the given steepness (0: no more opinions on simpler pieces), every pair of holders '
          'settling a disagreement in a quarter of a week on average, one at a time, and each holder accepting with '
          'chance 0.9: the chance of deciding within 13 weeks, of every holder accepting, and of both; 20,000 reviews '
          'and 4,000 draws, seed 1')
    for mean in (0.5, 1.0, 2.0):
        print('  window | mean settling %.1f weeks | groups 1 to 8 | %s'
              % (mean, ' '.join('%.4f' % window_survival(g, 13.0, mean) for g in range(1, 9))))
    for carry in (0.0, 1.0, 2.0):
        for better in (True, False):
            f = stage_fates(Committee(design_better=better, first_speaker_silent=True), TRIALS, 1, groups=GROUPS,
                            local=ROOM_SHARE, carry=carry)
            print('  influence | carry %.0f | %s design | dies in review %.4f | adopted %.4f'
                  % (carry, 'better' if better else 'worse', f['review'], f['adopted']))
    for spread in (0.25, 0.5, 1.0):
        for extra in (0, 1, 2, 4, 6):
            inside, passes = veto_crowding(extra, 4000, 1, spread=spread)
            print('  vetoes | scatter %.2f | extra groups %d | status quo in hull %.4f | design passes every approver %.4f'
                  % (spread, extra, inside, passes))
    for steepness in (0.0, 0.5, 0.75, 1.0):
        for pieces in (1, 2, 4, 8):
            decides, accepted, both = bikeshed(pieces, 4000, 1, steepness=steepness)
            print('  triviality | steepness %.2f | pieces %d | decides in time %.4f | every holder accepts %.4f | both %.4f'
                  % (steepness, pieces, decides, accepted, both))


def t28():
    print('T28 review traces: the first 100 reviews of each setting of T26 (the same seed and order, so the first 100 of '
          'its 20,000), for a better and a worse design; per review, each group\'s actions and signals in speaking order '
          '(+ favors, - opposes; groups separated by /), the index where each group locked into a cascade (- if never), '
          'the net share of endorsements, the verdict as relayed through each hand-off (first unweakened), each '
          'approver\'s noise (architecture board, engineering manager, security, product), the approvers who prefer the '
          'status quo to the design, and the fate')
    for name, change, apart in LIFE:
        c0 = Committee(**dict({'first_speaker_silent': True}, **change))
        print('  setting | %s | champion %s | adoption threshold %.4f'
              % (name, 'silent' if c0.first_speaker_silent else 'speaks first',
                 review_traces(c0, 1, 1)[0]['threshold']))
        for better in (True, False):
            c = Committee(design_better=better, **dict({'first_speaker_silent': True}, **change))
            traces = review_traces(c, 100, 1, groups=GROUPS if apart else None, local=ROOM_SHARE if apart else 0.0)
            for i, t in enumerate(traces):
                acts = '/'.join(''.join('+' if a > 0 else '-' for a in g['acts']) for g in t['groups'])
                signals = '/'.join(''.join('+' if a > 0 else '-' for a in g['signals']) for g in t['groups'])
                locks = ' '.join('-' if g['lock'] is None else str(g['lock']) for g in t['groups'])
                print('  trace | %s | %s | %d | acts %s | signals %s | locks %s | margin %.4f | relayed %s | noise %s | '
                      'vetoes %s | %s' % (name, 'better' if better else 'worse', i + 1, acts, signals, locks, t['margin'],
                                         ' '.join('%.3f' % v for v in t['relayed']), ' '.join('%.3f' % v for v in t['noise']),
                                         ' '.join(str(v) for v in t['vetoes']) or '-', t['fate']))


ERRORS = (1e-6, 0.1, 0.2, 0.3)   # error at a margin of one signal; the first is the noise-free limit


def t46():
    print('T46 stochastic members (Proposition 2 (ii)): members choose by logit, acting against the better-supported '
          'side with the given error when it leads by exactly one signal (1e-06 is the noise-free limit, where a '
          'member indifferent between the two sides flips a coin), and later members update the public belief by the '
          'exact likelihood of each noisy action; precision 0.7, true state +1. Rows "self-correction": error | '
          'correlation | share of runs whose public belief ends on the wrong side after 30, 100 and 400 members; 4,000 '
          'runs, seed 5. Rows "fifteen": error | correlation | majority wrong when 15 members vote in order | when they '
          'vote blind; 20,000 reviews, seed 5. Rows "capture": error | majority wrong after a shared verdict of accuracy '
          '0.9 heard first, in order and blind | in order after one of accuracy 0.6, weaker than one signal; 20,000 '
          'reviews, seed 4. Row "floor": the floor of Proposition 1 at an error of 0.3 and correlation 0.25')
    for e in ERRORS:
        for rho in (0.0, 0.25):
            print('  self-correction | %g | %.2f | %s' % (e, rho, ' '.join(
                '%.4f' % logit_runs(n, 0.7, e, 4000, 5, rho=rho)['belief_wrong'] for n in (30, 100, 400))))
    for e in ERRORS:
        for rho in (0.0, 0.25):
            print('  fifteen | %g | %.2f | %.4f | %.4f' % (e, rho, logit_runs(15, 0.7, e, TRIALS, 5, rho=rho)['majority_wrong'],
                                                        logit_blind(15, 0.7, e, TRIALS, 5, rho=rho)['majority_wrong']))
    for e in ERRORS:
        print('  capture | %g | %.4f | %.4f | %.4f' % (e, logit_runs(15, 0.7, e, TRIALS, 4, verdict=0.9)['majority_wrong'],
                                                     logit_blind(15, 0.7, e, TRIALS, 4, verdict=0.9)['majority_wrong'],
                                                     logit_runs(15, 0.7, e, TRIALS, 4, verdict=0.6)['majority_wrong']))
    print('  floor | %.4f' % error_floor(0.3, 0.25))


def t48():
    print('T48 strategic voting at unanimous gates: g approvers sharing one interest, each with a binary signal of '
          'precision 0.7, adopting only if all approve (+1 for a better design, -1 for a worse, 0 for rejecting). Rows: '
          'gates | sincere voting: better, worse | the symmetric equilibrium of Feddersen and Pesendorfer: the chance an '
          'approver with a bad signal approves, better, worse | logit choice at an error of 0.1 at a margin of one '
          'signal: better, worse | at 0.2: better, worse')
    for g in range(1, 8):
        sb, sw = sincere_unanimity(g, 0.7)
        mix, nb, nw = strategic_unanimity(g, 0.7)
        cells = []
        for e in (0.1, 0.2):
            _, _, lb, lw = logit_unanimity(g, 0.7, logit_rate(e, 0.7))
            cells.append('%.4f | %.4f' % (lb, lw))
        print('  %d | %.4f | %.4f | %.4f | %.4f | %.4f | %s' % (g, sb, sw, mix, nb, nw, ' | '.join(cells)))


GATES = [(2.0, 0.5), (1.5, -0.5), (2.5, -0.2), (2.2, 0.8)]


def _trapped_issue(rng, gates):
    """Ideal points for one issue and a status quo inside their hull: standard normal ideals, and the status quo a
    convex combination of them with uniform (Dirichlet(1)) weights."""
    ideals = [(rng.gauss(0, 1), rng.gauss(0, 1)) for _ in range(gates)]
    w = [rng.expovariate(1.0) for _ in range(gates)]
    t = math.fsum(w)
    sq = (math.fsum(a * p[0] for a, p in zip(w, ideals)) / t, math.fsum(a * p[1] for a, p in zip(w, ideals)) / t)
    return ideals, sq


def _relative_gain(sqs, ideals_by_issue):
    gain, _ = package_gain(sqs, ideals_by_issue)
    gates = len(ideals_by_issue[0])
    loss = math.fsum(math.fsum((s[k] - issue[i][k]) ** 2 for s, issue in zip(sqs, ideals_by_issue) for k in range(2))
                     for i in range(gates)) / gates
    return gain, gain / loss


def t50():
    print('T50 vote trading across issues (Proposition 3 (ii)): gates with additive Euclidean preferences over k issues, '
          'each a plane, with the status quo of every issue inside the hull of that issue\'s ideal points, so no change '
          'on any one issue passes; ideal points standard normal, each status quo a uniform convex combination of its '
          'issue\'s ideals. Rows: gates | issues | share of draws in which some package passes every gate | median '
          'gain every gate shares from the best package, as a share of the average gate\'s squared distance from the '
          'status quo; then the running case\'s four gates and status quo (2.0, 0.2) bundled with one drawn issue; '
          '2,000 draws, seed 1')
    rng = random.Random(1)
    for gates in (3, 4, 5, 6):
        for issues in (1, 2, 3):
            passes, rel = 0, []
            for _ in range(2000):
                drawn = [_trapped_issue(rng, gates) for _ in range(issues)]
                ideals = [d[0] for d in drawn]
                sqs = [d[1] for d in drawn]
                gain, share = _relative_gain(sqs, ideals)
                passes += gain > 0
                rel.append(share)
            rel.sort()
            print('  %d | %d | %.4f | %.4f' % (gates, issues, passes / 2000, rel[len(rel) // 2]))
    rng = random.Random(1)
    passes, rel = 0, []
    for _ in range(2000):
        ideals, sq = _trapped_issue(rng, 4)
        gain, share = _relative_gain([(2.0, 0.2), sq], [GATES, ideals])
        passes += gain > 0
        rel.append(share)
    rel.sort()
    print('  running case + one drawn issue | 4 | 2 | %.4f | %.4f' % (passes / 2000, rel[len(rel) // 2]))


def _draw_case(rng):
    """One running case with every illustrative constant drawn at once, and the levers that act on it."""
    layers = rng.choice((2, 3, 4))
    base = dict(first_speaker_silent=True, precision=rng.uniform(0.6, 0.8), rho=rng.uniform(0.15, 0.4),
                candor=rng.uniform(0.75, 0.95), gate_noise=rng.uniform(0.15, 0.5), merit_scale=rng.uniform(1.0, 2.0),
                loss_aversion=rng.uniform(1.0, 3.0), c_switch=rng.uniform(0.1, 0.3), layers=layers)
    levers = {'pilot': {'c_switch': base['c_switch'] / 10}, 'gate': {'gate_ideals': GATES[:3]},
              'poll': {'cascades': False}, 'champion': {'first_speaker_silent': False},
              'decorrelate': {'rho': base['rho'] * 0.4}, 'layers': {'layers': layers - 1}}
    return base, levers


def t53():
    print('T53 the conclusions of Post 1 under a joint sweep of its constants: 100 running cases, each drawing at once '
          'precision U(0.6, 0.8), correlation U(0.15, 0.4), candor U(0.75, 0.95), gate noise U(0.15, 0.5), merit '
          'U(1, 2), loss aversion U(1, 3), switching cost U(0.1, 0.3) and 2, 3 or 4 layers; the levers cut the '
          'correlation to 0.4 of its value, the switching cost to a tenth and the layers by one. Each case runs '
          '2,000 trials with common random numbers. Rows: conclusion | share of cases in which it holds | its margin: '
          'lowest, median, highest; then the lever with the widest gap alone, and in how many cases, with the median layers '
          'and candor of the cases each lever wins; seed 1')
    rng = random.Random(1)
    best_single, interaction, all_six, winners = [], [], [], {}
    for case in range(100):
        base, levers = _draw_case(rng)
        seed = 1000 + case

        def gap(kw):
            return (committee_run(Committee(**kw), 2000, seed)
                    - committee_run(Committee(design_better=False, **kw), 2000, seed))
        gaps = {name: gap({**base, **ch}) for name, ch in levers.items()}
        others = max(v for k, v in gaps.items() if k != 'decorrelate')
        winners.setdefault(max(gaps, key=gaps.get), []).append((base['layers'], base['candor']))
        best_single.append(gaps['decorrelate'] - others)
        combined = dict(base)
        for ch in levers.values():
            combined.update(ch)
        all_six.append(gap(combined) - gap(base))

        def adopt(silent, cascades):
            return committee_run(Committee(**{**base, 'first_speaker_silent': silent, 'cascades': cascades}), 2000, seed)
        interaction.append((adopt(False, True) - adopt(True, True)) - (adopt(False, False) - adopt(True, False)))
    for label, xs in (('the decorrelated panel widens the gap more than any other single lever', best_single),
                      ('a silent champion costs more with sequential voting than with a blind poll', interaction),
                      ('all six levers widen the gap over today', all_six)):
        xs = sorted(xs)
        print('  %s | %.2f | %+.4f | %+.4f | %+.4f' % (label, sum(x > 0 for x in xs) / len(xs), xs[0],
                                                       xs[len(xs) // 2], xs[-1]))
    for name, cases in sorted(winners.items(), key=lambda kv: -len(kv[1])):
        print('  widest gap alone | %s | %d | median layers %.1f | median candor %.3f'
              % (name, len(cases), median(c[0] for c in cases), median(c[1] for c in cases)))


def t56():
    print('T56 the sequence and the blind poll, each judged at its own gate bar: the running case (champion silent) with '
          'every gate\'s adoption bar moved by a shift, swept from -0.60 to +0.60 in steps of 0.05; a sequence inflates '
          'the tally the gates read, so one fixed bar penalizes the honest one. Rows: order | shift | adoption of a '
          'better design | of a worse one | gap; then per order the widest gap and its shift, and the poll\'s adoption of '
          'a worse design at the first shift where it adopts a better design at least as often as the sequence at no '
          'shift; 10,000 trials, seed 1')
    curves = {}
    for label, cascades in (('sequence', True), ('blind poll', False)):
        curves[label] = bar_sweep(dict(first_speaker_silent=True, cascades=cascades))
        for sh, good, bad in curves[label]:
            print('  %s | %+.2f | %.4f | %.4f | %.4f' % (label, sh, good, bad, good - bad))
    for label, rows in curves.items():
        sh, good, bad = widest_gap(rows)
        print('  widest | %s | %+.2f | %.4f | %.4f | %.4f' % (label, sh, good, bad, good - bad))
    target = [r for r in curves['sequence'] if r[0] == 0.0][0]
    match = [r for r in reversed(curves['blind poll']) if r[1] >= target[1]]
    sh, good, bad = match[0]
    print('  equal better-design adoption | sequence at 0.00 | %.4f | %.4f | blind poll at %+.2f | %.4f | %.4f'
          % (target[1], target[2], sh, good, bad))


def t61():
    print('T61 hand-off candor, each at its own gate bar: the running case (champion silent, sequential vote) at candor '
          '0.75, 0.85 and 0.95, with every gate\'s bar moved by a shift swept from -0.60 to +0.60 in steps of 0.05. A '
          'lossy chain shrinks the verdict while the bar stays put, so part of what it costs at a fixed bar is the bar. '
          'Rows: candor | at the usual bar: better, worse, gap | the widest gap: shift, better, worse, gap; 10,000 '
          'trials, seed 1')
    for candor in (0.75, 0.85, 0.95):
        rows = bar_sweep(dict(first_speaker_silent=True, candor=candor))
        base, best = [r for r in rows if r[0] == 0.0][0], widest_gap(rows)
        print('  %.2f | %.4f | %.4f | %.4f | %+.2f | %.4f | %.4f | %.4f'
              % (candor, base[1], base[2], base[1] - base[2], best[0], best[1], best[2], best[1] - best[2]))


def t64():
    print('T64 hand-off candor at its own gate bar under louder gates: T61 at gate noise 0.3, 0.6 and 1.0, the bar '
          'shift swept from -1.20 to +0.60 in steps of 0.05, since louder gates need a lower bar. Where the gates\' own '
          'noise is small against the verdict, a lossy chain moves the bar; where it is large, the a^(2d) loss of '
          'signal-to-noise ratio narrows the gap itself. Rows: gate noise | candor | the widest gap: shift, better, '
          'worse, gap; 10,000 trials, seed 1')
    shifts = tuple(round(-1.20 + 0.05 * i, 2) for i in range(37))
    for noise in (0.3, 0.6, 1.0):
        for candor in (0.75, 0.85, 0.95):
            sh, good, bad = widest_gap(bar_sweep(dict(first_speaker_silent=True, candor=candor, gate_noise=noise),
                                                 shifts))
            print('  %.1f | %.2f | %+.2f | %.4f | %.4f | %.4f' % (noise, candor, sh, good, bad, good - bad))

