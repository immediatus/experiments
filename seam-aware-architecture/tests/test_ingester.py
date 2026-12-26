"""The ingester's write path: in-memory heads, the write-ahead log and the push checks.

Read from Mimir 3.2.7 (`pkg/ingester/ingester.go`, `user_tsdb.go`, `errors.go`, `pkg/distributor/errors.go`)
and the Prometheus TSDB it vendors (`tsdb/head_append.go`, `tsdb/wlog/wlog.go`, `tsdb/record/record.go`):
- a push is written to the WAL before it is acknowledged; each WAL `Log` call ends with the bytes handed
  to the OS, and a segment is fsynced only when the next one is cut, in the background;
- a sample older than `max(min valid time, head max time - block range / 2)` is too old; one older than
  its series' last sample is out of order; both are soft errors: the rest of the request is appended and
  the push answers 400;
- a new series past the tenant's series limit is a soft error too (tenant limit, 400);
- past the in-flight push limit, or while the ingester is starting, a push is refused with 503;
- in-memory series cost memory (Mimir's capacity planning: 2.5 GB per 300,000 series, read as the heap
  goal of a Go runtime at GOGC 100) and CPU (1 core per 300,000 series at a 15 s scrape);
- a restarted ingester replays its WAL before it accepts pushes.

Run: python3 -m unittest discover -s tests -p test_ingester.py
"""
import json
import unittest

import model_path  # noqa: F401
from tally import blockfmt
from tally.components.ingester import Ingester, samples_record_bytes
from tally.media.bucket import BucketServer
from tally.media.kv import ConsensusClient, ConsensusServer
from tally.media.overrides import ConfigMap, Overrides, RuntimeConfig
from tally.media.ring import ACTIVE, LEAVING, PENDING, WRITE, ClassicLifecycler, Ring, RingClient
from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable
from tally.rt.sim import World
from tally.series import http_status

H = 3600 * 1000  # one hour in milliseconds


def entry(i, n=1, t=0, pod=0):
    return {'labels': [['__name__', 'm'], ['pod', 'p%d' % pod], ['stripe', str(i)]], 'n': n, 't': t}


class Env:
    def __init__(self, seed=1, cores=None, memory=None, posix=False, bucket=False, put_time=0.0, ring=False, **params):
        self.w = World(seed=seed)
        if posix:
            self.w.writeback(None)  # the worst a crash may leave under POSIX
        else:
            self.w.writeback(phase=0.0)  # Linux and ext4 defaults, flusher and journal on whole 5 s ticks
        self.w.net.latency(lambda rng, src, dst: 0.001)
        self.params = params
        if cores is not None:
            self.w.configure_cpu('ing', cores)
        if memory is not None:
            self.w.configure_memory('ing', **memory)
        if bucket:
            self.s3 = BucketServer(self.w.node('s3'), service_time=lambda rng, op, size: put_time if op == 'put' else 0.0)
            params = dict(params, bucket='s3')
            self.params = params
        if ring:
            ConsensusServer(self.w.node('consul'))
            self.w.run(until=12.0)  # Consul has elected itself
            self.kv_rt = self.w.node('viewer')
            self.viewer = RingClient(self.kv_rt, ConsensusClient(self.kv_rt, 'consul'), 'collectors/ring')
            params = dict(params, kv='consul')
            self.params = params
        self.ing = Ingester(self.w.node('ing'), **params)
        self.client = self.w.node('client')
        self.answers = []

    def push(self, tenant, series, at=None):
        async def go():
            try:
                await self.client.rpc('ing', 'ingester_push', {'tenant': tenant, 'series': series}, 30.0)
                self.answers.append(200)
            except RpcError as e:
                self.answers.append(http_status(e))
            except (RpcTimeout, RpcUnavailable):
                self.answers.append('down')
        if at is None:
            self.client.spawn(go(), 'push')
        else:
            async def later():
                await self.client.sleep(at - self.client.monotonic())
                await go()
            self.client.spawn(later(), 'push')

    def now_ms(self):
        return int(self.client.wall() * 1000)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def restart(self):
        holder = {}

        async def main(rt):
            holder['ing'] = Ingester(rt, **self.params)
        self.w.restart('ing', main)
        self.w.run(until=self.w.now() + 0.001)
        self.ing = holder['ing']


class WalTest(unittest.TestCase):
    def test_push_appends_to_the_wal_before_acknowledging(self):
        e = Env()
        e.run(1)
        e.push('t1', [entry(0, t=e.now_ms())])
        e.run(2)
        self.assertEqual(e.answers, [200])
        wal = b''.join(e.w.disks['ing'].read(p) for p in e.w.disks['ing'].list('wal/t1/'))
        self.assertIn(b'"stripe"', wal)

    def test_a_process_crash_keeps_every_acknowledged_sample(self):
        e = Env()
        e.run(1)
        for k in range(20):
            e.push('t1', [entry(i, n=3, t=e.now_ms() + 15000 * k) for i in range(5)], at=1 + k)
        e.run(30)
        self.assertEqual(e.answers, [200] * 20)
        self.assertEqual(e.ing.head('t1')['samples'], 20 * 15)
        e.w.crash('ing')
        e.restart()
        e.run(60)
        self.assertEqual(e.ing.head('t1'), {'series': 15, 'samples': 300, 'min_t': e.ing.head('t1')['min_t'],
                                            'max_t': e.ing.head('t1')['min_t'] + 19 * 15000})

    def test_a_host_crash_loses_the_wal_writes_younger_than_the_writeback_window(self):
        e = Env()
        e.run(1)
        for k in range(40):
            e.push('t1', [entry(0, t=e.now_ms() + 15000 * k)], at=1 + k)
        e.run(45)
        self.assertEqual(e.answers, [200] * 40)
        e.w.crash('ing', host=True)  # last flush and commit at 45 s: pages first dirtied by 15 s are out
        e.restart()
        e.run(60)
        got = e.ing.head('t1')['samples']
        self.assertGreaterEqual(got, 15)  # every push up to 15 s
        self.assertLessEqual(got, 40 - 5)  # nothing pushed in the last half minute or so

    def test_a_host_crash_keeps_exactly_the_segments_cut_before_it(self):
        e = Env(wal_segment_size=600)
        e.run(1)
        for k in range(40):
            e.push('t1', [entry(i, t=e.now_ms() + 15000 * k) for i in range(4)], at=1 + 0.5 * k)
        e.run(25)  # within the writeback window: only fsync made anything durable
        self.assertEqual(e.answers, [200] * 40)
        per_segment = e.ing.wal_samples('t1')
        self.assertGreater(len(per_segment), 2)
        e.w.crash('ing', host=True)
        e.restart()
        e.run(60)
        # integer sum: every segment but the open one was synced when the next was cut
        self.assertEqual(e.ing.head('t1')['samples'], sum(per_segment[:-1]))

    def test_a_segment_is_cut_when_the_next_record_would_overflow_it(self):
        e = Env(wal_segment_size=300)
        e.run(1)
        for k in range(10):
            e.push('t1', [entry(i, t=e.now_ms() + 15000 * k) for i in range(4)], at=1 + k)
        e.run(30)
        sizes = e.ing.wal_logical_sizes('t1')
        self.assertTrue(all(s <= 300 for s in sizes))
        self.assertTrue(all(a + 64 > 300 for a in sizes[:-1]))  # each cut came when the next push did not fit
        self.assertGreater(len(sizes), 1)
        # a sample record: 1 type byte, the base ref and time (8 bytes each), then per sample a zigzag
        # varint of the ref delta, one of the time delta, and the 8-byte value
        self.assertEqual(samples_record_bytes([(0, 4, 0)]), 1 + 16 + 4 * (1 + 1 + 8))
        self.assertEqual(samples_record_bytes([(0, 100, 0)]), 1 + 16 + 64 * 10 + 36 * 11)
        self.assertEqual(samples_record_bytes([(0, 1, 0), (1, 1, 200)]), 1 + 16 + 10 + (1 + 2 + 8))

    def test_a_restarted_ingester_writes_a_new_segment(self):
        e = Env()
        e.run(1)
        e.push('t1', [entry(0, t=e.now_ms())])
        e.run(2)
        e.w.crash('ing')
        e.restart()
        e.run(3)
        e.push('t1', [entry(0, t=e.now_ms())])
        e.run(4)
        self.assertEqual(e.w.disks['ing'].list('wal/t1/'), ['wal/t1/00000000', 'wal/t1/00000001'])

    def test_replay_cuts_a_torn_tail_so_later_writes_survive_the_next_restart(self):
        torn = 0
        for seed in range(10):
            e = Env(seed=seed, posix=True)
            e.w.run(until=1)
            for k in range(5):
                e.push('t1', [entry(i, t=e.now_ms() + 15000 * k) for i in range(3)], at=1 + k)
            e.w.run(until=7)
            e.w.disks['ing'].fsync_dir()  # names durable, contents not: the tail may tear
            e.w.crash('ing', host=True)
            e.restart()
            e.w.run(until=10)
            torn += e.ing.stats['torn_bytes']
            before = (e.ing.head('t1') or {'samples': 0})['samples']
            e.push('t1', [entry(9, t=e.now_ms() + 15000 * 9)])
            e.w.run(until=12)
            e.w.crash('ing')
            e.restart()
            e.w.run(until=15)
            self.assertEqual(e.ing.head('t1')['samples'], before + 1, seed)
        self.assertGreater(torn, 0)


class PushChecks(unittest.TestCase):
    def test_samples_outside_the_appendable_window_are_rejected_and_the_rest_appended(self):
        e = Env()
        e.run(1)
        t = e.now_ms()
        e.push('t1', [entry(0, t=t + 2 * H)])
        e.run(2)
        e.push('t1', [entry(0, t=t + 2 * H + 15000), entry(1, t=t + H - 1), entry(2, t=t + H + 1)])
        e.run(3)
        self.assertEqual(e.answers, [200, 400])
        self.assertEqual(e.ing.head('t1')['samples'], 3)
        self.assertEqual(e.ing.discarded('t1'), {'sample-timestamp-too-old': 1})

    def test_an_out_of_order_sample_is_rejected(self):
        e = Env()
        e.run(1)
        t = e.now_ms()
        e.push('t1', [entry(0, t=t)])
        e.run(2)
        e.push('t1', [entry(0, t=t - 1000)])
        e.run(3)
        self.assertEqual(e.answers, [200, 400])
        self.assertEqual(e.ing.discarded('t1'), {'sample-out-of-order': 1})

    def test_a_repeated_timestamp_is_ignored(self):
        e = Env()
        e.run(1)
        t = e.now_ms()
        e.push('t1', [entry(0, t=t)])
        e.run(2)
        e.push('t1', [entry(0, t=t)])
        e.run(3)
        self.assertEqual(e.answers, [200, 200])
        self.assertEqual(e.ing.head('t1')['samples'], 1)

    def test_the_per_tenant_series_limit_rejects_new_series_only(self):
        e = Env(max_series_per_user=10)
        e.run(1)
        t = e.now_ms()
        e.push('t1', [entry(0, n=6, t=t), entry(1, n=4, t=t)])
        e.run(2)
        e.push('t1', [entry(0, n=6, t=t + 15000), entry(2, n=1, t=t + 15000)])
        e.run(3)
        e.push('t2', [entry(2, n=1, t=t)])
        e.run(4)
        self.assertEqual(e.answers, [200, 400, 200])
        self.assertEqual(e.ing.head('t1')['series'], 10)
        self.assertEqual(e.ing.head('t1')['samples'], 16)
        self.assertEqual(e.ing.discarded('t1'), {'per_user_series_limit': 1})

    def test_inflight_push_limit_refuses_with_a_retryable_error(self):
        e = Env(cores=1, max_inflight_push_requests=1)
        e.run(1)
        t = e.now_ms()
        e.push('t1', [entry(0, n=20000, t=t)])
        e.push('t1', [entry(1, n=1, t=t)], at=1.1)
        e.run(5)
        self.assertEqual(sorted(e.answers), [200, 503])

    def test_a_push_costs_cpu_in_proportion_to_its_samples(self):
        e = Env(cores=1)
        e.run(1)
        e.push('t1', [entry(0, n=20000, t=e.now_ms())])
        e.run(1.5)
        self.assertEqual(e.answers, [])  # 20,000 samples are one core-second at 300,000 series per 15 s
        e.run(2.1)
        self.assertEqual(e.answers, [200])

    def test_pushes_are_refused_while_the_wal_replays(self):
        e = Env(cores=1)
        e.run(1)
        for k in range(10):
            e.push('t1', [entry(0, n=100000, t=e.now_ms() + 15000 * k)], at=1 + 6 * k)
        e.run(70)
        self.assertEqual(e.answers, [200] * 10)
        e.w.crash('ing')
        e.restart()
        e.push('t1', [entry(0, n=1, t=e.now_ms() + 15000 * 10)])
        e.run(e.w.now() + 0.5)
        self.assertEqual(e.answers[-1], 503)
        e.run(e.w.now() + 120)
        self.assertEqual(e.ing.head('t1')['samples'], 1_000_000)


class MemoryTest(unittest.TestCase):
    def test_head_memory_grows_with_series(self):
        e = Env(memory={'limit': None})
        e.run(1)
        e.push('t1', [entry(i, n=30000, t=e.now_ms()) for i in range(10)])
        e.run(5)
        live = e.w.memory_stats('ing')['live']
        self.assertAlmostEqual(live / 300000, 2.5e9 / 300000 / 2, delta=1.0)

    def test_series_past_the_memory_limit_get_the_process_killed(self):
        e = Env(memory={'limit': 3e9})
        e.run(1)
        for k in range(8):
            e.push('t1', [entry(i, n=10000, pod=k, t=e.now_ms() + 15000 * k) for i in range(10)], at=1 + 15 * k)
        e.run(130)
        self.assertEqual([n for _, n in e.w.ooms], ['ing'])
        self.assertFalse(e.w.nodes['ing'].alive)


    def test_pushes_make_garbage_so_the_heap_peaks_at_the_gc_goal(self):
        # Mimir's capacity planning (2.5 GB per 300,000 series) is the heap a Go runtime at GOGC 100 reaches
        # when the live series are half of it: the push path's garbage fills the heap to the goal
        e = Env(memory={'limit': None})
        e.run(1)
        e.push('t1', [entry(i, n=30000, t=e.now_ms()) for i in range(10)], at=1)
        for k in range(1, 80):  # 77 MB of garbage a push (256 bytes a sample): the goal is 16 pushes away
            e.push('t1', [entry(i, n=30000, t=e.now_ms() + 15000 * k) for i in range(10)], at=1 + 15 * k)
        peak = 0.0
        for k in range(2400):
            e.run(0.5 * k + 0.5)
            peak = max(peak, e.w.memory_stats('ing')['heap'])
        self.assertGreater(len(e.w.memory_stats('ing')['cycles']), 3)
        self.assertAlmostEqual(peak / 2.5e9, 1.0, delta=0.1)

class CompactionTest(unittest.TestCase):
    """Head compaction, the WAL checkpoint, shipping and local retention.

    - every minute (`-blocks-storage.tsdb.head-compaction-interval`), first after a random part of half a
      minute (one zone), each tenant's head is compacted: while it spans more than 1.5 block ranges, its
      oldest 2 h range is cut into a block (Prometheus `Head.compactable` with timely compaction off); a
      head idle for an hour (plus up to 25% jitter, drawn once) is cut whole;
    - after a cut the WAL is checkpointed: the oldest two thirds of its closed segments are replaced by a
      checkpoint of the live series and the samples not yet in a block;
    - every minute (+-1%), up to 10 tenants at a time, each unshipped block is uploaded with meta.json last
      (a block whose meta.json is already in the bucket is recorded as shipped);
    - a shipped block is deleted locally once it is past the time retention behind the newest block and was
      shipped more than 13 h ago; a tenant idle 13 h with nothing left in its head and nothing unshipped
      is closed and its files deleted (checked every 5 minutes).
    """

    def series_over(self, e, start, span_steps, step=15 * 60 * 1000, stripes=2):
        for k in range(span_steps):
            e.push('t1', [entry(i, t=start + k * step) for i in range(stripes)], at=1 + 0.1 * k)

    def blocks(self, e):
        return [json.loads(e.w.disks['ing'].read(p)) for p in e.w.disks['ing'].list('tsdb/t1/') if p.endswith('/meta.json')]

    def test_a_head_spanning_more_than_three_hours_cuts_its_oldest_two_hour_block(self):
        e = Env()
        start = 1000 * 2 * H
        self.series_over(e, start, 14)  # 0 to 3 h 15 min
        e.run(100)
        self.assertEqual(e.answers, [200] * 14)
        [b] = self.blocks(e)
        self.assertEqual((b['min_t'], b['max_t'], b['samples'], b['series']), (start, start + 2 * H, 16, 2))
        self.assertEqual(e.ing.head('t1')['samples'], 12)
        self.assertEqual(e.ing.head('t1')['min_t'], start + 2 * H)

    def test_a_cut_block_is_level_one_and_its_own_source(self):
        # Prometheus writes compaction {level: 1, sources: [its own ULID]} for a block cut from the head;
        # the compactor's deduplication reads the sources
        e = Env()
        self.series_over(e, 1000 * 2 * H, 14)
        e.run(100)
        [b] = self.blocks(e)
        self.assertEqual((b['level'], b['sources']), (1, [b['ulid']]))

    def test_a_head_spanning_three_hours_or_less_is_not_cut(self):
        e = Env()
        self.series_over(e, 1000 * 2 * H, 13)  # exactly 3 h
        e.run(200)
        self.assertEqual(self.blocks(e), [])

    def test_an_idle_head_is_compacted_after_an_hour_plus_jitter(self):
        e = Env()
        self.series_over(e, 1000 * 2 * H, 2)
        e.run(3600)
        self.assertEqual(self.blocks(e), [])
        e.run(3600 * 1.25 + 120)
        [b] = self.blocks(e)
        self.assertEqual(b['samples'], 4)
        self.assertIsNone(e.ing.head('t1'))

    def test_a_block_is_shipped_within_one_ship_interval_with_meta_json_last(self):
        e = Env(bucket=True)
        start = 1000 * 2 * H
        self.series_over(e, start, 14)
        e.run(100)
        [b] = self.blocks(e)
        keys = sorted(e.s3._index)
        e.run(100 + 62)
        keys = sorted(e.s3._index)
        self.assertEqual(keys, ['t1/%s/chunks/000001' % b['ulid'], 't1/%s/index' % b['ulid'], 't1/%s/meta.json' % b['ulid']])
        self.assertEqual(e.ing.shipped('t1'), [b['ulid']])

    def test_a_crash_between_chunks_and_meta_json_leaves_no_visible_block_and_is_reshipped(self):
        e = Env(bucket=True, put_time=5.0)
        self.series_over(e, 1000 * 2 * H, 14)
        e.run(100)
        [b] = self.blocks(e)
        while not any(k.endswith('/chunks/000001') for k in e.s3._index):
            e.run(e.w.now() + 0.5)
        e.w.crash('ing')  # the index upload in flight completes at the bucket; meta.json is never sent
        e.run(e.w.now() + 10)
        self.assertIn('t1/%s/index' % b['ulid'], e.s3._index)
        self.assertNotIn('t1/%s/meta.json' % b['ulid'], e.s3._index)
        e.restart()
        e.run(e.w.now() + 120)
        self.assertIn('t1/%s/meta.json' % b['ulid'], e.s3._index)
        self.assertEqual(e.ing.shipped('t1'), [b['ulid']])

    def test_a_block_found_in_the_bucket_is_recorded_as_shipped_without_uploading_again(self):
        e = Env(bucket=True, put_time=5.0)
        self.series_over(e, 1000 * 2 * H, 14)
        e.run(100)
        while not any(k.endswith('/meta.json') for k in e.s3._index):
            e.run(e.w.now() + 0.5)
        e.w.crash('ing')  # meta.json is up, the shipper file is not
        e.restart()
        e.run(e.w.now() + 120)
        self.assertEqual(len(e.ing.shipped('t1')), 1)
        self.assertEqual(e.ing.stats['uploads'], 0)

    def test_shipped_blocks_are_deleted_locally_thirteen_hours_after_shipping(self):
        e = Env(bucket=True)
        start = 1000 * 2 * H
        for k in range(16 * 4):  # 16 h of samples, one per 15 min, pushed fast
            e.push('t1', [entry(0, t=start + k * 15 * 60 * 1000)], at=1 + 0.1 * k)
        for k in range(1, 85):  # then one every 10 minutes, so the tenant is never idle
            e.push('t1', [entry(0, t=start + 16 * H + k * 10 * 60 * 1000)], at=10 + 600 * k)
        e.run(300)
        first = sorted(b['ulid'] for b in self.blocks(e))
        self.assertGreaterEqual(len(first), 6)
        e.run(300 + 13 * 3600 - 400)
        self.assertLessEqual(set(first), {b['ulid'] for b in self.blocks(e)})  # not 13 h since shipping yet
        oldest = min(self.blocks(e), key=lambda b: b['min_t'])['ulid']
        e.run(300 + 13 * 3600 + 200)
        kept = {b['ulid'] for b in self.blocks(e)}
        self.assertNotIn(oldest, kept)
        self.assertTrue(kept)
        self.assertIn('t1', e.ing.tsdbs)

    def test_an_idle_tenant_is_closed_and_its_files_deleted_after_thirteen_hours(self):
        e = Env(bucket=True)
        self.series_over(e, 1000 * 2 * H, 2)
        e.run(13 * 3600 - 600)
        self.assertTrue(e.w.disks['ing'].list('wal/t1/'))
        e.run(13 * 3600 + 400)
        self.assertEqual(e.w.disks['ing'].list('wal/t1/') + e.w.disks['ing'].list('tsdb/t1/'), [])
        self.assertNotIn('t1', e.ing.tsdbs)

    def test_the_wal_is_checkpointed_and_replay_rebuilds_the_same_head(self):
        e = Env(wal_segment_size=300)
        self.series_over(e, 1000 * 2 * H, 14, stripes=4)
        e.run(100)
        files = e.w.disks['ing'].list('wal/t1/')
        self.assertTrue(any('checkpoint' in f for f in files), files)
        before = e.ing.head('t1')
        e.w.crash('ing')
        e.restart()
        e.run(200)
        self.assertEqual(e.ing.head('t1'), before)

    def test_replay_skips_samples_already_in_a_local_block(self):
        e = Env()
        self.series_over(e, 1000 * 2 * H, 14)
        e.run(100)
        before = e.ing.head('t1')
        e.w.crash('ing')  # no checkpoint was possible: every sample is still in the one open segment
        e.restart()
        e.run(200)
        self.assertEqual(e.ing.head('t1'), before)


    def test_the_idle_timeout_and_the_first_compaction_tick_are_drawn_per_ingester(self):
        idles, firsts = set(), set()
        for seed in range(4):
            e = Env(seed=seed)
            self.series_over(e, 1000 * 2 * H, 14)
            e.run(100)
            idles.add(round(e.ing.idle_timeout, 3))
            [b] = self.blocks(e)
            firsts.add(b['created'])
        self.assertTrue(all(3600 <= x <= 4500 for x in idles))
        self.assertEqual(len(idles), 4)
        self.assertEqual(len(firsts), 4)
        self.assertTrue(all(60_000 <= ms <= 90_000 for ms in firsts))

    def test_a_block_whose_meta_json_landed_after_a_crash_is_recorded_without_uploading(self):
        e = Env(bucket=True, put_time=5.0)
        self.series_over(e, 1000 * 2 * H, 14)
        e.run(100)
        [b] = self.blocks(e)
        while not any(k.endswith('/index') for k in e.s3._index):
            e.run(e.w.now() + 0.5)
        e.w.crash('ing')  # meta.json is on the wire; the shipper file will never be written
        e.run(e.w.now() + 10)
        self.assertIn('t1/%s/meta.json' % b['ulid'], e.s3._index)
        e.restart()
        e.run(e.w.now() + 120)
        self.assertEqual(e.ing.shipped('t1'), [b['ulid']])
        self.assertEqual(e.ing.stats['uploads'], 0)

    def keep_alive(self, e, t, until, every=600):
        """A new series every `every` seconds at head time t: the tenant stays active, the head's span does not grow."""
        for k in range(1, int(until / every)):
            e.push('t1', [entry(100 + k, t=t)], at=10 + every * k)

    def test_retention_counts_from_shipping_not_from_creation(self):
        e = Env(bucket=True)
        start = 1000 * 2 * H
        for k in range(18 * 4):  # 18 h: the newest block ends at 16 h, so the oldest is 14 h behind it
            e.push('t1', [entry(0, t=start + k * 15 * 60 * 1000)], at=1 + 0.1 * k)
        self.keep_alive(e, start + 18 * H - 15 * 60 * 1000, 17 * 3600)
        e.w.net.block('ing', 's3')
        e.run(2 * 3600)  # blocks are cut but cannot be shipped for two hours
        e.w.net.unblock('ing', 's3')
        e.run(2 * 3600 + 200)
        oldest = min(self.blocks(e), key=lambda b: b['min_t'])
        self.assertIn(oldest['ulid'], e.ing.shipped('t1'))
        e.run(13 * 3600 + 600)  # 13 h after creation, 11 h after shipping
        self.assertIn(oldest['ulid'], {b['ulid'] for b in self.blocks(e)})
        e.run(15 * 3600 + 600)
        self.assertNotIn(oldest['ulid'], {b['ulid'] for b in self.blocks(e)})

    def test_blocks_within_the_time_retention_of_the_newest_stay_however_long_ago_they_shipped(self):
        e = Env(bucket=True)
        start = 1000 * 2 * H
        for k in range(6 * 4):  # 6 h of samples: blocks 0-2 h and 2-4 h, the rest in the head
            e.push('t1', [entry(0, t=start + k * 15 * 60 * 1000)], at=1 + 0.1 * k)
        self.keep_alive(e, start + 6 * H - 15 * 60 * 1000, 15 * 3600)
        e.run(300)
        first = {b['ulid'] for b in self.blocks(e)}
        self.assertEqual(len(first), 2)
        e.run(14 * 3600)
        self.assertEqual({b['ulid'] for b in self.blocks(e)}, first)

    def test_an_idle_tenant_with_an_unshipped_block_is_not_closed(self):
        e = Env(bucket=True)
        self.series_over(e, 1000 * 2 * H, 2)
        e.w.net.block('ing', 's3')
        e.run(13 * 3600 + 900)
        self.assertIn('t1', e.ing.tsdbs)
        self.assertTrue(self.blocks(e))

    def test_an_idle_tenant_with_series_in_its_head_is_not_closed(self):
        e = Env(bucket=True, compaction_idle_timeout=10 ** 9)
        self.series_over(e, 1000 * 2 * H, 2)
        e.run(13 * 3600 + 900)
        self.assertIn('t1', e.ing.tsdbs)
        self.assertEqual(e.ing.head('t1')['samples'], 4)

    def test_the_checkpoint_replaces_the_oldest_two_thirds_of_the_closed_segments(self):
        e = Env(wal_segment_size=300)
        self.series_over(e, 1000 * 2 * H, 14, stripes=4)
        e.run(100)
        files = [f.rsplit('/', 1)[1] for f in e.w.disks['ing'].list('wal/t1/')]
        [cp] = [int(f[11:]) for f in files if f.startswith('checkpoint.')]
        segs = sorted(int(f) for f in files if f.isdigit())
        current = e.ing.tsdbs['t1'].segment
        self.assertEqual(cp, (current - 1) * 2 // 3)  # the first segment was 0
        self.assertEqual(segs, list(range(cp + 1, current + 1)))

    def test_a_series_created_after_the_checkpoint_is_counted_once_on_replay(self):
        e = Env(wal_segment_size=300)
        start = 1000 * 2 * H
        self.series_over(e, start, 13, stripes=4)
        e.push('t1', [entry(i, t=start + 13 * 15 * 60 * 1000) for i in range(5)], at=5)  # stripe 4 is new
        e.run(100)
        self.assertTrue(any('checkpoint' in f for f in e.w.disks['ing'].list('wal/t1/')))
        before = e.ing.head('t1')
        self.assertEqual(before['series'], 5)
        e.w.crash('ing')
        e.restart()
        e.run(200)
        self.assertEqual(e.ing.head('t1'), before)

    def test_after_a_whole_head_is_cut_samples_in_its_range_are_too_old(self):
        e = Env()
        start = 1000 * 2 * H
        self.series_over(e, start, 2)  # 0 and 15 min
        e.run(3600 * 1.25 + 120)
        self.assertIsNone(e.ing.head('t1'))
        e.push('t1', [entry(7, t=start + 10 * 60 * 1000)])
        e.run(e.w.now() + 1)
        self.assertEqual(e.answers[-1], 400)
        self.assertEqual(e.ing.discarded('t1'), {'sample-timestamp-too-old': 1})

    def test_a_block_left_without_meta_json_is_deleted_at_start(self):
        e = Env()
        self.series_over(e, 1000 * 2 * H, 2)
        e.run(10)
        e.w.crash('ing')
        e.w.disks['ing'].write('tsdb/t1/0000000000000000000000000000ABCD/chunks/000001', b'x')
        e.restart()
        e.run(20)
        self.assertEqual(e.w.disks['ing'].list('tsdb/t1/0000000000000000000000000000ABCD/'), [])


    def test_samples_before_the_epoch_are_ordinary(self):
        # Prometheus marks a series without samples with math.MinInt64, so any int64 timestamp is valid
        e = Env()
        e.push('t1', [entry(0, t=-50_000)], at=1)
        e.push('t1', [entry(0, t=-35_000)], at=2)
        e.run(3)
        self.assertEqual(e.answers, [200, 200])
        self.assertEqual(e.ing.head('t1')['samples'], 2)

class QueryTest(unittest.TestCase):
    """The ingester answers queries from its head and its local blocks (Mimir's ingester queries the whole
    TSDB, blocks included), with each series' sample timestamps; it refuses them until it is running."""

    def query(self, e, tenant, start, end, matchers=None, at=None):
        out = []

        async def go():
            if at is not None:
                await e.client.sleep(at - e.client.monotonic())
            try:
                out.append(await e.client.rpc('ing', 'ingester_query', {'tenant': tenant, 'matchers': matchers or {},
                                                                         'start': start, 'end': end}, 30.0))
            except RpcError as err:
                out.append(http_status(err))
        e.client.spawn(go(), 'query')
        return out

    def test_a_query_returns_the_head_samples_in_its_range(self):
        e = Env()
        start = 1000 * 2 * H
        for k in range(4):
            e.push('t1', [entry(0, n=5, t=start + k * 15000), entry(1, t=start + k * 15000)], at=1 + k)
        out = self.query(e, 't1', start + 15000, start + 30000, at=10)
        e.run(11)
        got = {json.dumps(lab): (n, ts) for lab, n, ts in out[0]['series']}
        self.assertEqual(got[json.dumps(entry(0)['labels'])], (5, [start + 15000, start + 30000]))
        self.assertEqual(len(got), 2)

    def test_a_query_matches_label_values(self):
        e = Env()
        e.push('t1', [entry(0, t=1000), entry(1, t=1000)], at=1)
        out = self.query(e, 't1', 0, 2000, matchers={'stripe': '1'}, at=5)
        e.run(6)
        self.assertEqual([lab for lab, _, _ in out[0]['series']], [entry(1)['labels']])

    def test_a_query_reads_local_blocks_too(self):
        e = Env()
        start = 1000 * 2 * H
        CompactionTest.series_over(None, e, start, 14)  # 3 h 15 min: the first 2 h are cut into a block
        e.run(100)
        self.assertEqual(e.ing.head('t1')['min_t'], start + 2 * H)
        out = self.query(e, 't1', start, start + 4 * H, at=101)
        e.run(102)
        [(_, n, ts)] = [x for x in out[0]['series'] if x[0] == entry(0)['labels']]
        self.assertEqual(ts, [start + k * 15 * 60 * 1000 for k in range(14)])

    def test_block_samples_survive_a_restart(self):
        e = Env()
        start = 1000 * 2 * H
        CompactionTest.series_over(None, e, start, 14)
        e.run(100)
        e.w.crash('ing')
        e.restart()
        out = self.query(e, 't1', start, start + 4 * H, at=110)
        e.run(111)
        [(_, n, ts)] = [x for x in out[0]['series'] if x[0] == entry(0)['labels']]
        self.assertEqual(len(ts), 14)

    def test_block_files_hold_only_their_own_ranges_samples(self):
        e = Env()
        start = 1000 * 2 * H
        CompactionTest.series_over(None, e, start, 14)
        e.run(100)
        disk = e.w.disks['ing']
        [meta] = [json.loads(disk.read(p)) for p in disk.list('tsdb/t1/') if p.endswith('/meta.json')]
        body = blockfmt.read_chunks(disk.read('tsdb/t1/%s/chunks/000001' % meta['ulid']))
        stamps = [t for _, _, ts in body for t in ts]
        self.assertEqual(len(stamps), meta['samples'])
        self.assertTrue(all(meta['min_t'] <= t < meta['max_t'] for t in stamps))

    def test_a_range_whose_block_retention_deleted_is_gone_from_the_ingester(self):
        e = Env(bucket=True)
        start = 1000 * 2 * H
        for k in range(16 * 4):
            e.push('t1', [entry(0, t=start + k * 15 * 60 * 1000)], at=1 + 0.1 * k)
        for k in range(1, 85):
            e.push('t1', [entry(0, t=start + 16 * H + k * 10 * 60 * 1000)], at=10 + 600 * k)
        e.run(300 + 13 * 3600 + 200)
        self.assertGreater(min(b['min_t'] for b in CompactionTest.blocks(None, e)), start)
        out = self.query(e, 't1', start, start + 2 * H - 1, at=e.w.now() + 1)
        e.run(e.w.now() + 2)
        self.assertEqual(out[0]['series'], [])

    def test_a_query_while_starting_is_refused_with_503(self):
        e = Env(cores=1)
        for k in range(6):
            e.push('t1', [entry(0, n=100000, t=15000 * k)], at=1 + 6 * k)
        e.run(40)
        e.w.crash('ing')
        e.restart()
        out = self.query(e, 't1', 0, 10 ** 6, at=e.w.now() + 0.5)
        e.run(e.w.now() + 1)
        self.assertEqual(out, [503])

    def test_a_query_costs_cpu_per_sample_scanned(self):
        e = Env(cores=1, query_cpu_per_sample=1e-6)
        for k in range(4):
            e.push('t1', [entry(0, n=250_000, t=15000 * k)], at=1 + 20 * k)
        e.run(80)
        t0 = e.w.now()
        out = self.query(e, 't1', 0, 10 ** 6, at=t0)
        e.run(t0 + 0.9)
        self.assertEqual(out, [])  # 1,000,000 samples at a microsecond each take a second
        e.run(t0 + 1.1)
        self.assertEqual(len(out), 1)

class Limits:
    """One ingester, `ing`, whose limits come from the overrides file, beside others that only hold a place in the ring.
    Mimir 3.2.7, pkg/ingester/limiter.go, without zones: the local limit is the tenant's global limit times the
    replication factor, over the ingesters that hold tokens or the tenant's shard if that is smaller."""

    def __init__(self, others=5, tenants=None, start=20.0, **defaults):
        self.w = World(seed=1)
        self.w.writeback(phase=0.0)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        self.cm = ConfigMap(self.w, 'overrides', {'overrides': tenants or {}})
        rt = self.w.node('ing')
        self.cm.mount('ing')
        self.w.run(until=12.0)
        for i in range(others):
            Ingester(self.w.node('other-%d' % i), kv='consul')
        self.defaults = dict({'max_global_series_per_user': 100, 'ingestion_tenant_shard_size': 0}, **defaults)
        self.client, self.answers, self.ing = self.w.node('client'), [], None

        async def later():
            await rt.sleep(start - rt.monotonic())
            await self.main(rt)
        rt.spawn(later(), 'main')

    async def main(self, rt):
        config = RuntimeConfig(rt)
        await config.start()
        self.ing = Ingester(rt, kv='consul', overrides=Overrides(config, self.defaults))

    def send(self, first, count, tenant='t1'):
        """`count` new series, one to a push; returns how many were accepted."""
        before = len(self.answers)

        async def go():
            for i in range(first, first + count):
                t = int(self.client.wall() * 1000)
                try:
                    await self.client.rpc('ing', 'ingester_push', {'tenant': tenant, 'series': [entry(i, t=t)]}, 30.0)
                    self.answers.append(200)
                except RpcError as e:
                    self.answers.append(http_status(e))
        self.client.spawn(go(), 'send')
        self.run(self.w.now() + 2)
        got = self.answers[before:]
        assert len(got) == count and set(got) <= {200, 400}, got
        return got.count(200)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors


class GlobalSeriesLimitTest(unittest.TestCase):
    def test_the_local_limit_is_the_global_one_times_rf_over_the_ring_or_the_shard(self):
        c = Limits(tenants={'sharded': {'ingestion_tenant_shard_size': 3}, 'wide': {'ingestion_tenant_shard_size': 50},
                            'off': {'max_global_series_per_user': 0}})
        c.run(40)  # six ingesters hold tokens
        self.assertEqual(c.ing.series_limit('t1'), 50)            # 100 x 3 / 6
        self.assertEqual(c.ing.series_limit('sharded'), 100)      # 100 x 3 / 3
        self.assertEqual(c.ing.series_limit('wide'), 50)          # a shard wider than the ring is the ring
        self.assertEqual(c.ing.series_limit('off'), float('inf'))
        self.assertEqual(c.send(0, 60), 50)
        self.assertEqual(c.ing.discarded('t1'), {'per_user_series_limit': 10})
        self.assertEqual(c.send(0, 60, tenant='off'), 60)

    def test_the_local_limit_is_rounded_down(self):
        c = Limits(others=6)
        c.run(40)
        self.assertEqual(c.ing.series_limit('t1'), 42)  # 100 x 3 / 7 = 42.86

    def test_a_share_that_rounds_to_zero_is_no_limit(self):
        c = Limits(max_global_series_per_user=1)
        c.run(40)  # 1 x 3 / 6 rounds to 0, which the limiter reads as a limit that is off
        self.assertEqual(c.ing.series_limit('t1'), float('inf'))

    def test_an_ingester_that_sees_no_ring_applies_no_limit(self):
        c = Limits(others=0)
        c.run(40)
        self.assertEqual(c.ing.series_limit('t1'), 300)  # alone it would hold all three copies
        c.ing.ring.ring = Ring(None)
        self.assertEqual(c.ing.series_limit('t1'), float('inf'))

    def test_a_silent_ingester_still_holds_its_share(self):
        c = Limits()
        c.run(40)
        c.w.crash('other-0')
        c.run(240)  # long past the heartbeat timeout; the ring's counts skip no one who has tokens
        self.assertEqual(c.ing.series_limit('t1'), 50)

    def test_the_limit_follows_the_ingesters_own_reload(self):
        c = Limits()
        c.run(40)
        self.assertEqual(c.send(0, 60), 50)
        c.cm.publish({'overrides': {'t1': {'max_global_series_per_user': 120}}})
        self.assertEqual(c.send(50, 5), 0)   # published, and not yet read here
        c.run(150)                           # up to 90 s to the pod and 10 s to the reload
        self.assertEqual(c.send(50, 20), 10)  # 120 x 3 / 6 = 60

    def test_a_lowered_limit_refuses_new_series_and_keeps_every_acknowledged_one(self):
        c = Limits()
        c.run(40)
        self.assertEqual(c.send(0, 40), 40)
        c.cm.publish({'overrides': {'t1': {'max_global_series_per_user': 20}}})
        c.run(150)
        self.assertEqual(c.ing.series_limit('t1'), 10)
        self.assertEqual(c.send(0, 40), 40)   # more samples for the forty it already holds
        self.assertEqual(c.send(40, 5), 0)
        self.assertEqual(c.ing.head('t1')['series'], 40)
        c.w.crash('ing')
        c.ing = None
        c.w.restart('ing', c.main)
        c.run(c.w.now() + 30)
        self.assertEqual(c.ing.head('t1')['series'], 40)  # the replay of the log applies no limit

    def test_an_ingester_with_limits_to_share_needs_a_ring(self):
        with self.assertRaises(ValueError):
            Ingester(World(seed=1).node('ing'), overrides=object())


class LifecycleTest(unittest.TestCase):
    """The ingester in its ring, through dskit's classic Lifecycler as Mimir 3.2.7 configures it.

    - it joins only after its WAL has replayed (Mimir opens the TSDBs before starting the lifecycler);
    - initRing registers it PENDING without tokens, or adopts the entry it finds: JOINING turns PENDING,
      LEAVING turns ACTIVE with its tokens topped up, any other state is kept with its tokens;
    - after `join-after` (0) a PENDING instance takes 128 fresh tokens and turns ACTIVE (observe period 0);
    - it heartbeats every 15 s; readiness needs its own entry ACTIVE and within the heartbeat timeout
      (Mimir turns the whole-ring check off for ingesters), then 15 s more (`min-ready-duration`);
    - shutdown turns it LEAVING, then removes it (`unregister-on-shutdown`), with no final sleep.
    """

    def entry_of(self, e):
        return e.viewer.ring.desc['ingesters'].get('ing')

    def test_a_starting_ingester_registers_and_turns_active_with_its_tokens(self):
        e = Env(ring=True)
        e.run(20)
        mine = self.entry_of(e)
        self.assertEqual((mine['state'], len(mine['tokens'])), (ACTIVE, 128))
        self.assertEqual(e.ing.lifecycler.transitions[:2], [PENDING, ACTIVE])

    def test_the_ingester_joins_only_after_its_wal_replays(self):
        e = Env(ring=True, cores=1)
        e.run(15)
        for k in range(6):
            e.push('t1', [entry(0, n=100000, t=e.now_ms() + 15000 * k)], at=15 + 6 * k)
        e.run(60)
        e.w.crash('ing')
        e.restart()
        stale = self.entry_of(e)['timestamp']
        e.run(e.w.now() + 2)  # replay takes 6 x 100,000 x 5 microseconds = 3 s of CPU
        self.assertEqual(e.ing.state, 'starting')
        self.assertIsNone(e.ing.lifecycler)
        e.run(e.w.now() + 2)
        self.assertEqual(e.ing.state, 'running')
        self.assertIsNotNone(e.ing.lifecycler)
        self.assertEqual(self.entry_of(e)['timestamp'], stale)  # initRing writes nothing for an unchanged entry
        e.run(e.w.now() + 16)
        self.assertGreater(self.entry_of(e)['timestamp'], stale)  # the first heartbeat

    def test_readiness_waits_for_active_and_the_min_ready_duration(self):
        e = Env(ring=True)
        ready = []

        async def probe(rt):
            while True:
                ready.append((rt.monotonic(), await e.ing.lifecycler.check_ready()))
                await rt.sleep(1.0)
        e.ing.rt.spawn(probe(e.ing.rt), 'probe')
        e.run(45)
        first = min(t for t, ok in ready if ok)
        became_active = e.ing.lifecycler.active_since
        self.assertGreaterEqual(first - became_active, 15.0 - 1.0)
        self.assertLessEqual(first - became_active, 15.0 + 2.0)

    def test_shutdown_leaves_then_unregisters(self):
        e = Env(ring=True)
        e.run(20)
        e.ing.rt.spawn(e.ing.shutdown(), 'shutdown')
        e.run(25)
        self.assertIsNone(self.entry_of(e))
        self.assertEqual(e.ing.lifecycler.transitions[-1], LEAVING)

    def test_a_crashed_ingester_stays_in_the_ring_and_turns_unhealthy(self):
        e = Env(ring=True)
        e.run(30)
        e.w.crash('ing')
        e.run(60)
        self.assertEqual(self.entry_of(e)['state'], ACTIVE)
        self.assertTrue(e.viewer.ring.healthy(self.entry_of(e), WRITE))
        e.run(30 + 61 + 15)
        self.assertFalse(e.viewer.ring.healthy(self.entry_of(e), WRITE))

    def test_a_restarted_ingester_keeps_its_tokens_from_the_ring(self):
        e = Env(ring=True)
        e.run(20)
        tokens = self.entry_of(e)['tokens']
        e.w.crash('ing')
        e.restart()
        e.run(40)
        self.assertEqual(self.entry_of(e)['tokens'], tokens)
        self.assertEqual(e.ing.lifecycler.transitions, [ACTIVE])

    def test_a_leaving_entry_found_at_start_turns_active_again(self):
        e = Env(ring=True)
        e.run(20)
        e.ing.rt.spawn(e.ing.lifecycler.change_state(LEAVING), 'leave')
        e.run(22)
        e.w.crash('ing')
        e.restart()
        e.run(40)
        self.assertEqual(self.entry_of(e)['state'], ACTIVE)
        self.assertEqual(len(self.entry_of(e)['tokens']), 128)

    def restart_with_entry(self, e, state, tokens):
        """Crash the ingester, overwrite its ring entry, restart it."""
        e.run(20)
        e.w.crash('ing')

        def put(desc):
            desc['ingesters']['ing'] = dict(desc['ingesters']['ing'], state=state, tokens=tokens)
            return desc
        e.kv_rt.spawn(ConsensusClient(e.kv_rt, 'consul').cas('collectors/ring', put), 'seed')
        e.run(22)
        e.restart()
        e.run(40)
        return self.entry_of(e)

    def test_a_joining_entry_found_at_start_turns_pending_then_joins_keeping_its_tokens(self):
        e = Env(ring=True)
        mine = self.restart_with_entry(e, 'JOINING', [7, 11, 13])
        self.assertEqual(mine['state'], ACTIVE)
        self.assertEqual(len(mine['tokens']), 128)
        self.assertLessEqual({7, 11, 13}, set(mine['tokens']))
        self.assertEqual(e.ing.lifecycler.transitions, [PENDING, ACTIVE])

    def test_a_leaving_entry_with_too_few_tokens_is_topped_up(self):
        e = Env(ring=True)
        mine = self.restart_with_entry(e, LEAVING, [7, 11, 13])
        self.assertEqual(mine['state'], ACTIVE)
        self.assertEqual(len(mine['tokens']), 128)
        self.assertLessEqual({7, 11, 13}, set(mine['tokens']))
        self.assertEqual(e.ing.lifecycler.transitions, [ACTIVE])

    def test_a_pending_instance_with_tokens_is_not_ready_until_it_joins(self):
        e = Env(ring=True)
        e.run(20)

        def put(desc):
            desc['ingesters']['lc'] = {'addr': 'lc', 'zone': '', 'state': 'JOINING', 'tokens': [7, 11],
                                       'timestamp': 20, 'registered_timestamp': 20}
            return desc
        e.kv_rt.spawn(ConsensusClient(e.kv_rt, 'consul').cas('collectors/ring', put), 'seed')
        e.run(22)
        rt = e.w.node('lc')
        lc = ClassicLifecycler(rt, ConsensusClient(rt, 'consul'), 'collectors/ring', 'lc', join_after=30.0)
        ready = []

        async def probe():
            while True:
                ready.append((rt.monotonic(), await lc.check_ready()))
                await rt.sleep(1.0)
        rt.spawn(probe(), 'probe')
        e.run(40)
        self.assertEqual(e.viewer.ring.desc['ingesters']['lc']['state'], PENDING)
        e.run(80)
        first = min(t for t, ok in ready if ok)
        self.assertGreaterEqual(first, 22 + 30 + 15 - 1)

class PrepareShutdownTest(unittest.TestCase):
    """Mimir's prepare-shutdown (`POST /ingester/prepare-shutdown`, `setPrepareShutdown`): the next shutdown flushes
    the whole head to the bucket while the instance is LEAVING, and only then removes it from the ring; the call is
    refused unless the ingester is running."""

    def prepare(self, e, at):
        out = []

        async def go():
            await e.client.sleep(at - e.client.monotonic())
            try:
                out.append(await e.client.rpc('ing', 'ingester_prepare_shutdown', {}, 5.0))
            except RpcError as err:
                out.append(http_status(err))
        e.client.spawn(go(), 'prepare')
        return out

    def test_a_prepared_shutdown_ships_the_head_while_leaving_and_then_unregisters(self):
        e = Env(ring=True, bucket=True, put_time=2.0)
        now = e.now_ms()
        for k in range(4):
            e.push('t1', [entry(i, t=now + 15000 * k) for i in range(2)], at=14 + k)
        out = self.prepare(e, 30.0)
        e.run(31)
        self.assertEqual(out, [{}])
        e.w.nodes['ing'].spawn(e.ing.shutdown(), 'shutdown')
        states = []
        while True:
            e.run(e.w.now() + 0.5)
            if any(k.endswith('/meta.json') for k in e.s3._index):
                break
            mine = e.viewer.ring.desc['ingesters'].get('ing')
            states.append(None if mine is None else mine['state'])
        e.run(e.w.now() + 30)
        self.assertIn(LEAVING, states)
        self.assertNotIn(None, states)  # still in the ring while the block uploads
        self.assertIsNone(e.viewer.ring.desc['ingesters'].get('ing'))
        self.assertEqual(sorted({k.split('/')[2] for k in e.s3._index}), ['chunks', 'index', 'meta.json'])
        self.assertIsNone(e.ing.head('t1'))

    def test_a_shutdown_that_was_not_prepared_ships_nothing(self):
        e = Env(ring=True, bucket=True)
        e.push('t1', [entry(0, t=e.now_ms())], at=14)
        e.run(30)
        e.w.nodes['ing'].spawn(e.ing.shutdown(), 'shutdown')
        e.run(60)
        self.assertEqual(e.s3._index, {})

    def test_prepare_shutdown_is_refused_unless_running(self):
        e = Env(ring=True, cores=1)
        e.run(15)
        for k in range(6):
            e.push('t1', [entry(0, n=100000, t=e.now_ms() + 15000 * k)], at=15 + 6 * k)
        e.run(60)
        e.w.crash('ing')
        e.restart()
        out = self.prepare(e, e.w.now() + 1.0)  # the WAL replays for 3 s of CPU
        e.run(e.w.now() + 1.5)
        self.assertEqual((e.ing.state, out), ('starting', [503]))


if __name__ == '__main__':
    unittest.main()
