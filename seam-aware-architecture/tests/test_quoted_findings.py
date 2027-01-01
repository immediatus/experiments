"""Every number the series quotes from a scenario run is computed here from the frozen findings
(expected/findings.json) and must appear as written: in the post's passage with the anchor, in the row of
docs/CLAIMS.md that links to it, and in the version's design note. A finding refrozen after a model change fails
here until the text that quotes it is updated. The post check skips where no blog sits beside the checkout, as in
continuous integration and in a release archive.

Run: python3 -m unittest discover -s tests -p test_quoted_findings.py
"""
import json
import os
import re
import statistics
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
FROZEN = os.path.join(ROOT, 'expected', 'findings.json')
POLL = 600.0 * 1.1  # the longest poll interval a ruler draws: 10 minutes plus 10% (v4 design note)
WORDS = {2: 'two', 3: 'three', 6: 'six', 7: 'seven', 10: 'ten'}


def num(x: float) -> str:
    """A count or a median as the text writes it: thousands separated, a half kept, no trailing zero."""
    return '{:,}'.format(int(x)) if float(x).is_integer() else '{:,}'.format(x)


def pct(x: float) -> str:
    return '%d%%' % round(100 * x)


def tri(values: list) -> tuple:
    """The least, the median and the most."""
    return min(values), statistics.median(values), max(values)


def findings() -> dict:
    with open(FROZEN, encoding='utf-8') as f:
        frozen = json.load(f)
    return {name.split('_')[1]: values for name, values in frozen.items()}  # 'v6': {...}


def quotes(f: dict) -> list:
    """(anchor, document, text) for every quoted number: document is 'post', 'claims' or a design note's version."""
    out = []

    def add(anchor, where, *texts):
        out.extend((anchor, w, t) for w in where for t in texts)

    v1, v2, v3, v4, v5, v6 = (f['v%d' % k] for k in range(1, 7))

    # v1: pooling
    churn, reads = v1['churn'], v1['reads']
    assert reads['reads_ok_in_10_min'] == 0
    add('cairn-v1', ('post', 'claims'), 'all %s were killed within 30 minutes, %d kills in all'
        % (WORDS[churn['ingesters_oom_killed']], churn['oom_kills']))
    add('cairn-v1', ('post',), '%d reads failed and none succeeded' % reads['reads_failed_in_10_min'])
    add('cairn-v1', ('claims', 'v1'), '%d reads failed in ten minutes and none succeeded' % reads['reads_failed_in_10_min'])

    # v2: a bucket
    add('cairn-v2', ('post',), 'all %d in the hour' % v2['stale_index']['failed_queries'])
    add('cairn-v2', ('claims',), 'all %d queries' % v2['stale_index']['failed_queries'])
    short = v2['short_deletion_delay']
    by_seed = [short['failed_queries']] + short['ensemble_failed_queries_by_seed_2_to_7']
    failing = [(seed, n) for seed, n in enumerate(by_seed, 1) if n]
    assert [seed for seed, _ in failing] == [1, 5], failing
    add('cairn-v2', ('post',), '%s of %s seeds, one in the first and three in the fifth'
        % (WORDS[len(failing)], WORDS[len(by_seed)]))
    assert [n for _, n in failing] == [1, 3], failing
    add('cairn-v2', ('claims',), '%s of %s seeds, one query in the first and three in the fifth'
        % (WORDS[len(failing)], WORDS[len(by_seed)]))

    # v3: caches and a queue
    heavy = v3['heavy_tenant']
    # The summary stores the upper middle run; the text quotes the median over the seeds, as everywhere else.
    p99_v2, p99_v3 = heavy['summary']['v2']['dashboard_p99_s_max'], tri([r['dashboard_p99_s'] for r in heavy['v3']])[1]
    assert heavy['summary']['v2']['dashboard_p99_s_min'] == p99_v2
    add('cairn-v3', ('post',), 'from %.2f seconds in version 2 to a median of %.1f seconds over %d seeds'
        % (p99_v2, p99_v3, len(heavy['v3'])))
    add('cairn-v3', ('claims',), 'from %.2f seconds in v2 to a median of %.1f seconds over %d seeds'
        % (p99_v2, p99_v3, len(heavy['v3'])))
    add('cairn-v3', ('post', 'claims'), "callers' %d-second timeout" % heavy['caller_timeout_s'])
    low, high = tri([r['dashboard_p99_s'] for r in heavy['v3']])[::2]
    add('cairn-v3', ('v3',), 'p99 rose to %.1f to %.1f s (median %.1f s)' % (low, high, p99_v3))

    # v4: accretion
    delay = v4['rule_group_change_delay_s']['by_seed']
    assert max(delay['bucket, no cache']) <= POLL and max(delay['bucket, cache']) <= 2 * POLL
    add('cairn-v4', ('post', 'claims'), 'within one poll interval without the rule cache and within two with it')
    span = v4['rule_group_change_delay_s']['summary']
    for arm, label in (('bucket, no cache', 'Bucket, without the rule-storage cache:'), ('bucket, cache', 'Bucket, with it:'),
                       ('api, cache', 'API, with or without the cache:')):
        add('cairn-v4', ('v4',), '%s** %s to %s s, median %s s' % (label, num(span[arm]['min']), num(span[arm]['max']),
                                                                   num(span[arm]['median'])))
    runs = v4['first_group_through_the_api']['by_seed']
    stopped = [x for r in runs for x in r['stopped_s']]
    add('cairn-v4', ('post', 'claims'), 'stopped in %d of %d seeds for %s to %s seconds'
        % (sum(1 for r in runs if r['stopped_s']), len(runs), num(min(stopped)), num(max(stopped))))
    add('cairn-v4', ('v4',), 'It stopped for %s to %s s (median %s s)'
        % (num(min(stopped)), num(max(stopped)), num(statistics.median(stopped))))

    # v5: substrate and control
    rows = [r for r in v5['ring_growth']['by_run'] if r['active'] == 700]
    before, after = {r['allowed'] for r in rows if not r['grown']}, {r['allowed'] for r in rows if r['grown']}
    assert len(before) == len(after) == 1 and before.pop() == 2 * after.pop()
    add('cairn-v5', ('post',), "halved each ingester's share")
    add('cairn-v5', ('claims',), "halved each one's share")
    add('cairn-v5', ('v5',), 'held up to %s / %s / %s'
        % tuple(num(x) for x in tri([r['held'] for r in rows if r['grown'] and r['use'] == 0.7])))
    missing = [r['missing_of_active'] for r in rows if r['grown'] and r['use'] == 0.7]
    lo, mid, hi = tri(missing)
    add('cairn-v5', ('post',), '%s to %s of its current series could not be queried' % (pct(lo / 700), pct(hi / 700)))
    add('cairn-v5', ('claims',), '%s to %s of its series could not be queried' % (pct(lo / 700), pct(hi / 700)))
    add('cairn-v5', ('v5',), '%d / %d / %d of the tenant\'s 700 current series could not be queried, %s to %s'
        % (lo, mid, hi, pct(lo / 700), pct(hi / 700)))
    divided = [r for r in v5['divided_rate_limit']['by_seed'] if r['x'] == 1]  # the main arm; x = 10 is the check at 1/100
    assert len(divided) == 30
    joined, lost = tri([r['joined_40s'] for r in divided]), tri([r['lost_5_to_60s'] for r in divided])
    add('cairn-v5', ('post', 'claims'), '%.2f to %.2f times' % (joined[0], joined[2]),
        '%.2f to %.2f for about a minute' % (lost[0], lost[2]))
    add('cairn-v5', ('v5',), 'admitted %.2f / %.2f / %.2f times its rate' % joined,
        'admitted %.2f / %.2f / %.2f of its rate' % lost,
        'The full rate was back after %s / %s / %s s' % tuple(num(x) for x in tri([r['whole_again_s'] for r in divided])))

    spent = [r['lost_after'] for r in v5['retries_spend_the_rate']['by_run'] if (r['part'], r['x']) == (0.1, 1)]
    add('cairn-v5', ('v5',), '%s / %s / %s samples were lost' % tuple(num(x) for x in tri(spent)))

    # v5: the ring migration
    migration = v5['migration']['by_seed']
    steps = [s for r in migration for s in r['steps']]
    assert len(migration) == 10 and not any(s['dropped'] or s['reads_failed'] or s['mirror_errors'] for s in steps)
    differ = tri([max(s['primaries_differ_s'] for s in r['steps']) for r in migration])
    add('kv-measured', ('post',), 'None of %s runs dropped a sample or failed a read' % WORDS[len(migration)],
        'for %s to %s seconds, with a median of %s' % (num(differ[0]), num(differ[2]), num(differ[1])))
    add('kv-measured', ('claims',), 'disagreed for %s to %s seconds, median %s' % (num(differ[0]), num(differ[2]), num(differ[1])))
    add('kv-measured', ('v5',), 'the processes differed for %s / %s / %s s' % tuple(num(x) for x in differ))
    seen = tri([r['all_see_s'][1] for r in v5['shard_change']['by_run'] if r['arm'] == 'up'])
    add('kv-measured', ('v5',), 'The last process read the change %s / %s / %s s' % tuple(num(x) for x in seen))
    add('kv-measured', ('v5',), 'the processes differed for %s / %s / %s s' % tuple(num(x) for x in differ))

    # v5: a smaller shard
    shard = v5['shard_change']['by_run']
    down = [r for r in shard if r['arm'] == 'down']
    assert len({(r['queries_short'], r['queries'], r['short_from_h'], r['short_to_h']) for r in down}) == 1
    assert not any(r['queries_short'] or r['dropped'] for r in shard if r['arm'] != 'down')
    worst = tri([r['worst_missing'] for r in down])
    r = down[0]
    add('shuffle-measured', ('post', 'claims', 'v5'), '%d of %d queries came back short, from %.1f to %.1f'
        % (r['queries_short'], r['queries'], r['short_from_h'], r['short_to_h']))
    add('shuffle-measured', ('post',), 'the worst lacked %s to %s of the acknowledged samples' % (pct(worst[0]), pct(worst[2])))
    add('shuffle-measured', ('claims',), 'the worst lacking %s to %s of the acknowledged samples' % (pct(worst[0]), pct(worst[2])))
    add('shuffle-measured', ('v5',), 'the worst lacked %s / %s / %s of the acknowledged samples' % tuple(pct(x) for x in worst))

    # v6: the in-place ingest migration
    dual = v6['dual_write']['by_run']
    calm = [r for r in dual if not r['outage']]
    assert all(r['missing']['before_dual_write'] == r['acked_before_dual_write'] for r in dual)
    b = tri([r['missing']['before_dual_write'] for r in calm])
    add('ingest-measured', ('post',), 'in each of %s seeded runs: %s to %s samples, all that the run had acknowledged'
        % (WORDS[len(calm)], num(b[0]), num(b[2])))
    add('ingest-measured', ('claims',), '%s to %s per run, all that the run had acknowledged' % (num(b[0]), num(b[2])))
    add('ingest-measured', ('v6',), '%s / %s / %s, was missing' % tuple(num(x) for x in b))
    add('deadend-test-data', ('post',), 'hid all %s to %s samples acknowledged before the dual write'
        % (num(b[0]), num(b[2])))
    add('principle-cairn', ('post',), 'hid all %s to %s samples acknowledged before the dual write'
        % (num(b[0]), num(b[2])))
    hidden = tri([r['missing']['outage_window'] for r in dual if r['outage'] and r['ignore']])
    strict = [r for r in dual if r['outage'] and not r['ignore']]
    assert not any(r['missing']['outage_window'] for r in strict)
    retries, dropped = tri([r['retries'] for r in strict]), tri([r['dropped'] for r in strict])
    add('ingest-dual-write', ('post', 'claims'), '%s to %s samples were acknowledged' % (num(hidden[0]), num(hidden[2])),
        'retried %s to %s times' % (num(retries[0]), num(retries[2])))
    add('ingest-dual-write', ('post',), 'Up to %s samples were dropped on a 429' % num(dropped[2]))
    add('ingest-dual-write', ('claims',), 'up to %s samples were dropped on a 429' % num(dropped[2]))
    add('ingest-dual-write', ('v6',), '%s / %s / %s samples were acknowledged' % tuple(num(x) for x in hidden),
        'The writers retried %s / %s / %s times' % tuple(num(x) for x in retries),
        '%s / %s / %s samples were dropped on a 429' % tuple(num(x) for x in dropped))

    # v6: the compactor handover
    handover = v6['handover']['by_run']
    short_gap, long_gap = [r for r in handover if r['gap_s'] == 900], [r for r in handover if r['gap_s'] == 4500]
    assert not any(r['failed'] for r in short_gap)
    failed = tri([r['failed'] for r in long_gap])
    first = tri([r['first_failure_after_s'] for r in long_gap])
    ages = [a for r in long_gap for a in r['index_ages_at_stop_s']]
    last = [r['last_failure_after_s'] - r['gap_s'] for r in long_gap]
    add('handover-measured', ('post',), 'a compactor gone for 15 minutes failed nothing',
        '%s to %s probes failed in each of %s seeded runs' % (num(failed[0]), num(failed[2]), WORDS[len(long_gap)]),
        'Failures went on for %s to %s seconds after the new compactor started' % (num(min(last)), num(max(last))))
    add('handover-measured', ('post', 'claims'), '%s to %s seconds after' % (num(first[0]), num(first[2])),
        '%s to %s seconds old' % (num(min(ages)), num(max(ages))))
    add('handover-measured', ('claims',), '%s to %s probes failed per run' % (num(failed[0]), num(failed[2])))
    add('handover-measured', ('v6',), '75 minutes: %s / %s / %s probes failed' % tuple(num(x) for x in failed),
        'The first failed %s to %s s after the compactor left' % (num(first[0]), num(first[2])),
        '%s to %s s old as the compactor left' % (num(min(ages)), num(max(ages))),
        'The last failed %s to %s s after the new compactor started' % (num(min(last)), num(max(last))))

    # v6: the conditions the log added
    strong = v6['strong_reads_without_offsets']['by_run']
    loose, joined_runs = [r for r in strong if not r['joined']], [r for r in strong if r['joined']]
    assert not any(r['failures'] for r in strong)
    chain_l, chain_j = tri([r['chain_group_s']['median'] for r in loose]), tri([r['chain_group_s']['median'] for r in joined_runs])
    restart = [r for r in v6['catch_up']['by_run'] if r['outage_s'] == 0.0]
    grown = [r for r in v6['partition_growth']['by_run'] if r['grown'] and r['use'] == 0.7]
    assert not any(r['writer_dropped'] for r in v6['partition_growth']['by_run'])
    refused = tri([r['refused_after_rollout'] for r in grown])
    brokers = v6['brokers_lost']['by_run']
    lost_b = [r['marks']['back +300 s']['dropped_samples'] for r in brokers]
    held = [r['marks']['kafka-1 +300 s']['pending'] for r in brokers]
    share = sorted(d / h for d, h in zip(lost_b, held))
    assert round(statistics.median(held), -3) == 32000
    add('decouple-conditions', ('post',),
        'with its ranges over %s seeds, or %s for the restart and the added partition'
        % (WORDS[len(loose)], WORDS[len({r['seed'] for r in restart} | {r['seed'] for r in grown})]),
        'took %.2f to %.2f seconds against %.2f to %.2f with frontends that join' % (chain_l[0], chain_l[2], chain_j[0], chain_j[2]),
        'no request failed in either arm',
        'queriers sent %d to %d queries' % (min(r['queries_before_catch_up'] for r in restart),
                                           max(r['queries_before_catch_up'] for r in restart)),
        'refused %s to %s samples of series new to them, and the writers dropped none' % (num(refused[0]), num(refused[2])),
        'the writers held about 32,000 samples', 'refused %s to %s of it' % (pct(share[0]), pct(share[-1])))
    add('decouple-conditions', ('v6',),
        'The chained group took %.2f / %.2f / %.2f s against %.2f / %.2f / %.2f s' % (chain_l + chain_j),
        '(%.2f / %.2f / %.2f s, the median of each run)' % tri([r['frontend_wait_s']['median'] for r in strong]),
        'offset: %.2f / %.2f / %.2f s, at most %.2f s' % (tri([r['ingester_wait_s']['median'] for r in loose])
                                                         + (max(r['ingester_wait_s']['max'] for r in loose),)),
        'the restarting ingester %d to %d of the probe\'s queries' % (min(r['queries_before_catch_up'] for r in restart),
                                                                   max(r['queries_before_catch_up'] for r in restart)),
        'refused %s / %s / %s samples of series new to them' % tuple(num(x) for x in refused),
        'The writers held %s / %s / %s samples' % tuple(num(x) for x in tri(held)),
        '%s / %s / %s samples, %s to %s of the backlog' % (tuple(num(x) for x in tri(lost_b)) + (pct(share[0]), pct(share[-1]))))
    return out


def passage(text: str, anchor: str) -> str | None:
    """The paragraph of a post that opens with the layer `anchor`, with the list that follows it."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if 'id="%s")' % anchor in line:
            j = i + 1
            while j < len(lines) and (lines[j].startswith('- ') or (lines[j] == '' and j + 1 < len(lines)
                                                                     and lines[j + 1].startswith('- ') and j == i + 1)):
                j += 1
            return '\n'.join(lines[i:j])
    return None


def claims_row(text: str, anchor: str) -> str | None:
    rows = [line for line in text.splitlines() if line.startswith('|') and '#%s)' % anchor in line]
    return rows[0] if len(rows) == 1 else None


def blog() -> str | None:
    """The blog's content/blog beside this checkout, or None."""
    path = os.path.abspath(ROOT)
    while os.path.dirname(path) != path:
        path = os.path.dirname(path)
        if os.path.isdir(os.path.join(path, 'content', 'blog')):
            return os.path.join(path, 'content', 'blog')
    return None


def read(path: str) -> str:
    with open(path, encoding='utf-8') as f:
        return f.read()


class QuotedFindings(unittest.TestCase):

    def setUp(self):
        self.quotes = quotes(findings())

    def test_the_claims_quote_the_frozen_findings(self):
        claims = read(os.path.join(ROOT, 'docs', 'CLAIMS.md'))
        for anchor, where, text in self.quotes:
            if where == 'claims':
                with self.subTest(anchor=anchor, text=text):
                    row = claims_row(claims, anchor)
                    self.assertIsNotNone(row, 'no single claims row links #%s' % anchor)
                    self.assertIn(text, re.sub(r'\s+', ' ', row))

    def test_the_design_notes_quote_the_frozen_findings(self):
        for anchor, where, text in self.quotes:
            if where.startswith('v'):
                with self.subTest(note=where, text=text):
                    self.assertIn(text, re.sub(r'\s+', ' ', read(os.path.join(ROOT, 'docs', '%s-design-note.md' % where))))

    def test_the_posts_quote_the_frozen_findings(self):
        content = blog()
        if content is None:
            self.skipTest('no blog beside this checkout')
        mark = '/tree/main/%s"' % os.path.basename(os.path.abspath(ROOT))
        posts = [read(os.path.join(content, d, 'index.md')) for d in sorted(os.listdir(content))
                 if os.path.isfile(os.path.join(content, d, 'index.md'))]
        posts = [p for p in posts if mark in p]
        for anchor, where, text in self.quotes:
            if where == 'post':
                with self.subTest(anchor=anchor, text=text):
                    found = [passage(p, anchor) for p in posts if passage(p, anchor)]
                    self.assertEqual(len(found), 1, 'the passage #%s is in %d posts' % (anchor, len(found)))
                    self.assertIn(text, re.sub(r'\{%[^%]*%\}', '', found[0]))

    def test_a_moved_finding_fails_its_quote(self):
        f = findings()
        f['v6']['handover']['by_run'][1]['failed'] += 1
        moved = {(a, w, t) for a, w, t in quotes(f)} - set(self.quotes)
        self.assertTrue(any(a == 'handover-measured' and w == 'post' for a, w, _ in moved))


if __name__ == '__main__':
    unittest.main()
