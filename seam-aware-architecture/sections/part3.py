"""Sections of Part 3, A Latent Common Cause: T13, T14, T17, T21, T23."""

import math
from concurrent.futures import ProcessPoolExecutor

from datafiles import path
from incidence.episodes import episodes_needed, fisher_power, model_correlations, simulate_edge
from incidence.isolability import best_share, mean_rule_check, reach_classes
from incidence.mimir import realise
from incidence.probe import probe_runs, signal, slope, slope_bias
from incidence.rca import fault_runs
from incidence.score import media_of, mimir_drawing, run_v6, score

T13_HOURS, T13_END_OFFSET_S = 16.0, 13 * 3600.0
T13_DRAWINGS = (('configuration', ('configuration',)), ('mimir-traces', ('mimir',)), ('ebpf', ('ebpf',)),
                ('placement', ('placement',)), ('run-time', ('mimir', 'ebpf', 'placement')),
                ('all', ('configuration', 'mimir', 'ebpf', 'placement')))


def _t13_lines(label, media, drawings):
    s = score(media, drawings)
    rows = [x for x in s['rows'] if x['seam']]
    covered = [x for x in rows if x['drawn'] == 'node' and x['parties_drawn']]
    pct = 100.0 * s['drawn'] / s['parties'] if s['parties'] else 0.0
    print('  %-22s %2d of %2d parties (%3.0f%%), %2d of %2d seams with a node; edges only: %s' % (
        label, s['drawn'], s['parties'], pct, len(covered), len(rows),
        ' '.join(x['medium'] for x in rows if x['drawn'] == 'edges') or '-'))
    print('      not covered: %s' % (' '.join(x['medium'] for x in rows if x not in covered) or '-'))


def t13():
    """What each instrument draws of the media (Part 3, rulings M9-a to M9-f and M9-k of the M9 design note). Cairn v6 in the small topology, run for
    16 simulated hours with the second reader shifted 13 hours into the past (the store path is reached once data is
    older than query-store-after), read hour by hour; the truth from the recorded calls and the tap. Mimir 3.2.7
    from T1's register, with the two trace profiles' rules applied medium by medium."""
    r = run_v6(T13_HOURS, T13_END_OFFSET_S)
    media = media_of(r['truth'])
    print('T13 instruments against the register by Definition 4: Cairn v6 small topology, %.0f h, reader shifted %.0f '
          'h, seed %d; Mimir 3.2.7 from T1' % (r['hours'], T13_END_OFFSET_S / 3600, r['seed']))
    for label, keys in T13_DRAWINGS:
        _t13_lines('cairn ' + label, media, [r['drawings'][k] for k in keys])
    for medium in sorted(media):
        m = media[medium]
        print('    %-36s %s' % (medium, ' '.join('%s[%d]' % (c, m['copies'][c]) for c in sorted(m['parties']))))
    mimir = realise(path)['media']
    for profile in ('mimir', 'ebpf'):
        _t13_lines('mimir %s-traces' % profile if profile == 'mimir' else 'mimir ebpf', mimir,
                   [mimir_drawing(mimir, profile)])


T14_FAULTS = ('none', 'bucket', 'cache', 'overrides', 'gossip', 'log', 'cpu')
T14_SEEDS = (1, 2, 3, 4, 5)
T14_AT = 14 * 3600.0      # steady state: blocks older than query-store-after are in the bucket (M9-l)
T14_OFFSET = 13 * 3600.0  # the time-shifted reader, so that queries reach the store-gateways (T13's)


def _t14_seed(seed):
    return fault_runs(seed, T14_FAULTS, at=T14_AT, end_offset=T14_OFFSET)


def _busiest(register, parties):
    """The parties that touch the most media of the register."""
    count = {p: sum(p in ps for ps in register.values()) for p in parties}
    top = max(count.values(), default=0)
    return {p for p, n in count.items() if n == top}



def t14_register_lines(runs: list[dict], seeds: tuple) -> None:
    """T14's register lines: the mean rule against its corollary over the detected runs, and each seed's quiet run's
    register grouped by reach."""
    checks = [mean_rule_check(r['register'], r['anomalies']) for r in runs if r['detected']]
    predicted = [c for c in checks if c['predicted_holds'] is not None]
    print('  register rule against its corollary: in %d of %d detected runs the most anomalous component is the only '
          'party of a registered medium; the first pick was a medium of one party as anomalous in %d of them' % (
              len(predicted), len(checks), sum(c['predicted_holds'] for c in predicted)))  # integer sum
    for seed in seeds:
        quiet = next(r for r in runs if r['fault'] == 'none' and r['seed'] == seed)
        reg = {m: set(ps) for m, ps in quiet['register'].items()}
        classes = reach_classes(reg, set(quiet['anomalies']) | set().union(*reg.values()))
        shown, causes = best_share(classes)
        print('  register of the quiet run, seed %d: %d causes in %d classes of one reach; shared: %s' % (
            seed, causes, shown, '; '.join(' '.join(c) for c in classes if len(c) > 1) or '-'))


def t14():
    """Where blame lands under faults inside media (Part 3, rulings M9-g to M9-j of the M9 design note): v6 in the small topology, one
    fault at hour 14 in steady state (10 minutes, the log's 5; M9-l), five seeds a fault and a quiet control, each
    seed's faults forked from one base run whose last 10 minutes, recorded, are every fault's baseline; the anomaly of
    each component from its spans (p99 duration and failures against those 10 minutes; M9-g), the random
    walk on the trace graph of Mimir's own instrumentation, the magnitude ranking and the register's rule."""
    with ProcessPoolExecutor(max_workers=len(T14_SEEDS)) as pool:
        runs = [r for rs in pool.map(_t14_seed, T14_SEEDS) for r in rs]
    print('T14 blame under media faults: v6 small topology, fault at hour 14, seeds %s; detected when a component '
          'reaches z = 3' % ','.join(map(str, T14_SEEDS)))
    picks = busy = 0
    for f in T14_FAULTS:
        rs = [r for r in runs if r['fault'] == f]
        for r in rs:
            top = max(r['anomalies'].values(), default=0.0)
            print('  %-9s seed %d max z %6.1f %s walk %s magnitude %s register %s' % (
                f, r['seed'], top, 'detected' if r['detected'] else 'quiet   ', ','.join(r['walk']) or '-',
                ','.join(r['magnitude']) or '-', ','.join(r['register_rule']) or '-'))
            if r['detected'] and f not in ('none', 'cpu'):
                most = _busiest(r['register'], r['register'].get(r['target'], []))
                for pick in (r['walk'][0], r['magnitude'][0]):
                    picks += 1
                    busy += pick in most
        print('  %-9s target %s: detected %d of %d; first pick a party: walk %d, magnitude %d; register names it %d' % (
            f, rs[0]['target'] or '-', sum(r['detected'] for r in rs), len(rs), sum(r['walk_is_party'] for r in rs),  # integer sum
            sum(r['magnitude_is_party'] for r in rs), sum(r['register_names_it'] for r in rs)))  # integer sum
    print('  node rankers\' first picks on detected media faults: %d, of which %d on a party of the faulty medium '
          'that touches the most media' % (picks, busy))
    t14_register_lines(runs, T14_SEEDS)


def t17():
    """Isolability (Part 3): Mimir 3.2.7's causes, every medium of the rendered deployment by its parties and every
    component's own fault by itself, grouped by reach; a rule that knows only the anomalies and the parties names at
    most one cause of each class correctly in every model of Definition 7."""
    r = realise(path)
    media = {m: set(v['parties']) for m, v in r['media'].items()}
    classes = reach_classes(media, set(r['components']))
    shown, causes = best_share(classes)
    shared = [c for c in classes if len(c) > 1]
    print('T17 Mimir 3.2.7 causes by reach: %d media and %d components, %d causes in %d classes; %d causes share a '
          'class with another; at most %d of %d named in every model (%.2f)' % (
              len(media), len(r['components']), causes, shown, sum(map(len, shared)), shown, causes, shown / causes))  # integer sum
    for c in shared:
        first = c[0]
        reach = sorted(media[first]) if first in media else [first.split(':', 1)[1]]
        print('  %-62s reach %s' % (' '.join(c), ','.join(reach)))


T21_RHO0, T21_LIMIT = 0.6, 10.0
T21_PERIOD, T21_CYCLES, T21_RUNS = 400.0, 10, 1000
T21_AMPLITUDES = (0.01, 0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.14, 0.16, 0.18, 0.22, 0.26, 0.30, 0.34)


def t21():
    """Definition 9 on a single-server medium (Part 3): square-wave probes of each amplitude on an M/M/1 medium at
    utilization 0.6 whose condition caps mean delay at 10 service times (a knee at 0.9); per amplitude, 1,000 seeded
    probes of 10 periods: the implied slope against the local slope, its root mean squared error, the share of probes
    detected, and the risk, the share of on halves whose mean delay passed the cap."""
    print('T21 probe region: M/M/1 medium at utilization %.1f, knee %.2f (mean delay cap %.0f), local slope %.2f; square '
          'wave of period %.0f, %d periods a probe, %d probes per amplitude' % (
              T21_RHO0, 1 - 1 / T21_LIMIT, T21_LIMIT, slope(T21_RHO0), T21_PERIOD, T21_CYCLES, T21_RUNS))
    for u in T21_AMPLITUDES:
        r = probe_runs(T21_RHO0, u, T21_PERIOD, T21_CYCLES, T21_LIMIT, T21_RUNS, seed=round(u * 100))
        print('  u=%.2f: rise %.3f (steady state %.3f); implied slope %.2f (steady-state bias %.2f); rmse %.2f; '
              'detected %.3f; risk %.4f' % (u, r['mean_rise'], signal(T21_RHO0, u), r['mean_slope'],
                                           slope_bias(T21_RHO0, u), r['rmse'], r['detected'], r['risk']))


T23_SHARES, T23_LOAD, T23_ALPHA, T23_POWER = (0.1, 0.2, 0.3, 0.5), 0.3, 0.05, 0.8
T23_FACTORS, T23_RUNS = (0.25, 0.5, 1.0, 1.5, 2.0), 2000
T23_CURVE = tuple(round(10 ** (0.75 + x / 8)) for x in range(0, 23))


def t23():
    """Episodes an independence test needs (Part 3): two parties of one medium in Definition 7's linear form, the
    medium a share s of each party's anomaly variance and the measured load 0.3; the episodes at which the marginal
    Fisher z test reaches power 0.8 at level 0.05, its closed-form power at a quarter to twice that count against
    2,000 seeded samples per row, and the share of samples in which every test of the skeleton search rejects, so
    that FCI keeps the parties joined; then the closed-form curves for the chart."""
    print('T23 episodes FCI needs to keep two parties of a medium joined: linear model, load share %.1f, two-sided '
          'Fisher z tests at %.2f, power %.1f; %d seeded samples per row' % (T23_LOAD, T23_ALPHA, T23_POWER, T23_RUNS))
    for k, share in enumerate(T23_SHARES):
        corr = model_correlations(share, T23_LOAD)
        need = episodes_needed(share, alpha=T23_ALPHA, power=T23_POWER)
        print('  s=%.1f: correlation given nothing %.3f, one load %.3f, both %.3f; episodes needed %d' % (
            share, corr[()], corr[('li',)], corr[('li', 'lj')], need))
        for m, factor in enumerate(T23_FACTORS):
            n = max(round(factor * need), 6)
            marginal, kept = simulate_edge(share, T23_LOAD, n, T23_RUNS, T23_ALPHA, seed=10 * k + m + 1)
            power = fisher_power(share, n, alpha=T23_ALPHA)
            print('    n=%d: closed %.3f; drawn marginal %.3f (%.3f), kept %.3f (%.3f)' % (
                n, power, marginal, math.sqrt(marginal * (1 - marginal) / T23_RUNS), kept,
                math.sqrt(kept * (1 - kept) / T23_RUNS)))
    print('  curve, episodes: %s' % ' '.join(str(n) for n in T23_CURVE))
    for share in T23_SHARES:
        print('  curve, s=%.1f: %s' % (share, ' '.join('%.3f' % fisher_power(share, n, alpha=T23_ALPHA)
                                                   for n in T23_CURVE)))
