"""Every number of the seam-aware architecture series, one section per table or figure.

    python3 reproduce.py                   every section          python3 reproduce.py T3   one section
    python3 reproduce.py --check           the tests, then every section against expected/results.txt

T1 sets Grafana Mimir 3.2.7's realised incidence against its official drawings (Part 1, track 1), from the stored
files in data/ (data/manifest.json). T2 sets each Tally version's measured incidence against its frozen diagram
(Part 1, track 2); its four runs go in parallel processes. The command line is the repository's shared
tools/harness.py.
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'model'), os.path.join(HERE, '..', 'tools')]

import harness
from datafiles import path
from incidence.changelog import agreement, tally
from incidence.commons import BUFFER, FLOOR, SERVICE, WORKERS, commons_run
from incidence.compare import by_medium, compare
from incidence.decoupling import heavy_queries
from incidence.divided import divided_run
from incidence.inside import (
    coverage,
    order_outcomes,
    phase_spread,
    retry_queue,
    shard_overlap,
    simulated_edit_means,
    simulated_shard_overlap,
    simulated_skew,
    skew_window,
    switch_moments,
    trap_seam_size,
)
from incidence.lookback import ARMS, copied_13h
from incidence.mermaid import read_flowchart
from incidence.mimir import realise, roles_text
from incidence.rca import fault_runs
from incidence.score import media_of, mimir_drawing, run_v6, score
from incidence.tally import DIAGRAM_NAMES, incidence_of, run_version
from incidence.zoom import ambiguity_bits, cliques, coarsen, levels, masked, min_clique_cover, projection, read_back, region, writers


def t1():
    """Mimir 3.2.7: every medium of the rendered ingest-storage deployment, by instance arity, with its parties and
    roles, how the official drawings show it, and what they lose; then the rows whose module runs unconnected."""
    r = realise(path)
    rows = r['compare']
    seams = [x for x in rows if x['seam']]
    print('T1 Mimir 3.2.7 media against the official drawings: %d media, %d seams (n >= 2); drawn as node %d, '
          'as edges %d, absent %d' % (len(rows), len(seams), *(sum(x['drawn'] == k for x in seams)
                                                                  for k in ('node', 'edges', 'absent'))))
    for x in rows:
        parties = ' '.join('%s:%s' % (c, roles_text(r['media'][x['medium']]['parties'][c]))
                           for c in x['parties_realised'])
        print('  %-34s |P|=%-2d n=%-3d %-6s missing=%d lost=%s' % (
            x['medium'], x['logical'], x['instance'], x['drawn'] if x['seam'] else 'no-seam', len(x['missing']),
            ','.join(x['lost']) or '-'))
        print('      parties %s' % parties)
        if x['parties_drawn']:
            print('      drawn   %s; copies shown %s' % (' '.join(x['parties_drawn']), ' '.join(x['copies_shown']) or '-'))
    for d in sorted(r['dropped'], key=lambda d: (d['component'], d['module'], d['kind'], d['role'])):
        print('  dropped %s %s %s %s: %s' % (d['component'], d['module'], d['kind'], d['role'], d['reason']))
    for limit, readers in r['orphaned']:
        print('  per-tenant limit no running copy takes from the overrides: %s, read only by %s' % (limit, ', '.join(readers)))
    for module, ring, readers in r['starved']:
        print('  ring read by a module none of whose copies can see it: %s reads %s in %s' % (module, ring, ', '.join(readers)))


T2_HOURS, T2_END_OFFSET_S = 28.0, 13 * 3600.0


def _t2_run(version):
    return run_version(version, T2_HOURS, T2_END_OFFSET_S)


def t2():
    """Tally v1 to v4: each version run for 28 simulated hours (long enough for the compactor's first deletes: a 12 h
    block, then the 12 h deletion delay), with its second reader time-shifted 13 hours into the past (a window past
    query-store-after, so the store path is exercised behind the results cache); the incidence measured from the
    recorded calls, set against the version's frozen diagram. Control is not measurable from calls and is printed
    as such."""
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_t2_run, (1, 2, 3, 4)))
    print('T2 Tally v1 to v4 measured against their frozen diagrams: %.0f h runs, second reader shifted %.0f h into '
          'the past; control not measured' % (T2_HOURS, T2_END_OFFSET_S / 3600))
    for r in results:
        inc = incidence_of(r)
        media = by_medium(inc, r['replicas'])
        with open(os.path.join(HERE, 'diagrams', 'v%d.mmd' % r['version']), encoding='utf-8') as f:
            drawing = read_flowchart(f.read(), DIAGRAM_NAMES[r['version']])
        rows = compare(media, [drawing])
        seams = [x for x in rows if x['seam']]
        cov = coverage(rows)
        counts = {(c, m): n for c, m, n in r['counts']}
        print('  v%d seed %d, %d calls: %d media, %d seams; drawn as node %d, as edges %d, absent %d' % (
            r['version'], r['seed'], r['calls'], len(rows), len(seams),
            *(sum(x['drawn'] == k for x in seams) for k in ('node', 'edges', 'absent'))))
        print('    coverage: %d of %d parties joined to a node' % (cov['drawn'], cov['parties']))
        for x in rows:
            parties = ' '.join('%s:%s[%d]' % (c, roles_text(media[x['medium']]['parties'][c]), counts[(c, x['medium'])])
                               for c in x['parties_realised'])
            print('    %-30s |P|=%-2d n=%-3d %-7s missing=%d lost=%s' % (
                x['medium'], x['logical'], x['instance'], x['drawn'] if x['seam'] else 'no-seam',
                len(x['missing']), ','.join(x['lost']) or '-'))
            print('        parties %s' % parties)
            if x['parties_drawn']:
                print('        drawn   %s; copies shown %s' % (' '.join(x['parties_drawn']),
                                                           ' '.join(x['copies_shown']) or '-'))
        for c, m, roles in r['actor_incidence']:
            print('    actor %s on %s: %s' % (c, m, roles_text({k: set(v) for k, v in roles.items()})))


REGIONS = ('ends-lost', 'copies-lost', 'arrow-suffices', 'one-component', 'no-seam')


def t3():
    """Mimir 3.2.7 drawn in arrows alone and at coarser grains: the projection of the realised incidence, the media
    it masks, the fewest and the most party sets that draw it, the bounds in bits on how many systems of groups draw it, the groups its maximal cliques read back; each medium's region at four grains (each component
    a box; each target a box, the rule path's components joining the query path's; the read-write mode's three processes
    from mimir-2.17.0; one box); and the processes that write each
    seam."""
    r = realise(path)
    media, comps = r['media'], r['components']
    names = sorted(comps)
    arrows = projection(media)
    multi = {m: v for m, v in media.items() if len(v['parties']) >= 2}
    hidden = masked(media)
    rest = {m: v for m, v in media.items() if m not in hidden}
    print('T3 Mimir 3.2.7 in arrows alone and at coarser grains: %d components, %d of %d pairs joined; %d media of '
          'two or more components, %d distinct party sets' % (
              len(names), len(arrows), len(names) * (len(names) - 1) // 2, len(multi),
              len({frozenset(v['parties']) for v in multi.values()})))
    print('  party sets that draw these arrows: fewest %d (covering cliques), most %d (cliques of two or more)' % (
        min_clique_cover(names, arrows), len(cliques(names, arrows))))
    lo, hi = ambiguity_bits(names, arrows)
    lean_arrows = projection({m: v for m, v in media.items() if not m.startswith('overrides:')})
    lo2, hi2 = ambiguity_bits(names, lean_arrows)
    print('  systems of groups that draw these arrows: at least 2^%d, fewer than 2^%d; without the runtime overrides, '
          '%d arrows: at least 2^%d, fewer than 2^%d' % (lo, hi, len(lean_arrows), lo2, hi2))
    for m, v in sorted(multi.items(), key=lambda kv: (-len(kv[1]['parties']), kv[0])):
        own = projection({m: v}) - projection({k: w for k, w in media.items() if k != m})
        print('    %-34s |P|=%-2d arrows %-2d of its own %-2d%s' % (
            m, len(v['parties']), len(projection({m: v})), len(own), '  masked' if m in hidden else ''))
    print('  masked media: %d; removed together the arrows are %s' % (
        len(hidden), 'unchanged' if projection(rest) == arrows else 'changed'))
    back = read_back(media)
    print('  read back by maximal cliques: %d groups, %d of them true; %d of %d true groups inside another, %d maximal '
          'cliques inside no group; masked media inside one other medium: %d of %d' % (
              len(back['maximal']), back['recovered'], len(back['nested']), back['groups'], len(back['uncovered']),
              sum(any(frozenset(media[m]['parties']) < g for g in map(frozenset, (v['parties'] for v in multi.values())))
                  for m in hidden), len(hidden)))
    lean = read_back({m: v for m, v in media.items() if not m.startswith('overrides:')})
    print('  without the runtime overrides: %d groups read back, %d of them true; %d of %d true groups inside another, '
          '%d maximal cliques inside no group' % (len(lean['maximal']), lean['recovered'], len(lean['nested']),
                                                  lean['groups'], len(lean['uncovered'])))
    with open(path('mimir_readwrite.json'), encoding='utf-8') as f:
        groups = json.load(f)['groups']
    seams = {m: v for m, v in media.items() if v['instance'] >= 2}
    for level, group in levels(comps, groups).items():
        out = coarsen(seams, group)
        counts = {k: sum(region(x['logical'], x['instance']) == k for x in out.values()) for k in REGIONS}
        print('  grain %-13s boxes %-2d seams: %s' % (level, len(set(group.values())),
                                                      ' '.join('%s %d' % kv for kv in counts.items())))
        for m in sorted(out):
            print('    %-34s |P|=%-2d n=%-3d %s' % (m, out[m]['logical'], out[m]['instance'],
                                                    region(out[m]['logical'], out[m]['instance'])))
    w = writers(seams)
    print('  seams with two or more writing processes: %d of %d' % (
        sum(x['processes'] >= 2 for x in w.values()), len(seams)))
    for m in sorted(w):
        print('    %-34s writers %d components, %d processes' % (m, w[m]['components'], w[m]['processes']))


def t4():
    """Mimir 3.2.7's register against the official drawings: per seam, the parties the drawings join to its node of
    all its parties (a medium drawn as arrows or not drawn has no node), and the totals."""
    cov = coverage(realise(path)['compare'])
    print('T4 Mimir 3.2.7 register coverage by the official drawings: %d seams, %d of %d parties joined to a node' % (
        cov['seams'], cov['drawn'], cov['parties']))
    for m, (drawn, parties) in sorted(cov['media'].items(), key=lambda kv: (-kv[1][1], kv[0])):
        print('  %-34s %d of %d' % (m, drawn, parties))


T5_COPIES, T5_RATE, T5_AMPLIFICATION = 10, 0.04, (2, 3, 4)
T5_TIMEOUT, T5_BACKLOG, T5_SEEDS = 10.0, 100, 20


def t5():
    """The trap on a shared medium (closed form and seeded check): ten copies, each sending first attempts at 4% of
    what the medium serves while full; per amplification, the amplified load of the first k copies and the trap's seam
    size; then a queue with client timeouts and retries, after a trigger, over 20 seeds: how many stay trapped."""
    print('T5 trap on a shared medium: %d copies at %.2f of capacity each; amplified load of k copies, seam size' % (
        T5_COPIES, T5_RATE))
    for a in T5_AMPLIFICATION:
        size = trap_seam_size([T5_RATE] * T5_COPIES, a, 1.0)
        loads = ' '.join('%.2f' % (a * k * T5_RATE) for k in range(1, T5_COPIES + 1))
        print('  A=%d loads %s seam-size %s' % (a, loads, size if size else 'none'))
    print('  simulated: one server, timeout %.0f service times, %d stale attempts after the trigger; seeds of %d '
          'still trapped (under half served in time over the last quarter), by k' % (T5_TIMEOUT, T5_BACKLOG, T5_SEEDS))
    for a in T5_AMPLIFICATION:
        print('  A=%d %s' % (a, ' '.join(str(sum(retry_queue({'all': k * T5_RATE}, attempts=a, seed=sd)['all'] < 0.5
                                                 for sd in range(1, T5_SEEDS + 1))) for k in range(1, T5_COPIES + 1))))


T6_PERIOD, T6_MAX, T6_SIMULATED, T6_TRIALS = 10.0, 40, (2, 5, 10, 20, 31, 40), 20000
T6_LEAD, T6_CLOCK, T6_COPIES = 12.0, 0.010, 31  # clocks within 10 ms, above chrony's few milliseconds over the Internet
T6_EDITS, T6_ARRANGEMENTS, T6_BAND = 50, 10000, (8.9, 9.9)  # F6: edits per measurement, phase arrangements, band


def t6():
    """View skew (closed form and seeded check): n copies reread a medium on independent timers of period 10 s; the
    mean time they disagree after a change, T (n - 1) / (n + 1), for n = 1..40, and the mean from 20,000 seeded draws
    at six values of n, Mimir's 31 readers of the runtime overrides among them. Then the stamped moment: each change
    takes effect 12 s after it is written, by clocks whose errors spread evenly over 10 ms; the same window with the
    clock spread for the period, closed and seeded, and the moments 31 copies start using one change under each
    design, from one seed. Last, F6's measurement with the phases fixed between restarts: the spread of the mean over
    many edits across arrangements (closed form), and for 50 edits at random times the spread of their mean and the
    share of arrangements whose mean falls outside F6's band, from 10,000 seeded arrangements."""
    print('T6 view skew: copies rereading every %.0f s on independent timers; mean seconds of disagreement' % T6_PERIOD)
    print('  closed %s' % ' '.join('%d:%.3f' % (n, skew_window(n, T6_PERIOD)) for n in range(1, T6_MAX + 1)))
    print('  simulated %s' % ' '.join('%d:%.3f' % (n, simulated_skew(n, T6_PERIOD, T6_TRIALS, seed=n))
                                      for n in T6_SIMULATED))
    print('  stamped lead %.0f s, clock spread %.3f s' % (T6_LEAD, T6_CLOCK))
    print('  stamped-closed %s' % ' '.join('%d:%.6f' % (n, skew_window(n, T6_CLOCK)) for n in T6_SIMULATED))
    print('  stamped-simulated %s' % ' '.join('%d:%.6f' % (n, simulated_skew(n, T6_CLOCK, T6_TRIALS, seed=1000 + n))
                                              for n in T6_SIMULATED))
    reload, stamped = switch_moments(T6_COPIES, T6_PERIOD, T6_LEAD, T6_CLOCK, seed=1)
    print('  moments reload %s' % ' '.join('%.3f' % t for t in sorted(reload)))
    print('  moments stamped %s' % ' '.join('%.4f' % t for t in sorted(stamped)))
    means = simulated_edit_means(T6_COPIES, T6_PERIOD, T6_EDITS, T6_ARRANGEMENTS, seed=1)
    avg = sum(means) / len(means)
    sd = (sum((x - avg) ** 2 for x in means) / len(means)) ** 0.5
    out = sum(1 for x in means if not T6_BAND[0] <= x <= T6_BAND[1])
    print('  frozen phases %d copies: arrangement spread %.3f s closed; %d edits, mean %.3f s, sd %.3f s, outside '
          '%.1f..%.1f s in %d of %d arrangements' % (T6_COPIES, phase_spread(T6_COPIES, T6_PERIOD), T6_EDITS, avg, sd,
                                                    T6_BAND[0], T6_BAND[1], out, T6_ARRANGEMENTS))


T7_SHARDS, T7_TRIALS = ((50, 4), (50, 50)), 200000


def t7():
    """Shuffle sharding (closed form): two tenants each given s of q instances at random; the probability that they
    share exactly j, for Mimir's documented example (4 of 50) and for a shard of every instance."""
    print('T7 shuffle sharding: probability (percent) that two tenants share exactly j of their s instances out of q')
    for q, sh in T7_SHARDS:
        print('  q=%d s=%d %s' % (q, sh, ' '.join('%d:%.4f' % (j, 100 * p) for j, p in enumerate(shard_overlap(q, sh))
                                                  if p > 0)))
    q, sh = T7_SHARDS[0]
    print('  simulated q=%d s=%d, %d seeded pairs: %s' % (q, sh, T7_TRIALS, ' '.join(
        '%d:%.3f' % (j, 100 * p) for j, p in enumerate(simulated_shard_overlap(q, sh, T7_TRIALS, seed=1)))))


T8_RATES, T8_SEEDS = {'noisy': 0.40, 'quiet-1': 0.05, 'quiet-2': 0.05}, 20


def t8():
    """The bulkhead (seeded): three tenants send first attempts at 40%, 5% and 5% of what the queue serves, three
    attempts each, after a trigger; one queue served first come first served against a queue per tenant served in
    turn. Per tenant, the seeds of 20 still trapped and the mean share served within the timeout."""
    print('T8 bulkhead: tenants at %s of capacity, A=3, %d seeds; trapped seeds and mean share served in time' % (
        ' '.join('%s=%.2f' % kv for kv in T8_RATES.items()), T8_SEEDS))
    for disc in ('fifo', 'round-robin'):
        runs = [retry_queue(T8_RATES, attempts=3, seed=sd, discipline=disc) for sd in range(1, T8_SEEDS + 1)]
        print('  %-11s %s' % (disc, ' '.join('%s:%d/%.3f' % (t, sum(r[t] < 0.5 for r in runs),
                                                            sum(r[t] for r in runs) / len(runs)) for t in T8_RATES)))


def t9():
    """The order seam of the DynamoDB reading, enumerated: two copies, one applying an old plan and one a new plan and
    then cleaning up old plans, each checking and then writing; every interleaving of their five steps, and how many
    end with the endpoint empty, with checks made on a view and with each write and the clean-up testing the record."""
    print('T9 order seam: interleavings of two check-then-write copies and a clean-up; those that end empty and those that end with the old plan')
    for cond in (False, True):
        orders, empty, stale = order_outcomes(conditional=cond)
        print('  %-26s orders %d, empty %d, old plan %d' % ('conditional on the record' if cond else 'checked on a view',
                                                           orders, empty, stale))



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
    print('  stated rollout orders %d; stated cross-component conditions %d' % (t['order'], t['cond']))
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
    """What each instrument draws of the media (Part 3, rulings M9-a to M9-f and M9-k of the M9 design note). Tally v6 in the small topology, run for
    16 simulated hours with the second reader shifted 13 hours into the past (the store path is reached once data is
    older than query-store-after), read hour by hour; the truth from the recorded calls and the tap. Mimir 3.2.7
    from T1's register, with the two trace profiles' rules applied medium by medium."""
    r = run_v6(T13_HOURS, T13_END_OFFSET_S)
    media = media_of(r['truth'])
    print('T13 instruments against the register by Definition 4: Tally v6 small topology, %.0f h, reader shifted %.0f '
          'h, seed %d; Mimir 3.2.7 from T1' % (r['hours'], T13_END_OFFSET_S / 3600, r['seed']))
    for label, keys in T13_DRAWINGS:
        _t13_lines('tally ' + label, media, [r['drawings'][k] for k in keys])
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


def t14():
    """Where blame lands under faults inside media (Part 3, rulings M9-g to M9-j of the M9 design note): v6 in the small topology, one
    fault at hour 14 in steady state (10 minutes, the log's 5; M9-l), five seeds a fault and a quiet control, each
    seed's faults forked from one base run; the anomaly of each component from its spans, the random walk on the
    trace graph of Mimir's own instrumentation, the magnitude ranking and the register's rule."""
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
            f, rs[0]['target'] or '-', sum(r['detected'] for r in rs), len(rs), sum(r['walk_is_party'] for r in rs),
            sum(r['magnitude_is_party'] for r in rs), sum(r['register_names_it'] for r in rs)))
    print('  node rankers\' first picks on detected media faults: %d, of which %d on a party of the faulty medium '
          'that touches the most media' % (picks, busy))

T15_POLICIES = ('none', 'copy', 'pooled', 'owner')
T15_COPIES = (1, 2, 4, 8)
T15_SEEDS = (1, 2, 3, 4, 5)
T15_CAPS = (16, 18, 20, 24, 32)  # the owner's cap on outstanding requests, swept to trace the frontier


def _t15_cell(args):
    policy, k, seed, cap = args
    r = commons_run(policy, k, seed, owner_capacity=cap)
    lat = sorted(r['latencies'])
    return {'policy': policy, 'k': k, 'seed': seed, 'cap': cap, 'answered': r['answered'] / r['measured'],
            'median': lat[len(lat) // 2], 'mean': sum(lat) / len(lat),
            'refused': (r['refused'] + r['blocked'] + r['gave_up'] + r['failed']) / r['offered']}


def _span(values, fmt):
    return (fmt + ' [' + fmt + ', ' + fmt + ']') % (sum(values) / len(values), min(values), max(values))


def t15():
    """Definition 9 and Proposition 5 (Part 4, the M10 design note): the query path's queue, a pool of 16
    querier workers at a mean of 0.2 s a job, offered 1.5 times its capacity, spread over k frontend copies; Mimir's
    default (none), Envoy's adaptive limit per copy, a pooled limit, and the scheduler's cap at the workers (owner).
    Per policy and k: answered per second, median and mean round trip, the share of queries not answered (mean
    [min, max] over five seeds); the owner's cap swept from the workers up, which traces the frontier of
    Definition 9; for each client-limit point, the smallest cap that answers at least as much with a median no
    longer; then the fluid bound of Proposition 5 on the mean round trip under client limits."""
    cells = [(p, k, sd, None) for p in T15_POLICIES for k in T15_COPIES for sd in T15_SEEDS]
    cells += [('owner', 1, sd, cap) for cap in T15_CAPS if cap != WORKERS for sd in T15_SEEDS]
    with ProcessPoolExecutor(max_workers=16) as pool:
        rows = list(pool.map(_t15_cell, cells))
    print('T15 one shared queue under four policies: %d workers, mean service %.1f s, offered 1.5 times capacity, '
          'seeds %s' % (WORKERS, SERVICE, ','.join(map(str, T15_SEEDS))))
    for p in T15_POLICIES:
        for k in T15_COPIES:
            rs = [r for r in rows if r['policy'] == p and r['k'] == k and r['cap'] is None]
            print('  %-6s k=%d answered/s %s median s %s mean s %s not answered %s' % (
                p, k, _span([r['answered'] for r in rs], '%.1f'), _span([r['median'] for r in rs], '%.3f'),
                _span([r['mean'] for r in rs], '%.3f'), _span([r['refused'] for r in rs], '%.2f')))
    mean = lambda rs, key: sum(r[key] for r in rs) / len(rs)  # noqa: E731
    front = {}
    for cap in T15_CAPS:
        rs = [r for r in rows if r['policy'] == 'owner' and r['k'] == 1 and (r['cap'] or WORKERS) == cap]
        front[cap] = (mean(rs, 'answered'), mean(rs, 'median'))
        print('  owner  cap=%d answered/s %s median s %s' % (
            cap, _span([r['answered'] for r in rs], '%.1f'), _span([r['median'] for r in rs], '%.3f')))
    for p in ('copy', 'pooled'):
        for k in T15_COPIES:
            rs = [r for r in rows if r['policy'] == p and r['k'] == k and r['cap'] is None]
            a, m = mean(rs, 'answered'), mean(rs, 'median')
            caps = [c for c in T15_CAPS if front[c][0] >= a and front[c][1] <= m]
            print('  %-6s k=%d dominated by the owner\'s cap %s' % (p, k, min(caps) if caps else 'none'))
    fluid = lambda x: SERVICE * max(1.0, x / WORKERS)  # noqa: E731
    for k in T15_COPIES:
        print('  bound k=%d: round trip at least %.3f s at the floors (%d per copy); with a limit above its floor more '
              'than %.3f s, (1 + b) times that (fluid queue)' % (k, fluid(k * FLOOR), FLOOR, (1 + BUFFER) * fluid(k * FLOOR)))


T16_ARMS = (('seen', 0.0), ('bounded', 0.0), ('seen', 60.0), ('bounded', 60.0))
T16_SEEDS = (1, 2, 3, 4, 5)


def _t16_cell(args):
    (membership, rejoin), seed = args
    return divided_run(membership, seed, at=900.0, duration=1200.0, rejoin=rejoin)


def t16():
    """Proposition 6 (Part 4): one of v6's three distributors cut off from the gossip cluster for 20 minutes from
    minute 15, a tenant offering about twice its rate of 26 samples/s; Mimir's count and v6-SA's bounded count
    (floor one half of three, hold 120 s), each without and with a 60 s rejoin. Per arm, each window's admitted rate
    over the level before the cut (mean [min, max] over five seeds), the cut's prediction from each side's count,
    and how many seeds still had the lone distributor apart five minutes after the heal."""
    cells = [(arm, sd) for arm in T16_ARMS for sd in T16_SEEDS]
    with ProcessPoolExecutor(max_workers=10) as pool:
        rows = list(pool.map(_t16_cell, cells))
    print('T16 a limit divided over a split view: 3 distributors, one cut for 20 min, rate 26 samples/s, seeds %s' %
          ','.join(map(str, T16_SEEDS)))
    for membership, rejoin in T16_ARMS:
        rs = [r for r in rows if r['membership'] == membership and r['rejoin'] == rejoin]
        ratio = {w: [r[w + '_admitted'] / r['before_admitted'] for r in rs] for w in ('held', 'cut', 'after')}
        pred = [r['cut_predicted'] / r['rate'] for r in rs]
        apart = sum(r['counts']['dist3']['after_seen'] == 1 for r in rs)
        print('  %-7s rejoin %2.0f s: held %s cut %s (predicted %s of the rate) after %s; apart after the heal %d of %d' % (
            membership, rejoin, _span(ratio['held'], '%.2f'), _span(ratio['cut'], '%.2f'), _span(pred, '%.2f'),
            _span(ratio['after'], '%.2f'), apart, len(rs)))

SECTIONS = harness.collect(globals())

if __name__ == '__main__':
    sys.exit(harness.main(sys.argv[1:], HERE, SECTIONS))
