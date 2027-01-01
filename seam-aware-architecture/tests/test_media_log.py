"""The log medium: a Kafka-like broker with its producer and consumer, as Mimir 3.2.7 runs them.

Broker behaviour is Kafka's, from its 4.x broker configuration reference and design documentation:
- a partition has a static leader and followers that pull from it; the high watermark is the lowest log
  end among the in-sync replicas, and consumers see only records below it;
- an acks=all write is answered once the high watermark passes it; a follower that has not caught up
  for replica.lag.time.max.ms (30 s) leaves the in-sync set, which lets the watermark move again;
- nothing is fsynced per record (log.flush.* are off): a process crash loses nothing, a host crash loses
  what the page cache had not written back;
- whole segments are deleted once their newest record is older than the retention, at the retention
  check, and the log start moves to the next segment.
Client behaviour is franz-go's as Mimir configures it (pkg/storage/ingest): acks from all in-sync
replicas, idempotence disabled, 50 ms linger, 20 requests in flight per broker, retries with a jittered
backoff until the 10 s write timeout; the consumer fetches with a 5 s wait, commits the last consumed
offset every second and restarts after it.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import statistics
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import model_path  # noqa: F401
from cairn.media import log as log_module
from cairn.media.log import Consumer, LogBroker, ProduceFailed, Producer
from cairn.rt.real import RealCluster
from cairn.rt.sim import World

ASSIGNMENT = {0: ['b0', 'b1', 'b2'], 1: ['b1', 'b2', 'b0']}
LEADERS = {p: replicas[0] for p, replicas in ASSIGNMENT.items()}


class Env:
    def __init__(self, seed=1, latency=0.001, posix=False, **broker_kw):
        self.w = World(seed=seed)
        if posix:
            self.w.writeback(None)  # the worst a crash may leave under POSIX, not what ext4 does
        self.w.net.latency(lambda rng, src, dst: latency)
        self.broker_kw = broker_kw
        self.brokers = {b: LogBroker(self.w.node(b), ASSIGNMENT, **broker_kw) for b in ('b0', 'b1', 'b2')}
        self.dist = self.w.node('dist')
        self.producer = Producer(self.dist, LEADERS)
        self.out = []

    def restart(self, name):
        def main(rt):
            async def run():
                self.brokers[name] = LogBroker(rt, ASSIGNMENT, **self.broker_kw)
            return run()
        self.w.restart(name, main)

    def go(self, rt, coro):
        rt.spawn(coro, 'test')

    def run(self, until):
        self.w.run(until=until)
        self.w.end()  # a failed task is reported only at the end of a run
        assert not self.w.errors, self.w.errors

    def produce(self, partition, values, gap=0.0):
        async def run():
            for v in values:
                self.out.append(await self.producer.produce(partition, v))
                if gap:
                    await self.dist.sleep(gap)
        self.go(self.dist, run())

    def read_all(self, partition, group='g', name='reader'):
        rt = self.w.nodes.get(name) or self.w.node(name)
        got = []

        async def run():
            c = Consumer(rt, LEADERS, group, partition)
            await c.start()
            while True:
                records = await c.poll()
                if not records:
                    break
                got.extend(records)
        self.go(rt, run())
        return got


class Produce(unittest.TestCase):
    def test_offsets_are_contiguous_from_zero_and_reads_come_back_in_order(self):
        e = Env()
        e.produce(0, ['v%d' % i for i in range(50)])
        e.run(5)
        self.assertEqual(e.out, list(range(50)))
        got = e.read_all(0)
        e.run(20)
        self.assertEqual([(o, v) for o, v, _ in got], [(i, 'v%d' % i) for i in range(50)])

    def test_requests_handled_in_the_same_instant_get_unique_offsets(self):
        # each disk append is a point where another request's handler runs: the leader must number
        # records as it appends them, not when the request arrives
        e = Env()
        e.run(2)
        b0, rt = e.brokers['b0'], e.w.nodes['b0']
        out = []

        async def produce(tag):
            payload = {'partition': 0, 'timeout': 10.0, 'records': [{'v': tag + str(i), 'ts': 0.0} for i in range(3)]}
            out.append((await b0._produce('w', payload))['base_offset'])
        for tag in 'abcd':
            rt.spawn(produce(tag), 'produce-' + tag)
        e.run(4)
        held = b0.parts[0].records_from(0, 1 << 30, 100)
        self.assertEqual([rec[0] for rec in held], list(range(12)))
        self.assertEqual(sorted(out), [0, 3, 6, 9])
        for base in out:  # each request's records are consecutive from its base offset
            tags = {rec[2][0] for rec in held[base:base + 3]}
            self.assertEqual(len(tags), 1)

    def test_writes_inside_the_linger_share_one_request(self):
        e = Env()

        async def two():
            await e.producer.produce(0, 'a')
        e.go(e.dist, two())
        e.go(e.dist, two())
        e.run(2)
        self.assertEqual(sum(1 for c in e.w.recorder.calls if c[3] == 'log_produce'), 1)

    def test_the_producer_measures_each_record_once(self):
        values = ['v%d' % i for i in range(50)]
        seen, real = [], json.dumps

        def counting(obj, *args, **kwargs):
            if isinstance(obj, str) and obj in values:
                seen.append(obj)
            return real(obj, *args, **kwargs)
        e = Env()
        e.producer.batch_max_bytes = 20  # a few records a batch, so the packing loop runs
        with unittest.mock.patch.object(log_module.json, 'dumps', counting):
            e.produce(0, values)
            e.run(5)
        self.assertEqual(e.out, list(range(50)))
        self.assertEqual(sorted(seen), sorted(values))

    def test_an_acknowledged_write_waits_for_the_followers(self):
        # acks=all: the answer comes after both followers have fetched the record
        e = Env(latency=0.010)
        e.produce(0, ['x'])
        e.go(e.dist, _stamp(e))
        e.run(5)
        self.assertGreater(e.out[-1], 0.050 + 4 * 0.010)  # linger, then request, follower fetch, reply


async def _stamp(e):
    while len(e.out) < 1:
        await e.dist.sleep(0.001)
    e.out.append(e.dist.monotonic())


class Retry(unittest.TestCase):
    def test_retries_follow_franz_go_backoff_and_skip_the_linger(self):
        # a down leader refuses at once; franz-go waits 250 ms doubling, jittered by 0.8 to 1.2, between
        # attempts, and a retried batch does not linger again
        for seed in range(8):
            e = Env(seed=seed)
            e.run(3)
            e.w.crash('b0')
            e.produce(0, ['x'])
            e.run(5.0)
            e.restart('b0')
            e.run(30)
            times = [c[0] for c in e.w.recorder.calls if c[3] == 'log_produce']
            self.assertAlmostEqual(times[0] - 3.0, 0.05, delta=0.001)
            for k, (t0, t1) in enumerate(zip(times, times[1:-1]), start=1):
                base = 0.25 * 2 ** (k - 1)
                self.assertGreaterEqual(t1 - t0, min(5.0, 0.8 * base), (seed, k))
                self.assertLessEqual(t1 - t0, min(5.0, 1.2 * base) + 0.003, (seed, k))
            self.assertEqual(len(e.out), 1)

    def test_the_reader_start_gives_up_after_ten_attempts(self):
        # Mimir's getStartOffset: each attempt reads with the 2 s request overhead as its deadline (an
        # offset fetch carries no timeout of its own), then dskit backoff from 100 ms to 2 s, ten tries
        e = Env()
        e.run(3)
        e.w.net.partition([{'reader'}, {'b0', 'b1', 'b2', 'dist'}])
        reader = e.w.node('reader')
        out = []

        async def run():
            try:
                await Consumer(reader, LEADERS, 'g', 0).start()
            except Exception as err:  # noqa: BLE001
                out.append((type(err).__name__, e.w.now()))
        e.go(reader, run())
        e.run(60)
        calls = [c[0] for c in e.w.recorder.calls if c[1] == 'reader']
        self.assertEqual(len(calls), 10)
        self.assertEqual(out[0][0], 'RpcTimeout')
        lo, hi = 0.1, 0.2  # dskit doubles both ends until the upper one reaches the 2 s maximum
        for k, (t0, t1) in enumerate(zip(calls, calls[1:])):
            self.assertGreaterEqual(t1 - t0, 2.0 + lo, k)
            self.assertLessEqual(t1 - t0, 2.0 + hi, k)
            if hi < 2.0:
                lo, hi = min(2 * lo, 2.0), min(2 * hi, 2.0)


    def test_the_backoff_is_jittered(self):
        firsts = set()
        for seed in range(6):
            e = Env(seed=seed)
            e.run(3)
            e.w.crash('b0')
            e.produce(0, ['x'])
            e.run(3.5)
            times = [c[0] for c in e.w.recorder.calls if c[3] == 'log_produce']
            firsts.add(round(times[1] - times[0], 6))
            e.restart('b0')
            e.run(20)
        self.assertEqual(len(firsts), 6)

    def test_a_batch_that_lingered_through_a_failure_still_waits_the_backoff(self):
        # 'b' starts lingering while the request for 'a' is out; 'a' fails during that linger, and
        # both go out together only after the backoff
        e = Env(latency=0.04)
        e.run(3)
        e.w.crash('b0')

        async def two():
            async def one(v):
                try:
                    await e.producer.produce(0, v)
                except ProduceFailed:
                    pass
            e.go(e.dist, one('a'))  # sent at 3.05, refused at 3.13
            await e.dist.sleep(0.10)  # 'b' lingers from 3.10 to 3.15
            await one('b')
        e.go(e.dist, two())
        e.run(5)
        times = [c[0] for c in e.w.recorder.calls if c[3] == 'log_produce']
        for t0, t1 in zip(times, times[1:]):
            self.assertGreaterEqual(t1 - t0, 0.2, times)
        e.restart('b0')
        e.run(30)

    def test_a_record_past_its_delivery_timeout_fails_everything_buffered_behind_it(self):
        # kgo.RecordDeliveryTimeout: when a late record fails, the records buffered for its partition
        # fail with it, however young. The leader's host is down, so the request for 'old' (sent at
        # 3.05) times out at 15.05, past its 13.0 deadline; 'young' is lingering at that moment
        e = Env()
        e.run(3)
        e.w.crash('b0', host=True)
        failed = {}

        async def write(v, at):
            await e.dist.sleep(at)
            try:
                await e.producer.produce(0, v)
            except ProduceFailed:
                failed[v] = e.w.now()
        e.go(e.dist, write('old', 0.0))
        e.go(e.dist, write('young', 12.02))
        e.run(40)
        self.assertEqual(set(failed), {'old', 'young'})
        self.assertAlmostEqual(failed['old'], 15.05, delta=0.01)
        self.assertEqual(failed['young'], failed['old'])

    def test_a_batch_waiting_for_a_slot_when_another_fails_waits_the_backoff_behind_it(self):
        # 20 requests wait at the leader for b2's acknowledgement and a 21st batch waits for a slot; the leader
        # crashes, the 20 fail and go back to the head of the partition's buffer with a backoff, and the 21st,
        # which got the first freed slot, must go out after them and not before the backoff
        e = Env()
        e.run(3)
        e.w.crash('b2')

        async def write(i):
            await e.dist.sleep(0.06 * i)
            try:
                await e.producer.produce(0, i)
            except ProduceFailed:
                pass
        for i in range(21):
            e.go(e.dist, write(i))
        e.run(5)
        e.w.crash('b0')
        crashed = e.w.now()
        e.restart('b0')
        e.restart('b2')
        e.run(40)
        after = [c[0] for c in e.w.recorder.calls if c[3] == 'log_produce' and c[0] > crashed]
        self.assertTrue(after)
        self.assertGreaterEqual(min(after) - crashed, 0.8 * 0.25, after)
        got = e.read_all(0)
        e.run(50)
        values = [v for _, v, _ in got]
        # the 20 were in the leader's log when it crashed and are written again (idempotence is off); the retries
        # keep the order the records were written in, the batch that waited for a slot last
        self.assertEqual(values, list(range(20)) + list(range(21)))

    def test_at_most_twenty_produce_requests_are_in_flight_to_a_broker(self):
        # b2 is down and still in sync, so every request waits at the leader; the 21st waits for a slot
        e = Env()
        e.run(3)
        e.w.crash('b2')

        async def write(i):
            await e.dist.sleep(0.06 * i)
            try:
                await e.producer.produce(0, i)
            except ProduceFailed:
                pass
        for i in range(25):
            e.go(e.dist, write(i))
        e.run(8)
        self.assertEqual(sum(1 for c in e.w.recorder.calls if c[3] == 'log_produce'), 20)
        e.run(60)



class SyncWrites(unittest.TestCase):
    """Mimir's writer calls franz-go's ProduceSync with the push's context (kgo producer.go, sink.go at the
    commit Mimir 3.2.7 vendors): ProduceSync stops the linger of the partitions it wrote to and waits for every
    record's result; a batch whose first record's context is done fails, with every record buffered for
    its partition, when the client next looks at it (before sending, or on a failed request)."""

    def test_a_sync_write_skips_the_linger(self):
        e = Env(latency=0.010)
        e.run(2)
        out = []

        async def write():
            t0 = e.dist.monotonic()
            await e.producer.produce(0, 'x', unlinger=True)
            out.append(e.dist.monotonic() - t0)
        e.go(e.dist, write())
        e.run(5)
        self.assertLess(out[0], 0.050)

    def test_an_unlinger_sends_what_was_already_lingering(self):
        e = Env()
        e.run(2)

        async def write(v, at, unlinger):
            await e.dist.sleep(at)
            await e.producer.produce(0, v, unlinger=unlinger)
        e.go(e.dist, write('lingering', 0.0, False))
        e.go(e.dist, write('sync', 0.010, True))
        e.run(2.025)
        sent = [c for c in e.w.recorder.calls if c[3] == 'log_produce']
        self.assertEqual(len(sent), 1)
        self.assertLess(sent[0][0], 2.02)

    def test_a_record_past_its_deadline_before_sending_is_never_sent(self):
        e = Env()
        e.run(2)
        result = []

        async def write():
            try:
                await e.producer.produce(0, 'x', deadline=e.dist.monotonic() + 0.010)
                result.append('ok')
            except ProduceFailed:
                result.append(e.dist.monotonic())
        e.go(e.dist, write())
        e.run(3)
        self.assertEqual(len(result), 1)
        self.assertNotEqual(result[0], 'ok')
        self.assertEqual(sum(1 for c in e.w.recorder.calls if c[3] == 'log_produce'), 0)

    def test_an_in_flight_batch_outlives_its_deadline(self):
        # the deadline is checked before a batch is sent and when its request fails, never while it is in
        # flight: with the leader's host down the request runs to its 12 s timeout, past the 5 s deadline
        e = Env()
        e.run(3)
        e.w.crash('b0', host=True)
        failed = []

        async def write():
            try:
                await e.producer.produce(0, 'a', deadline=e.dist.monotonic() + 5.0, unlinger=True)
            except ProduceFailed:
                failed.append(e.w.now())
        e.go(e.dist, write())
        e.run(30)
        self.assertEqual(len(failed), 1)
        self.assertAlmostEqual(failed[0], 3.0 + 12.0, delta=0.01)

    def test_a_late_record_fails_the_records_buffered_behind_it(self):
        # b2 is down and still in sync, so the 20 requests in flight wait at the leader; 'late' waits for a
        # slot past its deadline and, when one frees, fails with 'young' buffered behind it, whose own
        # deadline is far off: one push's deadline fails another's record
        e = Env()
        e.run(3)
        e.w.crash('b2')
        result = {}

        async def write(v, at, deadline=None):
            await e.dist.sleep(at)
            try:
                await e.producer.produce(0, v, unlinger=True,
                                         deadline=None if deadline is None else e.dist.monotonic() + deadline)
                result[v] = 'ok'
            except ProduceFailed:
                result[v] = 'failed'
        for i in range(20):
            e.go(e.dist, write(i, 0.06 * i))
        e.go(e.dist, write('late', 1.5, deadline=1.0))
        e.go(e.dist, write('young', 6.0))
        e.run(60)
        self.assertEqual(result['late'], 'failed')
        self.assertEqual(result['young'], 'failed')

class Durability(unittest.TestCase):
    def test_a_follower_behind_the_log_start_restarts_its_copy_there(self):
        # b2 is down while retention deletes what it never fetched; Kafka answers its fetch with
        # OFFSET_OUT_OF_RANGE and the follower truncates its whole log and starts at the leader's start
        e = Env(segment_bytes=500, retention_s=60.0)
        e.run(3)
        e.w.crash('b2')
        e.run(50)  # writes wait for b2 until the leader drops it, at the 45 s check
        self.assertNotIn('b2', e.brokers['b0'].parts[0].isr)
        e.produce(0, ['r%03d' % i for i in range(60)], gap=1.0)
        e.run(500)
        e.restart('b2')
        e.run(530)
        lead, follow = e.brokers['b0'].parts[0], e.brokers['b2'].parts[0]
        self.assertGreater(lead.start, 0)
        self.assertEqual(follow.start, lead.start)
        self.assertEqual(follow.leo, lead.leo)
        held = lead.records_from(lead.start, 1 << 30, lead.leo)
        self.assertEqual(follow.records_from(follow.start, 1 << 30, follow.leo), held)
        self.assertIn('b2', lead.isr)

    def test_an_acknowledged_record_survives_a_leader_process_crash(self):
        e = Env()
        e.produce(0, ['v%d' % i for i in range(10)])
        e.run(2)
        e.w.crash('b0')
        e.restart('b0')
        e.run(4)
        got = e.read_all(0)
        e.run(20)
        self.assertEqual([v for _, v, _ in got], ['v%d' % i for i in range(10)])

    def test_after_a_host_crash_the_leader_takes_back_what_its_followers_hold(self):
        # nothing was synced, so the leader's host loses its tail; the followers hold every acknowledged
        # record, and the leader restores from them before it serves (a stand-in for failing over)
        e = Env()
        e.produce(0, ['v%d' % i for i in range(10)])
        e.run(2)
        e.w.crash('b0', host=True)
        e.restart('b0')
        e.run(4)
        got = e.read_all(0)
        e.run(20)
        self.assertEqual([v for _, v, _ in got], ['v%d' % i for i in range(10)])

    def test_a_leader_recovering_waits_for_a_follower_still_loading_its_log(self):
        # the leader's host dies, losing its unsynced log, while a follower's process restarts at the
        # same moment: the leader must take back the follower's acknowledged records, not an empty log
        e = Env()
        e.produce(0, ['v%d' % i for i in range(10)])
        e.run(2)
        e.w.crash('b0', host=True)
        e.w.crash('b1')
        e.w.crash('b2')
        for b in ('b1', 'b2'):  # the followers read their logs back slowly
            e.w.disk_profile({'latency': 0.05, 'iops': 100.0, 'bandwidth': 1e6}, host=b)
        e.restart('b0')
        e.restart('b1')
        e.restart('b2')
        e.run(10)
        got = e.read_all(0)
        e.run(30)
        self.assertEqual([v for _, v, _ in got], ['v%d' % i for i in range(10)])

    def test_recovery_cuts_a_torn_tail_so_the_files_hold_exactly_the_log(self):
        # Kafka syncs a log's directory only in the flush scheduled after a roll, so only a segment
        # whose name a roll made durable can come back torn; small segments make rolls frequent
        torn = 0
        for seed in range(8):
            e = Env(seed=seed, segment_bytes=300, posix=True)
            e.produce(0, ['v%02d' % i for i in range(30)], gap=0.02)
            e.run(3)
            e.w.crash('b1', host=True)
            e.restart('b1')
            e.produce(0, ['w%02d' % i for i in range(10)])
            e.run(10)
            b1 = e.brokers['b1']
            torn += b1.stats['torn_bytes']
            r = b1.parts[0]
            on_disk = []
            for seg in r.segments:
                on_disk += [json.loads(line) for line in e.w.disks['b1'].read(seg.path).split(b'\n')[:-1]]
            self.assertEqual(on_disk, r.records_from(r.start, 1 << 30, r.leo), seed)
            lead = e.brokers['b0'].parts[0]
            self.assertEqual(on_disk, lead.records_from(lead.start, 1 << 30, lead.leo), seed)
        self.assertGreater(torn, 0)

    def test_a_follower_ahead_of_a_restarted_leader_truncates_to_it(self):
        # b2 cannot fetch, so 'x' reaches b1 but is not acknowledged; the leader's host dies with 'x'
        # unsynced and restarts while b1 is cut off, so it takes back b2's shorter log; b1 then cuts 'x'
        e = Env()
        e.run(3)
        e.w.net.block('b0', 'b2')
        e.w.net.block('b2', 'b0')
        failed = []

        async def write():
            try:
                await e.producer.produce(0, 'x')
            except ProduceFailed:
                failed.append('x')
        e.go(e.dist, write())
        e.run(3.5)
        self.assertEqual(e.brokers['b1'].parts[0].leo, 1)
        e.w.crash('b0', host=True)
        e.w.net.heal()
        e.w.net.block('b0', 'b1')
        e.w.net.block('b1', 'b0')
        e.restart('b0')
        e.run(8)
        e.w.net.heal()
        e.run(60)
        lead, b1 = e.brokers['b0'].parts[0], e.brokers['b1'].parts[0]
        self.assertEqual(b1.records_from(0, 1 << 30, b1.leo), lead.records_from(0, 1 << 30, lead.leo))

    def test_a_down_follower_holds_writes_until_it_leaves_the_in_sync_set(self):
        # the record is appended at once but the watermark cannot pass it while b2 is in sync; the
        # leader answers REQUEST_TIMED_OUT at the request's 10 s timeout (Mimir sets it to the write
        # timeout), which is also the record's delivery timeout, so the producer fails it without a
        # retry; the record it was told failed becomes visible when b2 is dropped, 30 to 45 s after
        # b2's last fetch
        e = Env()
        e.run(3)  # the followers' first fetches meet a leader still starting, and back off a second
        e.w.crash('b2')
        crashed = e.w.now()
        failed, visible = [], []

        async def write():
            try:
                await e.producer.produce(0, 'late')
            except ProduceFailed:
                failed.append(e.w.now())
        e.go(e.dist, write())
        reader = e.w.node('reader')

        async def watch():
            c = Consumer(reader, LEADERS, 'g', 0)
            await c.start()
            while not visible:
                if await c.poll():
                    visible.append(e.w.now())
        e.go(reader, watch())
        e.run(60)
        self.assertEqual(len(failed), 1)
        self.assertAlmostEqual(failed[0] - crashed, 0.05 + 10.0, delta=0.01)
        self.assertGreaterEqual(visible[0] - crashed, 30.0)
        self.assertLessEqual(visible[0] - crashed, 45.0 + 0.6)

    def test_a_write_retried_after_a_reset_is_in_the_log_twice(self):
        # idempotence is disabled: the leader appended the batch, then its process died before answering;
        # the producer retries after the restart and the batch is appended again
        e = Env(latency=0.010)
        e.run(1)
        e.produce(0, ['once'])
        e.run(1.065)  # appended at 1.06; the followers' fetches answer it at 1.08
        e.w.crash('b0')
        e.restart('b0')
        e.run(10)
        self.assertEqual(len(e.out), 1)
        got = e.read_all(0)
        e.run(30)
        self.assertEqual([v for _, v, _ in got], ['once', 'once'])


class Fetch(unittest.TestCase):
    def test_a_long_poll_returns_when_data_arrives_and_otherwise_after_the_wait(self):
        e = Env()
        reader = e.w.node('reader')
        times = []

        async def poll():
            c = Consumer(reader, LEADERS, 'g', 0)
            await c.start()
            t0 = e.w.now()
            await c.poll()
            times.append(e.w.now() - t0)  # empty: the full 5 s
            t0 = e.w.now()
            await c.poll()
            times.append(e.w.now() - t0)
        e.go(reader, poll())

        async def later():
            await e.dist.sleep(8.0)
            await e.producer.produce(0, 'x')
        e.go(e.dist, later())
        e.run(20)
        self.assertAlmostEqual(times[0], 5.0, delta=0.01)
        self.assertLess(times[1], 8.0 - 5.0 + 0.1)  # the record arrived 3 s into the second poll

    def test_retention_deletes_whole_old_segments_and_the_consumer_restarts_at_the_new_start(self):
        e = Env(segment_bytes=500, retention_s=60.0)
        e.produce(0, ['r%03d' % i for i in range(60)], gap=1.0)
        e.run(400)
        b0 = e.brokers['b0']
        start, end = b0.offsets(0)
        self.assertGreater(start, 0)
        self.assertEqual(end, 60)
        self.assertIn(start, b0.segment_bases(0) + [end])  # a segment boundary
        got = e.read_all(0)
        e.run(420)
        self.assertEqual(got[0][0], start)


    def test_retention_keeps_an_old_record_while_its_segment_holds_a_newer_one(self):
        # retention looks at a segment's newest timestamp: older records ride along until it expires
        e = Env(segment_bytes=10 ** 6, roll_s=50.0, retention_s=210.0)
        e.produce(0, ['r%03d' % i for i in range(40)], gap=4.9)
        e.run(340)  # checks at 30 s and 330 s
        b0 = e.brokers['b0'].parts[0]
        first = b0.records_from(b0.start, 1 << 30, b0.leo)[0]
        self.assertGreater(b0.start, 0)
        self.assertLess(first[1], 330.0 - 210.0)

    def test_a_segment_rolls_when_its_records_span_the_roll_time(self):
        e = Env(segment_bytes=10 ** 6, roll_s=20.0)
        e.produce(0, ['r%03d' % i for i in range(60)], gap=1.0)
        e.run(120)
        segs = e.brokers['b0'].parts[0].segments
        self.assertGreaterEqual(len(segs), 3)
        for seg in segs:
            self.assertLessEqual(seg.max_ts - seg.first_ts, 20.0)

    def test_a_fetch_smaller_than_a_record_still_returns_one(self):
        e = Env()
        e.produce(0, ['abc', 'def', 'ghi'])
        e.run(3)
        reader = e.w.node('reader')
        got = []

        async def run():
            c = Consumer(reader, LEADERS, 'g', 0, fetch_max_bytes=1)
            await c.start()
            for _ in range(3):
                got.append([v for _, v, _ in await c.poll()])
        e.go(reader, run())
        e.run(10)
        self.assertEqual(got, [['abc'], ['def'], ['ghi']])


class Consume(unittest.TestCase):
    def test_a_restarted_consumer_rereads_at_most_one_commit_interval(self):
        rereads = []
        for seed in range(10):
            e = Env(seed=seed)
            # one writer waiting for each ack: 50 ms linger, the ack, 50 ms gap, about 9 records a second
            e.produce(0, ['v%d' % i for i in range(400)], gap=0.05)
            reader = e.w.node('reader')
            seen = []

            def main(rt):
                async def run():
                    c = Consumer(rt, LEADERS, 'g', 0)
                    await c.start()
                    while True:
                        for o, _, _ in await c.poll():
                            seen.append(o)
                            c.consumed(o)
                return run()
            e.go(reader, main(reader))
            e.run(8.0 + seed * 0.137)
            e.w.crash('reader')
            e.w.restart('reader', main)
            e.run(60)
            rereads.append(len(seen) - len(set(seen)))
            self.assertEqual(sorted(set(seen)), list(range(400)), seed)
        self.assertLessEqual(max(rereads), 11)  # ceil(1 s / 0.107 s) records committed late, plus one in hand
        self.assertGreater(statistics.mean(rereads), 0)

    def test_a_consumer_restarted_after_its_commit_rereads_nothing(self):
        e = Env()
        e.produce(0, ['v%d' % i for i in range(10)])
        e.run(2)
        reader = e.w.node('reader')
        seen = []

        def main(rt):
            async def run():
                c = Consumer(rt, LEADERS, 'g', 0)
                await c.start()
                while True:
                    for o, _, _ in await c.poll():
                        seen.append(o)
                        c.consumed(o)
            return run()
        e.go(reader, main(reader))
        e.run(5)
        e.w.crash('reader')
        e.w.restart('reader', main)
        e.run(15)
        self.assertEqual(seen, list(range(10)))

    def test_an_idle_consumer_stops_committing(self):
        e = Env()
        e.produce(0, ['v%d' % i for i in range(5)])
        reader = e.w.node('reader')

        async def run():
            c = Consumer(reader, LEADERS, 'g', 0)
            await c.start()
            while True:
                for o, _, _ in await c.poll():
                    c.consumed(o)
        e.go(reader, run())
        e.run(15)
        commits = [c[0] for c in e.w.recorder.calls if c[3] == 'log_commit']
        self.assertGreater(len(commits), 0)
        self.assertLess(max(commits), 5.0)  # Mimir commits only when the offset moved since the last

    def test_the_committer_fsyncs_first_and_commits_after_a_failed_fsync(self):
        # Mimir's partitionCommitter: NotifyPreCommit (the WAL fsync) runs before each commit, and a failed
        # one is logged and the commit goes on
        e = Env()
        e.produce(0, ['v%d' % i for i in range(5)])
        e.run(2)
        rt = e.w.node('reader')
        events = []

        async def pre_commit():
            events.append(('fsync', rt.monotonic()))
            if len(events) == 1:
                raise OSError('fsync failed')

        async def run():
            c = Consumer(rt, LEADERS, 'g', 0, pre_commit=pre_commit)
            await c.start()
            for o, _, _ in await c.poll():
                c.consumed(o)
            await rt.sleep(1.5)
            events.append(('committed', c.committed))
        e.go(rt, run())
        e.run(10)
        self.assertEqual(events[0][0], 'fsync')
        self.assertEqual(events[-1], ('committed', 4))
        self.assertEqual(sum(1 for k, _ in events if k == 'fsync'), 1)   # the offset moved once

    def test_last_produced_is_the_offset_before_the_end(self):
        e = Env()
        e.run(2)   # the brokers have read their logs back and lead
        rt = e.w.node('reader')
        got = []

        async def run():
            c = Consumer(rt, LEADERS, 'g', 0)
            got.append(await c.last_produced())
        e.go(rt, run())
        e.run(2.5)
        e.produce(0, ['a', 'b', 'c'])
        e.run(4)
        e.go(rt, run())
        e.run(5)
        self.assertEqual(got, [-1, 2])

    def test_a_stop_commits_the_last_consumed_offset(self):
        e = Env()
        e.produce(0, ['v%d' % i for i in range(5)])
        e.run(2)
        rt = e.w.node('reader')
        out = []

        async def run():
            c = Consumer(rt, LEADERS, 'g', 0, commit_interval=60.0)
            await c.start()
            for o, _, _ in await c.poll():
                c.consumed(o)
            await c.stop()
            out.append(c.committed)
            await rt.sleep(0.1)
            out.append((await c._call('log_committed', {'group': 'g'}, 2.0))['offset'])
        e.go(rt, run())
        e.run(5)
        self.assertEqual(out, [4, 4])

    def test_a_commit_below_the_log_start_resets_to_the_start(self):
        # the consumer was gone longer than the retention; its committed offset no longer exists
        e = Env(segment_bytes=500, retention_s=60.0)
        reader = e.w.node('reader')
        state = {}

        def main(rt):
            async def run():
                c = state['c'] = Consumer(rt, LEADERS, 'g', 0)
                await c.start()
                while True:
                    for o, _, _ in await c.poll():
                        state.setdefault('seen', []).append(o)
                        c.consumed(o)
            return run()
        e.produce(0, ['r%03d' % i for i in range(60)], gap=1.0)
        e.go(reader, main(reader))
        e.run(5)
        e.w.crash('reader')
        e.run(400)
        e.w.restart('reader', main)
        e.run(420)
        start = e.brokers['b0'].parts[0].start
        c = state['c']
        self.assertEqual(c.stats['resets'], 1)
        after = state['seen'][state['seen'].index(start):]
        self.assertEqual(after, list(range(start, 60)))
        self.assertGreater(c.stats['skipped'], 0)


class Determinism(unittest.TestCase):
    def test_a_log_run_is_identical_under_hash_seeds(self):
        out = []
        for hash_seed in ('0', '1'):
            env = dict(os.environ, PYTHONHASHSEED=hash_seed)
            out.append(subprocess.run([sys.executable, '-c', RUN], env=env, capture_output=True, text=True,
                                      check=True, cwd=HERE).stdout.split())
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][0]), 500)


HERE = os.path.dirname(os.path.abspath(__file__))
RUN = '''
import test_media_log as t
e = t.Env(seed=3, segment_bytes=400, retention_s=30.0)
e.w.net.drop_rate(0.02)
failed = []


async def write(partition, gap):
    for i in range(80):
        try:
            e.out.append(await e.producer.produce(partition, '%d-%d' % (partition, i)))
        except t.ProduceFailed:
            failed.append(i)
        await e.dist.sleep(gap)
e.go(e.dist, write(0, 0.3))
e.go(e.dist, write(1, 0.2))
got = e.read_all(1)
e.run(12)
e.w.crash('b1', host=True)
e.restart('b1')
e.run(400)
print(len(e.w.recorder.calls), len(got), len(failed), e.w.trace_hash())
'''


class RealMode(unittest.TestCase):
    def test_produce_and_fetch_over_real_sockets(self):
        with tempfile.TemporaryDirectory(prefix='cairn-log-') as base:
            cluster = RealCluster(base, seed=1)
            for b in ('b0', 'b1', 'b2'):
                rt = cluster.node(b)

                async def main(rt=rt):
                    LogBroker(rt, ASSIGNMENT, replica_fetch_wait_s=0.05)
                cluster.spawn(rt, main(), 'main')
            dist, reader = cluster.node('dist'), cluster.node('reader')
            out = []

            async def run():
                await dist.sleep(0.2)
                out.append(await Producer(dist, LEADERS).produce(0, 'real'))
                c = Consumer(reader, LEADERS, 'g', 0, fetch_max_wait=0.2)
                await c.start()
                out.append([v for _, v, _ in await c.poll()])
            cluster.spawn(dist, run(), 'run')
            cluster.run(30.0, until=lambda: len(out) == 2)
            cluster.close()
            self.assertEqual(cluster.errors, [])
            self.assertEqual(out, [0, ['real']])


if __name__ == '__main__':
    unittest.main()
