"""Sections of Part 1, What an Arrow Carries: T1, T2, T3, T4, T5, T6, T7, T8, T9."""


import json
import math
import os
from concurrent.futures import ProcessPoolExecutor

from datafiles import path
from incidence.cairn import DIAGRAM_NAMES, incidence_of, run_version
from incidence.compare import by_medium, compare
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
from incidence.mermaid import read_flowchart
from incidence.mimir import realise, roles_text
from incidence.zoom import (
    ambiguity_bits,
    cliques,
    coarsen,
    levels,
    masked,
    min_clique_cover,
    projection,
    read_back,
    region,
    writers,
)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the experiment's folder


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
    """Cairn v1 to v4: each version run for 28 simulated hours (long enough for the compactor's first deletes: a 12 h
    block, then the 12 h deletion delay), with its second reader time-shifted 13 hours into the past (a window past
    query-store-after, so the store path is exercised behind the results cache); the incidence measured from the
    recorded calls, set against the version's frozen diagram. Control is not measurable from calls and is printed
    as such."""
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_t2_run, (1, 2, 3, 4)))
    print('T2 Cairn v1 to v4 measured against their frozen diagrams: %.0f h runs, second reader shifted %.0f h into '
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
    print('  without the runtime overrides, party sets that draw these arrows: fewest %d, most %d' % (
        min_clique_cover(names, lean_arrows), len(cliques(names, lean_arrows))))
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
              sum(any(frozenset(media[m]['parties']) < g for g in map(frozenset, (v['parties'] for v in multi.values())))  # integer sum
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
    avg = math.fsum(means) / len(means)
    sd = (math.fsum((x - avg) ** 2 for x in means) / len(means)) ** 0.5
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
                                                            math.fsum(r[t] for r in runs) / len(runs)) for t in T8_RATES)))


def t9():
    """The order seam of the DynamoDB reading, enumerated: two copies, one applying an old plan and one a new plan and
    then cleaning up old plans, each checking and then writing; every interleaving of their five steps, and how many
    end with the endpoint empty, with checks made on a view and with each write and the clean-up testing the record."""
    print('T9 order seam: interleavings of two check-then-write copies and a clean-up; those that end empty and those that end with the old plan')
    for cond in (False, True):
        orders, empty, stale = order_outcomes(conditional=cond)
        print('  %-26s orders %d, empty %d, old plan %d' % ('conditional on the record' if cond else 'checked on a view',
                                                           orders, empty, stale))
