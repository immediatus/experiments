"""Sections of Part 4, Every Control Is a Party: T15, T16, T19, T22."""

import math
from concurrent.futures import ProcessPoolExecutor

from incidence.cells import erlang_c, halfin_whitt_wait, headroom, heavy_tail, servers_for, simulated_wait
from incidence.commons import BUFFER, FLOOR, SERVICE, WORKERS, commons_run
from incidence.divided import divided_run
from incidence.retries import budget_bound, expected_attempts, simulate_chain

T15_POLICIES = ('none', 'copy', 'pooled', 'owner')
T15_COPIES = (1, 2, 4, 8)
T15_SEEDS = (1, 2, 3, 4, 5)
T15_CAPS = (16, 18, 20, 24, 32)  # the owner's cap on outstanding requests, swept to trace the frontier


def _t15_cell(args):
    policy, k, seed, cap = args
    r = commons_run(policy, k, seed, owner_capacity=cap)
    lat = sorted(r['latencies'])
    return {'policy': policy, 'k': k, 'seed': seed, 'cap': cap, 'answered': r['answered'] / r['measured'],
            'median': lat[len(lat) // 2], 'mean': math.fsum(lat) / len(lat),
            'refused': (r['refused'] + r['blocked'] + r['gave_up'] + r['failed']) / r['offered']}


def _span(values, fmt):
    return (fmt + ' [' + fmt + ', ' + fmt + ']') % (math.fsum(values) / len(values), min(values), max(values))


def t15():
    """Definition 10 and Proposition 7 (Part 4, the M10 design note): the query path's queue, a pool of 16
    querier workers at a mean of 0.2 s a job, offered 1.5 times its capacity, spread over k frontend copies; Mimir's
    default (none), Envoy's adaptive limit per copy, a pooled limit, and the scheduler's cap at the workers (owner).
    Per policy and k: answered per second, median and mean round trip, the share of queries not answered (mean
    [min, max] over five seeds); the owner's cap swept from the workers up, which traces the frontier of
    Definition 10; for each client-limit point, the smallest cap that answers at least as much with a median no
    longer; then the fluid bound of Proposition 7 on the mean round trip under client limits."""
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
    mean = lambda rs, key: math.fsum(r[key] for r in rs) / len(rs)  # noqa: E731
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
    """Proposition 8 (Part 4): one of v6's three distributors cut off from the gossip cluster for 20 minutes from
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


T19_LOAD, T19_BETA = 100.0, 1.0
T19_CELLS = (1, 2, 4, 5, 10, 20, 25)
T19_CUSTOMERS = 200000
T19_SEEDS = tuple(range(1, 21))  # the lognormal comparison: its mean wait is heavy-tailed, one seed is not enough


def t19():
    """Definition 12's frontier, exactly (Part 4): a load of 100 servers split evenly into k cells, each an M/M/n queue
    staffed by Erlang C to the probability of waiting that the square-root rule meets at beta = 1; the exact spare
    servers against beta * sqrt(k A), and one cell of each split simulated with exponential and lognormal service,
    once with seed k and over T19_SEEDS for the lognormal mean wait, whose estimate is heavy-tailed."""
    alpha = halfin_whitt_wait(T19_BETA)
    print('T19 splitting frontier, exact: load %.0f servers, target probability of waiting %.4f (square-root rule at '
          'beta %.0f); one cell per split simulated, %d arrivals, standard errors from batch means' % (
              T19_LOAD, alpha, T19_BETA, T19_CUSTOMERS))
    print('  spare, k = 1 to 25: exact %s' % ' '.join('%.1f' % headroom(T19_LOAD, k, alpha) for k in range(1, 26)))
    print('  spare, k = 1 to 25: square root %s' % ' '.join('%.1f' % (T19_BETA * (k * T19_LOAD) ** 0.5)
                                                          for k in range(1, 26)))
    for k in T19_CELLS:
        cell = T19_LOAD / k
        n = servers_for(cell, alpha)
        exp = simulated_wait(n, cell, 'exp', T19_CUSTOMERS, seed=k)
        heavy = simulated_wait(n, cell, 'lognormal', T19_CUSTOMERS, seed=k)
        print('  k=%-2d share %5.1f%%: %d servers per cell at load %.1f, spare exact %.1f, square root %.1f; Erlang C '
              '%.4f; drawn exponential %.4f (%.4f) mean wait %.3f, lognormal %.4f (%.4f) mean wait %.3f' % (
                  k, 100.0 / k, n, cell, headroom(T19_LOAD, k, alpha), T19_BETA * (k * T19_LOAD) ** 0.5,
                  erlang_c(n, cell), exp['wait'], exp['se'], exp['mean_wait'], heavy['wait'], heavy['se'],
                  heavy['mean_wait']))
        h = heavy_tail(n, cell, T19_CUSTOMERS, T19_SEEDS)
        print('       lognormal over %d seeds: mean wait %.2f times exponential, single seeds %.2f to %.2f; share that '
              'waited %+.4f' % (h['seeds'], h['ratio'], h['low'], h['high'], h['rise']))


T22_CHAIN, T22_BUDGET, T22_REQUESTS = (4, 4, 4), 0.1, 20000
T22_FAILURE = (0.1, 0.5, 0.8, 0.9, 0.95, 0.99, 0.999, 1.0)
T22_CURVE = tuple(round(10 ** (-x / 8), 6) for x in range(0, 27))


def t22():
    """Nested retries (Part 4): three hops of four attempts each, as in the example of Google's SRE book; the exact
    attempts at the last hop per request against 20,000 seeded requests at each failure probability, with and without a
    retry budget of a tenth at every hop, and the exact curves over the success share for the chart."""
    print('T22 nested retries: hops of %s attempts, product %d; budget share %.1f per hop, bound %.3f; %d requests per '
          'row' % ('/'.join(map(str, T22_CHAIN)), math.prod(T22_CHAIN), T22_BUDGET, budget_bound(T22_BUDGET,
                                                                                            len(T22_CHAIN)),
                   T22_REQUESTS))
    for k, p in enumerate(T22_FAILURE):
        free = simulate_chain(p, list(T22_CHAIN), T22_REQUESTS, seed=k + 1)
        held = simulate_chain(p, list(T22_CHAIN), T22_REQUESTS, seed=k + 1, budget=T22_BUDGET)
        print('  p=%.3f: exact %.3f, one hop of %d %.3f; drawn %.3f (%.3f), success %.3f; with budget %.3f, success '
              '%.3f' % (p, expected_attempts(p, list(T22_CHAIN)), T22_CHAIN[0], expected_attempts(p, [T22_CHAIN[0]]),
                        free['mean'], free['se'], free['success'], held['mean'], held['success']))
    print('  curve, success share: %s' % ' '.join('%g' % v for v in T22_CURVE))
    print('  curve, nested: %s' % ' '.join('%.3f' % expected_attempts(1 - v, list(T22_CHAIN)) for v in T22_CURVE))
    print('  curve, one hop: %s' % ' '.join('%.3f' % expected_attempts(1 - v, [T22_CHAIN[0]]) for v in T22_CURVE))
