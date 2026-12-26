"""The distributor's write path to the log, as Mimir 3.2.7's distributor and writer run it.

Read from Mimir's `pkg/distributor/distributor.go` (`sendWriteRequestToBackends`, `sendWriteRequestToPartitions`,
`wrapPartitionsPushError`), `pkg/storage/ingest/writer.go` (`MultiWriteSync`), `config.go` (the migration flags),
`pkg/util/validation/limits.go` (the partition shard sizes) and franz-go's `ProduceSync`:
- a tenant's series go to the next ACTIVE partition clockwise from their token, within the tenant's write shard
  of the partition ring (the write shard size, clamped to the read shard size, or the read shard size when unset);
- every partition's records go out in one synchronous call, and the push is acknowledged only when the log
  acknowledged every record; a partition error is a 500;
- in the migration (dual write) ingesters and partitions are written in parallel and both must succeed;
  partition errors take precedence over the ingesters' answer unless ignored, so an ingester's 4xx is what
  the client hears when the log took the samples.

Run: python3 -m unittest discover -s tests -p test_distributor_ingest.py
"""
import unittest

import model_path  # noqa: F401
from tally.components.distributor import Distributor
from tally.components.ingester import Ingester
from tally.media.kv import ConsensusServer
from tally.media.log import LogBroker, Producer
from tally.media.overrides import ConfigMap, Overrides, RuntimeConfig
from tally.media.partition_ring import ACTIVE, INACTIVE, PENDING, PartitionRing, spread_minimizing_tokens
from tally.rt.api import RpcError, RpcTimeout, RpcUnavailable
from tally.rt.sim import World
from tally.series import http_status, series_token

BROKERS = ('b0', 'b1', 'b2')
# b0 and b1 lead; b2 only follows, so a b2 outage takes no partition down (leaders are fixed)
ASSIGNMENT = {p: (['b0', 'b1', 'b2'] if p % 2 == 0 else ['b1', 'b0', 'b2']) for p in range(4)}
LEADERS = {p: replicas[0] for p, replicas in ASSIGNMENT.items()}
LIMITS = {'ingestion_rate': 10_000, 'ingestion_burst_size': 200_000, 'ingestion_tenant_shard_size': 0,
          'ingestion_partitions_tenant_shard_size': 0, 'ingestion_partitions_tenant_write_shard_size': 0}


def entry(i, n=1, t=0):
    # a trailing label: FNV-32a tokens of labels that differ only in their last byte are neighbours
    return {'labels': [['__name__', 'm'], ['instance', 'i%d' % i], ['job', 'tally']], 'n': n, 't': t}


def ring_of(states):
    return PartitionRing({'partitions': {str(p): {'id': p, 'tokens': spread_minimizing_tokens(p), 'state': s,
                                                  'state_timestamp': 0} for p, s in states.items()},
                          'owners': {}})


class Fixed:
    """A partition ring watcher whose ring never changes."""

    def __init__(self, ring):
        self._ring = ring

    def ring(self):
        return self._ring


class Env:
    def __init__(self, states=None, tenants=None, ingesters=0, ingester_params=None, min_insync=1, seed=1,
                 slow=None, **params):
        self.w = World(seed=seed)
        self.w.writeback(phase=0.0)
        slow = slow or {}
        self.w.net.latency(lambda rng, src, dst: slow.get((src, dst), slow.get((dst, src), 0.001)))
        ConsensusServer(self.w.node('consul'))
        self.cm = ConfigMap(self.w, 'overrides', {'overrides': tenants or {}})
        self.w.run(until=12.0)
        self.brokers = {b: LogBroker(self.w.node(b), ASSIGNMENT, min_insync_replicas=min_insync) for b in BROKERS}
        self.ings = {'ing%d' % i: Ingester(self.w.node('ing%d' % i), kv='consul', **(ingester_params or {}))
                     for i in range(ingesters)}
        self.ring = ring_of(states or {p: ACTIVE for p in range(4)})
        rt = self.w.node('dist')
        self.cm.mount('dist')
        self.dist = None

        async def main():
            config = RuntimeConfig(rt)
            await config.start()
            self.dist = Distributor(rt, 'consul', overrides=Overrides(config, LIMITS), ingest=Producer(rt, LEADERS),
                                    partitions=Fixed(self.ring), **params)
        rt.spawn(main(), 'main')
        self.client = self.w.node('client')
        self.answers = []
        self.w.run(until=30.0)

    def push(self, series, tenant='t1'):
        async def go():
            start = self.client.monotonic()
            try:
                await self.client.rpc('dist', 'push', {'tenant': tenant, 'series': series}, 60.0)
                status = 200
            except RpcError as e:
                status = http_status(e)
            except (RpcTimeout, RpcUnavailable):
                status = 'down'
            self.answers.append((status, self.client.monotonic() - start))
        self.client.spawn(go(), 'push')

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def records(self, p):
        """What the partition's leader holds, as (tenant, series) per record."""
        part = self.brokers[LEADERS[p]].parts[p]
        return [rec[2] for rec in part.records_from(0, 1 << 30, part.leo)]

    def series_in(self, p):
        return [e for rec in self.records(p) for e in rec['series']]


class Partitions(unittest.TestCase):
    def test_series_go_to_the_active_partitions_of_the_tenants_shard(self):
        states = {0: ACTIVE, 1: PENDING, 2: ACTIVE, 3: INACTIVE}
        env = Env(states=states)
        series = [entry(i) for i in range(40)]
        env.push(series)
        env.run(40)
        self.assertEqual(env.answers[0][0], 200)
        self.assertLess(env.answers[0][1], 0.050)   # ProduceSync skips the 50 ms linger
        self.assertEqual(env.records(1) + env.records(3), [])
        ring = ring_of(states)
        for p in (0, 2):
            want = [e for e in series if ring.active_partition_for_key(series_token('t1', e['labels'])) == p]
            self.assertEqual(env.series_in(p), want)
            self.assertEqual(len(env.records(p)), 1)   # one record per partition per push
            self.assertEqual(env.records(p)[0]['tenant'], 't1')

    def test_the_partition_shard_follows_the_overrides_file(self):
        env = Env(tenants={'small': {'ingestion_partitions_tenant_shard_size': 1},
                           'narrow': {'ingestion_partitions_tenant_shard_size': 3,
                                      'ingestion_partitions_tenant_write_shard_size': 2},
                           'clamped': {'ingestion_partitions_tenant_shard_size': 1,
                                       'ingestion_partitions_tenant_write_shard_size': 3}})
        series = [entry(i) for i in range(60)]
        for tenant in ('small', 'narrow', 'clamped', 'everyone'):
            env.push(series, tenant=tenant)
        env.run(40)
        self.assertEqual([a[0] for a in env.answers], [200] * 4)
        used = {t: {p for p in range(4) for rec in env.records(p) if rec['tenant'] == t}
                for t in ('small', 'narrow', 'clamped', 'everyone')}
        self.assertEqual(used['small'], set(env.ring.shuffle_shard('small', 1).partition_ids()))
        self.assertEqual(used['narrow'], set(env.ring.shuffle_shard('narrow', 2).partition_ids()))
        self.assertEqual(len(used['narrow']), 2)
        self.assertEqual(used['clamped'], set(env.ring.shuffle_shard('clamped', 1).partition_ids()))
        self.assertEqual(used['everyone'], {0, 1, 2, 3})

    def test_a_push_is_acknowledged_only_when_every_partition_acknowledged(self):
        # the link between the distributor and b1, which leads partitions 1 and 3, takes 0.5 s each way: the push
        # answers only after the slowest partition, though partitions 0 and 2 answered within milliseconds
        env = Env(slow={('dist', 'b1'): 0.5})
        env.push([entry(i) for i in range(40)])
        env.run(40)
        self.assertEqual(env.answers[0][0], 200)
        self.assertGreater(env.answers[0][1], 1.0)
        self.assertTrue(all(env.records(p) for p in range(4)))

    def test_a_follower_down_fails_pushes_until_the_leader_drops_it(self):
        # acks from all in-sync replicas: with b2 down and still in sync, a produce waits at the leader and is
        # answered at the 10 s write timeout, before replica.lag.time.max.ms (30 s, checked every 15 s) drops b2;
        # pushes fail with 500 until then, and succeed after
        env = Env(remote_timeout=5.0)
        env.w.crash('b2')
        env.push([entry(i) for i in range(40)])
        env.run(90)
        env.push([entry(i) for i in range(40, 80)])
        env.run(120)
        (early, waited), (late, _) = env.answers
        self.assertEqual(early, 500)
        self.assertGreater(waited, 5.0)   # the request in flight outlives the push's 5 s context
        self.assertEqual(late, 200)

    def test_a_refused_produce_is_never_acknowledged(self):
        # Review Focus 3: two brokers down with min.insync.replicas 2; every partition's leader refuses or is
        # gone, and the answer is a 5xx, never a 200
        env = Env(min_insync=2, remote_timeout=5.0)
        env.w.crash('b1')
        env.w.crash('b2')
        env.push([entry(i) for i in range(40)])
        env.run(120)
        status = env.answers[0][0]
        self.assertIsInstance(status, int)
        self.assertGreaterEqual(status, 500)

    def test_no_active_partition_is_a_500(self):
        env = Env(states={0: PENDING, 1: PENDING})
        env.push([entry(0)])
        env.run(40)
        self.assertEqual(env.answers[0][0], 500)


class DualWrite(unittest.TestCase):
    def test_dual_write_fails_on_a_partition_error_unless_ignored(self):
        for ignore, want in ((False, 500), (True, 200)):
            env = Env(ingesters=3, send_to_ingesters=True, ignore_ingest_errors=ignore, remote_timeout=5.0,
                      replication_factor=3)
            env.w.crash('b0', host=True)
            env.w.crash('b1', host=True)
            env.w.crash('b2', host=True)
            env.push([entry(i) for i in range(10)])
            env.run(90)
            self.assertEqual(env.answers[0][0], want, ignore)

    def test_dual_write_returns_the_ingesters_refusal_though_kafka_kept_the_samples(self):
        env = Env(ingesters=3, send_to_ingesters=True, replication_factor=3,
                  ingester_params={'max_series_per_user': 0})
        series = [entry(i) for i in range(10)]
        env.push(series)
        env.run(60)
        self.assertEqual(env.answers[0][0], 400)
        held = sorted((e for p in range(4) for e in env.series_in(p)), key=lambda e: e['labels'])
        self.assertEqual(held, sorted(series, key=lambda e: e['labels']))

    def test_a_partition_error_takes_precedence_over_an_ingester_refusal(self):
        env = Env(ingesters=3, send_to_ingesters=True, replication_factor=3, remote_timeout=5.0,
                  ingester_params={'max_series_per_user': 0})
        for b in BROKERS:
            env.w.crash(b, host=True)
        env.push([entry(i) for i in range(10)])
        env.run(90)
        self.assertEqual(env.answers[0][0], 500)

    def test_the_migration_wait_bounds_the_partition_write(self):
        # -ingest-storage.migration.ingest-storage-max-wait-time: with it set, the partition write gets its own,
        # shorter deadline. The brokers' processes are down, so each produce is refused at once and retried
        # after franz-go's backoff; the records fail at the first failure past the deadline
        answers = {}
        for wait in (0.0, 1.0):
            env = Env(ingesters=3, send_to_ingesters=True, replication_factor=3, ingest_max_wait=wait,
                      remote_timeout=5.0)
            for b in BROKERS:
                env.w.crash(b)
            env.push([entry(i) for i in range(10)])
            env.run(90)
            answers[wait] = env.answers[0]
        self.assertEqual(answers[1.0][0], 500)
        self.assertEqual(answers[0.0][0], 500)
        self.assertLess(answers[1.0][1], 3.0)
        self.assertGreater(answers[0.0][1], 5.0)


if __name__ == '__main__':
    unittest.main()
