"""The tenants' side: series identity and the writers that push them.

- A series' token is Mimir's `ShardByAllLabelAdapters`: 32-bit FNV-1 (multiply, then xor) over the
  tenant ID, then each label name and value in order, with no separators.
- Tenant sizes are heavy-tailed (a stated parameter: no public tenant-size distribution exists).
- A writer is one Prometheus remote-write shard as the vendored Prometheus configures it: a target
  scraped every interval at a fixed offset; samples batched up to 2,000 per request, a partial batch sent
  at the 5 s deadline; a 5xx or network error retried forever with backoff 30 ms doubling to 5 s and no
  jitter; a 4xx (429 included, since `retry_on_http_429` defaults to false) drops the batch.

Run: python3 -m unittest discover -s tests -p test_workload.py
"""
import random
import unittest

import model_path  # noqa: F401
from cairn.rt.sim import World
from cairn.series import HttpError, series_token
from cairn.workload import Tenant, Writer, tenants


class Token(unittest.TestCase):
    def test_series_token_matches_mimir_fnv1(self):
        # FNV-1 32 test vectors: '' -> 0x811c9dc5, 'a' -> 0x050c5d7e, 'foobar' -> 0x31f0b262.
        self.assertEqual(series_token('', []), 0x811c9dc5)
        self.assertEqual(series_token('a', []), 0x050c5d7e)
        self.assertEqual(series_token('foo', [('ba', 'r')]), 0x31f0b262)
        self.assertEqual(series_token('fo', [('o', ''), ('bar', '')]), 0x31f0b262)  # no separators

    def test_label_order_changes_the_token(self):
        a = series_token('t', [('a', '1'), ('b', '2')])
        b = series_token('t', [('b', '2'), ('a', '1')])
        self.assertNotEqual(a, b)


class Tenants(unittest.TestCase):
    def test_tenant_sizes_are_heavy_tailed_and_sum_to_the_total(self):
        ts = tenants(random.Random(3), 1000, 10_000_000, alpha=1.2)
        sizes = sorted((t.active_series for t in ts), reverse=True)
        self.assertEqual(len(ts), 1000)
        self.assertEqual(sum(sizes), 10_000_000)  # integer sum
        self.assertGreaterEqual(min(sizes), 1)
        top = sum(sizes[:10])  # integer sum
        self.assertGreater(top, 0.2 * 10_000_000)  # the top 1% hold a large share
        self.assertLess(sizes[500], 10_000_000 / 1000)  # the median tenant is below the mean

    def test_the_same_seed_gives_the_same_tenants(self):
        a = tenants(random.Random(5), 50, 100_000, alpha=1.2)
        b = tenants(random.Random(5), 50, 100_000, alpha=1.2)
        self.assertEqual(a, b)


class Sink:
    """A distributor stand-in that records pushes and answers from a script."""

    def __init__(self, rt, answers=None):
        self.rt, self.got, self.answers = rt, [], list(answers or [])
        rt.serve('push', self.push)

    async def push(self, src, req):
        self.got.append((self.rt.monotonic(), req))
        if self.answers:
            code = self.answers.pop(0)
            if code:
                raise HttpError(int(code))
        return {}


class Env:
    def __init__(self, tenant, answers=None, seed=1, **kw):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        self.sink = Sink(self.w.node('dist'), answers)
        self.writer = Writer(self.w.node('writer'), ['dist'], tenant, **kw)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def samples(self):
        return [sum(s['n'] for s in req['series']) for _, req in self.sink.got]  # integer sum


class WriterTest(unittest.TestCase):
    def test_a_writer_pushes_each_series_once_per_interval_at_a_fixed_offset(self):
        e = Env(Tenant('t1', active_series=100, churn_per_h=0.0), stripes=10)
        e.run(80)
        times = [t for t, _ in e.sink.got][:4]
        self.assertEqual(len(times), 4)
        gaps = [round(b - a, 1) for a, b in zip(times, times[1:])]
        self.assertEqual(gaps, [15.0, 15.0, 15.0])  # plus a round trip per send
        stamps = [req['series'][0]['t'] for _, req in e.sink.got[:4]]
        self.assertEqual([b - a for a, b in zip(stamps, stamps[1:])], [15000, 15000, 15000])
        self.assertEqual(e.samples()[:4], [100] * 4)
        for _, req in e.sink.got:
            self.assertEqual(req['tenant'], 't1')
            self.assertEqual(len({tuple(map(tuple, s['labels'])) for s in req['series']}), 10)

    def test_offsets_differ_between_writers(self):
        firsts = set()
        for seed in range(4):
            e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), seed=seed, stripes=1)
            e.run(21)
            firsts.add(e.sink.got[0][1]['series'][0]['t'])
        self.assertGreater(len(firsts), 1)

    def test_batches_hold_at_most_two_thousand_samples_and_the_rest_waits_for_the_deadline(self):
        e = Env(Tenant('t1', active_series=5000, churn_per_h=0.0), stripes=10)
        e.run(21)  # first scrape inside [0, 15); the deadline fires within 5 s of the last send
        sizes = e.samples()[:3]
        self.assertEqual(sizes, [2000, 2000, 1000])
        t = [t for t, _ in e.sink.got[:3]]
        self.assertAlmostEqual(t[1] - t[0], 0.0, delta=0.01)
        self.assertAlmostEqual(t[2] - t[0], 5.0, delta=0.01)

    def test_a_server_error_is_retried_with_doubling_backoff_and_no_jitter(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), answers=['500', '503', '500', None], stripes=1)
        e.run(21)
        t = [t for t, _ in e.sink.got]
        gaps = [round(b - a, 2) for a, b in zip(t, t[1:])]
        self.assertEqual(gaps, [0.03, 0.06, 0.12])  # plus 2 ms round trip each, rounded away
        self.assertEqual(e.writer.stats['retries'], 3)

    def test_a_network_error_is_retried_not_dropped(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), stripes=1, remote_timeout=1.0)
        e.w.net.partition([{'writer'}, {'dist'}])
        e.run(25)
        self.assertEqual(e.sink.got, [])
        e.w.net.heal()
        e.run(40)
        self.assertEqual(e.writer.stats['dropped_samples'], 0)
        self.assertGreater(e.writer.stats['retries'], 0)
        self.assertEqual(e.sink.got[0][1]['series'][0]['t'], min(req['series'][0]['t'] for _, req in e.sink.got))

    def test_after_a_cut_heals_the_writer_delivers_within_twenty_seconds(self):
        """Source: remote write is HTTP/1.1 and Go's Transport closes a connection whose request times
        out, so each 30 s attempt dials afresh: SYNs at 0, 1, 3, 7 and 15 s, and the next attempt within
        5 s. On one long-lived connection the backed-off retransmission timer held the first delivery
        89 s past the heal (M6 trace)."""
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), stripes=1)
        e.w.net.partition([{'writer'}, {'dist'}])
        e.w.run(until=480.0)
        e.w.net.heal()
        healed = e.w.now()
        e.run(600.0)
        first = min(t for t, _ in e.sink.got if t > healed)
        self.assertLessEqual(first - healed, 20.0)

    def test_a_writer_keeps_its_connection_between_sends(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), stripes=1)
        e.run(120.0)
        self.assertEqual(e.writer.pool.stats['dials'], 1)
        self.assertEqual(len(e.sink.got), 8)  # one partial batch per 15 s scrape
        self.assertEqual(e.writer.pool.stats['reuses'], len(e.sink.got) - 1)

    def test_a_new_connection_picks_its_distributor_and_keeps_it(self):
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        sinks = {n: Sink(w.node(n)) for n in ('d1', 'd2', 'd3')}
        writer = Writer(w.node('writer'), list(sinks), Tenant('t1', active_series=10), stripes=1)
        w.run(until=60.0)
        self.assertEqual(sum(1 for s in sinks.values() if s.got), 1)  # one connection, one distributor
        self.assertEqual(writer.pool.stats['dials'], 1)

    def test_backoff_is_capped_at_five_seconds(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), answers=['500'] * 12, stripes=1)
        e.run(40)
        t = [t for t, _ in e.sink.got]
        gaps = [round(b - a, 2) for a, b in zip(t, t[1:])]
        self.assertEqual(gaps[7:11], [3.84, 5.0, 5.0, 5.0])

    def test_a_rate_limit_drops_the_batch(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), answers=['429'], stripes=1)
        e.run(51)
        t = [t for t, _ in e.sink.got]
        self.assertGreaterEqual(len(t), 2)
        self.assertGreater(min(b - a for a, b in zip(t, t[1:])), 14.0)  # the next scrape, not a retry
        self.assertEqual(e.writer.stats['dropped_samples'], 10)
        self.assertEqual(e.writer.stats['retries'], 0)

    def test_a_retried_batch_holds_later_scrapes_back_in_order(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), answers=['500'] * 8, stripes=1)
        e.run(61)
        ts = [req['series'][0]['t'] for _, req in e.sink.got]
        self.assertEqual(ts, sorted(ts))  # one shard: sends stay in scrape order
        self.assertEqual(len(set(ts[:9])), 1)  # eight failures and the success all carry the first scrape
        self.assertGreater(ts[9], ts[0])

    def test_churn_replaces_series_at_the_stated_rate(self):
        e = Env(Tenant('t1', active_series=1000, churn_per_h=2.0), stripes=200)
        e.run(3600)
        # Two replacements per stripe per hour on average over 200 stripes: 400 expected.
        self.assertGreater(e.writer.stats['churned'], 330)
        self.assertLess(e.writer.stats['churned'], 470)
        labels = {tuple(map(tuple, s['labels'])) for _, req in e.sink.got for s in req['series']}
        self.assertGreater(len(labels), 200 + 330)

    def test_a_rollout_replaces_the_given_fraction_at_once(self):
        e = Env(Tenant('t1', active_series=100, churn_per_h=0.0), stripes=10)
        e.run(21)
        before = {tuple(map(tuple, s['labels'])) for s in e.sink.got[-1][1]['series']}
        e.writer.rollout(0.5)
        e.run(36)
        after = {tuple(map(tuple, s['labels'])) for s in e.sink.got[-1][1]['series']}
        self.assertEqual(len(before & after), 5)


    def sixteenths(self, tokens):
        counts = [0] * 16
        for t in tokens:
            counts[t >> 28] += 1
        return counts

    def test_stripes_spread_over_the_ring_as_real_targets_do(self):
        # FNV-1 xors the last byte in last: labels that differ only at their end land side by side on the
        # ring. Real series differ in a label in the middle (`instance`), with constant labels after it.
        e = Env(Tenant('t1', active_series=1000, churn_per_h=0.0), stripes=1000)
        counts = self.sixteenths(series_token('t1', e.writer.labels(i)) for i in range(1000))
        self.assertGreater(min(counts), 1000 / 16 * 0.6)
        self.assertLess(max(counts), 1000 / 16 * 1.4)
        self.assertEqual([name for name, _ in e.writer.labels(0)], ['__name__', 'instance', 'pod'])
        e.run(1)  # the writer's first steps run: a world is never left with tasks it never started

    def test_a_replaced_stripe_lands_elsewhere_on_the_ring(self):
        e = Env(Tenant('t1', active_series=1000, churn_per_h=0.0), stripes=1000)
        before = [series_token('t1', e.writer.labels(i)) for i in range(1000)]
        e.writer.rollout(1.0)
        after = [series_token('t1', e.writer.labels(i)) for i in range(1000)]
        moved = [abs(a - b) for a, b in zip(before, after)]
        self.assertGreater(sorted(moved)[500], 2 ** 28)  # the median replacement moves a sixteenth or more
        e.run(1)  # the writer's first steps run: a world is never left with tasks it never started

    def test_pod_names_look_like_kubernetes_pod_names(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), stripes=10)
        names = [dict(e.writer.labels(i))['pod'] for i in range(10)]
        for name in names:
            prefix, suffix = name.rsplit('-', 1)
            self.assertEqual(prefix, 'tally')
            self.assertEqual(len(suffix), 5)
            self.assertTrue(set(suffix) <= set('bcdfghjklmnpqrstvwxz2456789'))
        self.assertEqual(len(set(names)), 10)
        e.run(1)  # the writer's first steps run: a world is never left with tasks it never started

    def test_a_writer_can_record_what_was_acknowledged(self):
        e = Env(Tenant('t1', active_series=10, churn_per_h=0.0), answers=['500', None, '429'], stripes=2, record_acks=True)
        e.run(60)
        acked = sum(n * len(ts) for n, ts in e.writer.acked.values())  # integer sum
        self.assertEqual(acked, e.writer.stats['sent_samples'])
        self.assertGreater(e.writer.stats['dropped_samples'], 0)
        for key, (n, ts) in e.writer.acked.items():
            self.assertEqual(ts, sorted(set(ts)))  # the retried batch is recorded once
        plain = Env(Tenant('t1', active_series=10), stripes=2)
        plain.run(1)
        self.assertEqual(plain.writer.acked, None)

if __name__ == '__main__':
    unittest.main()
