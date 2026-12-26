"""What each medium exports about its inside, under the names its real exporter uses.

The names follow dskit (ring, memberlist KV, Consul KV client, cache client), Mimir's ingest storage
(writer and reader), memcached's stats and Kafka's broker gauges. Each test checks a value against what
happened, and the moment it is exported where that moment is part of the behaviour: dskit's ring
client recomputes its gauges only when the watched ring changes.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
import test_media_gossip
import test_media_log
import test_media_ring
from tally.media.cache import CacheClient, CacheServer
from tally.media.kv import ConsensusClient, ConsensusServer
from tally.media.log import Consumer, ProduceFailed, Producer
from tally.rt.sim import World

LEADERS = test_media_log.LEADERS


def samples(w, name, node=None, **labels):
    """(time, value) for every sample of a metric, optionally from one node and with given labels."""
    return [(t, v) for t, n, m, lab, v in w.recorder.metrics
            if m == name and (node is None or n == node) and all(lab.get(k) == x for k, x in labels.items())]


def last(w, name, node=None, **labels):
    got = samples(w, name, node, **labels)
    return got[-1][1] if got else None


class RingMetrics(unittest.TestCase):
    def test_a_dead_member_turns_unhealthy_only_when_the_ring_next_changes(self):
        # dskit's updateRingMetrics runs on a watched change; health is judged at that moment
        e = test_media_ring.Env('consul', n=3)
        e.run(30)
        e.w.crash('d2')
        e.run(150)
        bad = samples(e.w, 'ring_members', 'd0', state='Unhealthy')
        active = samples(e.w, 'ring_members', 'd0', state='ACTIVE')
        self.assertEqual(bad[-1][1], 1)
        self.assertEqual(active[-1][1], 2)
        first_bad = next(t for t, v in bad if v == 1)
        last_beat = max(t for t, v in samples(e.w, 'ring_heartbeat', 'd2'))
        self.assertGreater(first_bad - last_beat, 60.0)
        # it shows at a heartbeat written by a live member, not when the timeout passes
        beats = [t for t, _ in samples(e.w, 'ring_heartbeat', 'd0') + samples(e.w, 'ring_heartbeat', 'd1')]
        self.assertLess(min(abs(first_bad - b) for b in beats), 0.1)
        self.assertEqual(last(e.w, 'ring_tokens_total', 'd0'), 3 * 128)

    def test_the_oldest_timestamp_shows_heartbeat_age(self):
        # d2 dies after its 30 s heartbeat, d1 after its 45 s one: both Unhealthy, d2 the older
        e = test_media_ring.Env('consul', n=3)
        e.run(31)
        e.w.crash('d2')
        e.run(46)
        e.w.crash('d1')
        e.run(150)
        t, oldest = samples(e.w, 'ring_oldest_member_timestamp', 'd0', state='Unhealthy')[-1]
        dead = {n: e.ring['d0'].ring.desc['ingesters'][n]['timestamp'] for n in ('d1', 'd2')}
        self.assertLess(dead['d2'], dead['d1'])
        self.assertEqual(oldest, dead['d2'])
        self.assertEqual(last(e.w, 'ring_members', 'd0', state='Unhealthy'), 2)
        t, active = samples(e.w, 'ring_oldest_member_timestamp', 'd0', state='ACTIVE')[-1]
        self.assertLessEqual(t - active, 15.0 + 1.0)
        self.assertEqual(last(e.w, 'ring_oldest_member_timestamp', 'd0', state='LEAVING'), 0)


class GossipMetrics(unittest.TestCase):
    def test_members_health_score_queues_and_store(self):
        w, names, nodes = test_media_gossip.cluster(2, n=8)
        w.run(until=20)

        async def put():
            await nodes['n1'].cas('k', lambda v: (w.now(), 'x'))
        w.nodes['n1'].spawn(put(), 'put')
        w.run(until=25)
        local = samples(w, 'memberlist_client_messages_in_broadcast_queue', 'n1', queue='local')
        t_queued = next(t for t, v in local if v > 0)
        t_empty = next(t for t, v in local if t > t_queued and v == 0)
        self.assertLess(t_empty - t_queued, 0.6)  # four transmissions, three a gossip round
        self.assertEqual(last(w, 'memberlist_client_cluster_members_count', 'n0'), 8)
        self.assertEqual(last(w, 'memberlist_client_kv_store_count', 'n5'), 1)
        test_media_gossip.isolate(w, names, 'n3')
        w.run(until=60)
        w.end()
        self.assertEqual(w.errors, [])
        self.assertGreater(max(v for _, v in samples(w, 'memberlist_client_cluster_node_health_score', 'n3')), 0)
        self.assertLess(last(w, 'memberlist_client_cluster_members_count', 'n0'), 8)


class KvMetrics(unittest.TestCase):
    def test_request_durations_carry_operation_and_status(self):
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(w.node('consul'))
        rt = w.node('c')
        client = ConsensusClient(rt, 'consul', cas_retry_delay=0.0, max_cas_retries=2)
        w.run(until=12)
        out = []

        async def run():
            await client.cas('k', lambda v: 1)
            out.append(await client.get('k'))
            w.crash('consul')
            try:
                await client.cas('k', lambda v: 2)
            except Exception as err:  # noqa: BLE001
                out.append(type(err).__name__)
        rt.spawn(run(), 'run')
        w.run(until=30)
        w.end()
        self.assertEqual(w.errors, [])
        self.assertEqual(out, [1, 'CasFailed'])
        ok = samples(w, 'kv_request_duration_seconds', 'c', operation='CAS', status_code='200')
        self.assertEqual(len(ok), 1)
        self.assertGreater(ok[0][1], 0.002)  # a read and a write, each a round trip
        self.assertEqual(len(samples(w, 'kv_request_duration_seconds', 'c', operation='GET', status_code='200')), 1)
        self.assertEqual(len(samples(w, 'kv_request_duration_seconds', 'c', operation='CAS', status_code='500')), 1)


class CacheMetrics(unittest.TestCase):
    def test_server_bytes_and_client_hit_counts(self):
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.0005)
        server = CacheServer(w.node('cache-0'), memory=64 * 1024 * 1024)
        q = w.node('q')
        client = CacheClient(q, ['cache-0'])

        async def run():
            client.set_async('a', b'x' * 100, 60)
            client.set_async('b', b'y' * 300, 60)
            await q.sleep(0.1)
            await client.get_multi(['a', 'b', 'c'])
        q.spawn(run(), 'run')
        w.run(until=5)
        w.end()
        self.assertEqual(w.errors, [])
        self.assertEqual(last(w, 'memcached_bytes', 'cache-0'), sum(it.size for it in server.items.values()))
        self.assertEqual(sum(v for _, v in samples(w, 'cache_requests_total', 'q')), 3)
        self.assertEqual(sum(v for _, v in samples(w, 'cache_hits_total', 'q')), 2)


class LogMetrics(unittest.TestCase):
    def test_broker_end_offset_size_and_under_replication(self):
        e = test_media_log.Env()
        e.produce(0, ['v%d' % i for i in range(5)])
        e.run(3)
        self.assertEqual(last(e.w, 'kafka_log_end_offset', 'b0', partition=0), 5)
        size = sum(seg.bytes for seg in e.brokers['b0'].parts[0].segments)
        self.assertEqual(last(e.w, 'kafka_log_size_bytes', 'b0', partition=0), size)
        self.assertEqual(last(e.w, 'kafka_under_replicated_partitions', 'b0'), 0)
        e.w.crash('b2')
        e.run(60)
        self.assertEqual(last(e.w, 'kafka_under_replicated_partitions', 'b0'), 1)  # it leads partition 0

    def test_the_writer_buffer_rises_falls_and_rejects_past_its_limit(self):
        e = test_media_log.Env()
        e.producer = Producer(e.dist, LEADERS, max_buffered_bytes=40)
        out = []

        async def write(v):
            try:
                out.append(await e.producer.produce(0, v))
            except ProduceFailed as err:
                out.append(str(err))
        for v in ('a' * 10, 'b' * 10, 'c' * 30):
            e.go(e.dist, write(v))
        e.run(3)
        self.assertIn('max buffered', ' '.join(map(str, out)))
        self.assertEqual(sorted(o for o in out if isinstance(o, int)), [0, 1])
        buffered = [v for _, v in samples(e.w, 'writer_buffered_produce_bytes', 'dist')]
        self.assertEqual(max(buffered), 24)  # two 12-byte records (JSON length) in flight together
        self.assertEqual(buffered[-1], 0)

    def test_the_reader_receive_delay_carries_the_clock_offset(self):
        # Mimir measures it against the record timestamp, which the writer's clock stamped: the same
        # run with the reader's clock 2 s ahead reports every delay 2 s longer
        def run(offset):
            e = test_media_log.Env()
            if offset:
                e.w.set_clock('reader', offset=offset, drift=0.0)
            e.produce(0, ['v%d' % i for i in range(3)])
            reader = e.w.node('reader')

            async def read():
                c = Consumer(reader, LEADERS, 'g', 0)
                await c.start()
                while True:
                    for o, _, _ in await c.poll():
                        c.consumed(o)
            e.go(reader, read())
            e.run(5)
            return e, [v for _, v in samples(e.w, 'reader_receive_delay_seconds', 'reader')]
        _, plain = run(0.0)
        e, skewed = run(2.0)
        self.assertEqual(len(plain), 3)
        for a, b in zip(plain, skewed):
            self.assertGreater(a, 0.0)
            self.assertAlmostEqual(b - a, 2.0, places=9)
        self.assertEqual(last(e.w, 'reader_last_consumed_offset', 'reader'), 2)
        self.assertEqual(last(e.w, 'reader_last_committed_offset', 'reader'), 2)

if __name__ == '__main__':
    unittest.main()
