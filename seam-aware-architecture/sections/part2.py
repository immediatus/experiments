"""Sections of Part 2, The Third Configuration: T10, T11, T12, T18, T20."""

import json
from concurrent.futures import ProcessPoolExecutor

from datafiles import path
from incidence.changelog import agreement, flag_pairs, tally
from incidence.decoupling import heavy_queries
from incidence.intervals import clopper_pearson, dispersion, kappa_interval, poisson_interval
from incidence.lookback import ARMS, copied_13h
from incidence.window import both_mean, exposure_mean, simulated_window


def t10():
    """The census of Mimir's default changes (Part 2): the [CHANGE] entries of 2.0.0 to 3.2.7 that mention a
    default, from the stored facts and the hand classification; the media whose inside they set, with the drawing
    unchanged or changed; the stated rollout orders and cross-component conditions; and the prefix rule read as a
    second rater against the reading."""
    with open(path('mimir_changelog.json'), encoding='utf-8') as f:
        facts = json.load(f)
    with open(path('mimir_defaults_review.json'), encoding='utf-8') as f:
        review = json.load(f)
    t = tally(facts, review)
    print('T10 Mimir default changes 2.0.0 to 3.2.7 (binary and jsonnet): %d entries; a shared medium\'s inside %d '
          '(drawing unchanged %d, changed %d); %s' % (t['entries'], t['media'], t['inside_b_fixed'], t['b_changed'],
                                                     ', '.join('%s %d' % kv for kv in t['by_other'].items())))
    print('  by medium: ' + ', '.join('%s %d' % kv for kv in t['by_medium'].items()))
    rel = sorted(t['by_release'], key=lambda r: tuple(int(x) for x in r.split('.')))
    print('  by release (entries/media): ' + ' '.join('%s %d/%d' % ((r,) + t['by_release'][r]) for r in rel))
    print('  stated rollout orders %d; stated cross-component conditions %d, on a shared medium\'s inside %d' % (
        t['order'], t['cond'], t['cond_media']))
    a = agreement(facts, review)
    print('  prefix rule against the reading: %d entries name a flag; agreement %.2f, kappa %.2f; same medium %d of %d'
          % (a['n'], a['observed'], a['kappa'], *a['kind_agree']))


T11_SEED = 1


def t11():
    """The copied lookback (Part 2): one of v6's four partitions set INACTIVE an hour into a run of the small
    topology, its ingesters removed after the arm's downscale delay, and a querier asked every hour from 10 to 26
    hours later for the hour before it went INACTIVE; real time constants, one seed per arm. Per arm (the seven
    settings raised from 13 to 25 hours in groups, the store cut-off to 24), the acknowledged samples of that hour
    and how many a querier did not return at each hour, the hours a query failed, and whether the partition was
    left in the ring."""
    with ProcessPoolExecutor(max_workers=len(ARMS)) as pool:
        rows = list(pool.map(copied_13h, [(T11_SEED, arm) for arm in ARMS]))
    print('T11 the copied lookback: v6 small topology, partition 3 INACTIVE 1 h into the run, the hour before it asked '
          'of a querier every hour from 10 h to 26 h after; seed %d, one run per arm' % T11_SEED)
    for r in rows:
        m = r['missing_by_hour_after_downscale']
        print('  %-20s acked %d; missing at hours 10 to 26: %s; failed %s; partition left %s' % (
            r['arm'], r['acked_in_hour'], ' '.join(str(m[h]) for h in sorted(m)),
            ' '.join(sorted(r['failed_by_hour'], key=int)) or '-', 'yes' if r['partition_3_left'] else 'no'))


T12_SEEDS = (1, 2, 3, 4, 5)
T12_READERS = (0, 32, 64)


def _median_span(values, fmt):
    xs = sorted(values)
    return (fmt + ' [' + fmt + ', ' + fmt + ']') % (xs[len(xs) // 2], xs[0], xs[-1])


def t12():
    """Decoupling converts (Part 2): v5 and v6 in the shape of v5's write load, 32 tenants writing while 0, 32 or 64
    extra readers ask every second, from 600 s, for the last hour of a tenant whose series span every ingester; a
    probe reads a second tenant every 2 s, strongly in v6. Over 600 s to 900 s and five seeds (median [min, max]):
    the busiest ingester's share of its cores, the writers' 99th-percentile push latency, the strong reads' 99th-
    percentile wait at the ingesters, the probe's median latency, and the heavy readers' answers and failures; then,
    seed by seed, whether v5's push tail at 64 readers is over twice its tail at none and whether v6's strong-read
    wait rises with the readers."""
    cells = [(seed, v, h) for seed in T12_SEEDS for v in (5, 6) for h in T12_READERS]
    with ProcessPoolExecutor(max_workers=16) as pool:
        rows = list(pool.map(heavy_queries, cells))
    run = {(r['seed'], r['version'], r['heavy']): r for r in rows}
    print('T12 heavy queries against v5 and v6: %d tenants writing, extra readers %s from 600 s, seeds %s' % (
        32, ','.join(map(str, T12_READERS)), ','.join(map(str, T12_SEEDS))))
    for v in (5, 6):
        for h in T12_READERS:
            rs = [run[seed, v, h] for seed in T12_SEEDS]
            wait = [r['strong_wait_p99_s'] for r in rs if r['strong_wait_p99_s'] is not None]
            print('  v%d readers=%-2d busiest ingester %s push p99 s %s strong wait p99 s %s probe p50 s %s '
                  'heavy answered %s failed %s' % (
                      v, h, _median_span([r['ingester_busy']['max'] for r in rs], '%.3f'),
                      _median_span([r['push_p99_s'] for r in rs], '%.4f'),
                      _median_span(wait, '%.3f') if wait else '-',
                      _median_span([r['probe_p50_s'] for r in rs], '%.3f'),
                      _median_span([r['heavy_ok'] for r in rs], '%d'),
                      _median_span([r['heavy_failed'] for r in rs], '%d')))
    doubled = sum(run[s, 5, 64]['push_p99_s'] > 2 * run[s, 5, 0]['push_p99_s'] for s in T12_SEEDS)
    rising = sum(run[s, 6, 0]['strong_wait_p99_s'] < run[s, 6, 32]['strong_wait_p99_s'] < run[s, 6, 64]['strong_wait_p99_s']
                 for s in T12_SEEDS)
    print('  v5 push p99 at 64 readers over twice that at 0 in %d of %d seeds; v6 strong wait p99 rising 0 < 32 < 64 in '
          '%d of %d' % (doubled, len(T12_SEEDS), rising, len(T12_SEEDS)))


T18_EQUAL = (1, 2, 3, 4, 6, 8, 12, 16, 24)
T18_UNEQUAL = ((1, 3), (3, 8), (3, 24))
T18_LIFETIMES = (0.5, 1.0, 4.0)  # in periods, for a = 3 writers and b = 8 readers
T18_TRIALS = 20000


def t18():
    """The window of a change (Part 2): a simultaneous change of two parties whose copies switch at independent
    uniform moments of a period T; the expected time some mixed configuration is live and the time both are, as a
    share of T, exact against seeded draws."""
    print('T18 window of a simultaneous change: copies switch at independent uniform moments of T; exposure and both '
          'live as a share of T, exact and from %d seeded draws (mean, standard error)' % T18_TRIALS)
    print('  exact, a = b = 1 to 24: exposure %s' % ' '.join('%.4f' % exposure_mean(n, n, 1.0, 0.0) for n in range(1, 25)))
    print('  exact, a = b = 1 to 24: both %s' % ' '.join('%.4f' % both_mean(n, n, 1.0) for n in range(1, 25)))
    cases = [(n, n, 0.0) for n in T18_EQUAL] + [(a, b, 0.0) for a, b in T18_UNEQUAL] + [(3, 8, ell) for ell in T18_LIFETIMES]
    for k, (a, b, ell) in enumerate(cases):
        sim = simulated_window(a, b, 1.0, ell, T18_TRIALS, seed=k + 1)
        both = '%.4f' % both_mean(a, b, 1.0) if ell == 0 else '-'
        print('  a=%-2d b=%-2d lifetime %.1f T: exposure %.4f, drawn %.4f (%.4f); both %s, drawn %.4f (%.4f)' % (
            a, b, ell, exposure_mean(a, b, 1.0, ell), sim['exposure'], sim['exposure_se'], both, sim['both'],
            sim['both_se']))


T20_DRAWS, T20_SEED = 10000, 1


def t20():
    """How sure the census is (Part 2): exact 95% intervals for its shares and for the rate of medium changes per
    minor release after 2.0.0, the dispersion of that rate, and a seeded bootstrap interval for the prefix rule's kappa."""
    with open(path('mimir_changelog.json'), encoding='utf-8') as f:
        facts = json.load(f)
    with open(path('mimir_defaults_review.json'), encoding='utf-8') as f:
        review = json.load(f)
    t = tally(facts, review)

    def share(label, k, n):
        lo, hi = clopper_pearson(k, n)
        print('  %s: %d of %d, %.3f, interval %.3f to %.3f' % (label, k, n, k / n, lo, hi))

    print('T20 census uncertainty: exact 95%% intervals; kappa by %d bootstrap draws, seed %d' % (T20_DRAWS, T20_SEED))
    share("entries that set a shared medium's inside", t['media'], t['entries'])
    share('of those, with the drawing unchanged', t['inside_b_fixed'], t['media'])
    share('entries that state a cross-component condition', t['cond'], t['entries'])
    share('inherited defaults that state one', t['cond_inherited'], t['inside_b_fixed'])
    share('entries that state a rollout order', t['order'], t['entries'])
    minors = {}
    for release, (_, media) in t['by_release'].items():
        major, minor = release.split('.')[:2]
        if release != '2.0.0':
            minors[(int(major), int(minor))] = minors.get((int(major), int(minor)), 0) + media
    counts = [minors[k] for k in sorted(minors)]
    lo, hi = poisson_interval(sum(counts))  # integer sum
    print('  medium changes per minor release after 2.0.0: %d over %d, %.2f, interval %.2f to %.2f; variance over mean '
          '%.2f; releases with none %d' % (sum(counts), len(counts), sum(counts) / len(counts), lo / len(counts),  # integer sum
                                          hi / len(counts), dispersion(counts), counts.count(0)))
    a = agreement(facts, review)
    lo, hi = kappa_interval(flag_pairs(facts, review), T20_DRAWS, T20_SEED)
    print('  prefix rule against the reading: kappa %.2f, interval %.2f to %.2f over %d entries' % (
        a['kappa'], lo, hi, a['n']))
