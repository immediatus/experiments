"""Cairn v2's acceptance scenarios: each states what its source says and what the model adds.

The numbers these runs produce are findings for the design note, not gates: the assertions pin the
mechanism, and `FINDINGS` collects the measured values (stop rule: a scenario that runs is done).

The scenarios run v2's read path (Consul, the bucket, a compactor, three store-gateways, a querier) with
blocks shipped as the ingesters ship them: chunks, index, meta.json last. Block times lie a day in the
past, so the store-gateways load them at once (their minimum time is older than 10 h).

Run: python3 -m unittest discover -s tests -p test_v2_scenarios.py
"""
import json
import unittest
import zlib

import model_path  # noqa: F401
from cairn import blockfmt
from cairn.components.compactor import Compactor
from cairn.components.querier import Querier
from cairn.components.store_gateway import StoreGateway
from cairn.media.bucket import BucketClient, BucketServer
from cairn.media.kv import ConsensusServer
from cairn.rt.api import RpcError
from cairn.rt.sim import World

FINDINGS: dict[str, dict] = {}
H = 3600 * 1000
LAB = [['__name__', 'm'], ['pod', 'p']]
RANGE = (-26 * H, -24 * H - 1)  # the shipped blocks' range: queried through the store path only


def ulid(k):
    return '%032X' % (k * 0x9E3779B97F4A7C15 % 2 ** 128)


class Path:
    """v2's read path in one World. `ship` uploads a block as an ingester's shipper does."""

    def __init__(self, seed=1, compactor=None, querier=None, store_gateways=3, sg=None):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        self.server = BucketServer(self.w.node('s3'))
        self.shipper = self.w.node('shipper')
        self.bucket = BucketClient(self.shipper, 's3', 30.0, attempts=10)
        self.w.run(until=12.0)  # Consul has a leader
        self.cparams = compactor or {}
        self.c = None
        self.start_compactor()
        self.sgs = {}
        self.asked = []  # (time, store-gateway, blocks)
        for i in range(1, store_gateways + 1):
            name = 'sg%d' % i
            self.w.configure_memory(name)
            self.sgs[name] = StoreGateway(self.w.node(name), 'consul', 's3', instance_id=name, **(sg or {}))
            handler = self.w.nodes[name].handler('store_series')

            async def watch(caller, p, name=name, handler=handler):
                self.asked.append((self.w.now(), name, sorted(p['blocks'])))
                return await handler(caller, p)
            self.w.nodes[name].serve('store_series', watch)
        self.q = Querier(self.w.node('q1'), 'consul', 's3', store_gateways=True, **(querier or {}))
        self.answers = []  # (time, 'ok' | error text, {series key: timestamps})

    def start_compactor(self):
        if 'compactor1' in self.w.nodes:
            async def main(rt):
                self.c = Compactor(rt, bucket='s3', **self.cparams)
            self.w.restart('compactor1', main)
        else:
            self.c = Compactor(self.w.node('compactor1'), bucket='s3', **self.cparams)

    def ship(self, at, uid, series, rng=RANGE):
        async def go():
            await self.shipper.sleep(at - self.shipper.monotonic())
            body = {'samples': sum(n * len(ts) for _, n, ts in series), 'series': series}
            d = 't1/%s/' % uid
            index, chunks = blockfmt.write(series)
            await self.bucket.put(d + 'chunks/000001', chunks)
            await self.bucket.put(d + 'index', index)
            meta = {'ulid': uid, 'tenant': 't1', 'min_t': rng[0], 'max_t': rng[1] + 1, 'level': 1, 'sources': [uid],
                    'samples': body['samples'], 'series': len(series), 'bytes': 0}
            await self.bucket.put(d + 'meta.json', json.dumps(meta).encode())
        self.shipper.spawn(go(), 'ship')

    def probe(self, start, every, until, rng=RANGE):
        """A reader: one query of `rng` every `every` seconds from `start` to `until`."""
        rt = self.w.node('probe') if 'probe' not in self.w.nodes else self.w.nodes['probe']

        async def one():
            t = self.w.now()
            try:
                out = await rt.rpc('q1', 'query', {'tenant': 't1', 'matchers': {}, 'start': rng[0], 'end': rng[1]}, 120.0)
            except RpcError as e:
                self.answers.append((t, str(e), {}))
                return
            self.answers.append((t, 'ok', {json.dumps(lab): ts for lab, _, ts in out['series']}))

        async def loop():
            await rt.sleep(start - rt.monotonic())
            while rt.monotonic() <= until:
                rt.spawn(one(), 'probe.query')
                await rt.sleep(every)
        rt.spawn(loop(), 'probe')

    def metric_times(self, name, node=None):
        return [t for t, n, m, _, _ in self.w.recorder.metrics if m == name and (node is None or n == node)]

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors


def replicas(e, at=20.0):
    """Three ingesters' blocks of one 2 h range, as replication leaves them: the same series, one replica
    missing a sample the others hold."""
    full = list(range(RANGE[0], RANGE[1], 15000))
    e.ship(at, ulid(1), [[LAB, 1, full]])
    e.ship(at, ulid(2), [[LAB, 1, full]])
    e.ship(at, ulid(3), [[LAB, 1, full[:-1]]])
    return {json.dumps(LAB): full}


class Scenarios(unittest.TestCase):
    def test_v1_querier_bucket_cost_grows_with_blocks_and_v2s_does_not(self):
        """Spec Section 4, row v2: "querier memory grows with the bucket, and old blocks become too many".
        Mimir's querier reads one bucket index per tenant and asks store-gateways for series; Cortex 1.0's
        (Cairn v1's) lists the bucket on every sync and fetches every block's chunks itself. The model
        measures both against the number of blocks."""
        rows = []
        for n in (10, 100, 400):
            row = {'blocks': n}
            for version in (1, 2):
                w = World(seed=1)
                w.net.latency(lambda rng, src, dst: 0.001)
                ConsensusServer(w.node('consul'))
                BucketServer(w.node('s3'))
                sh = w.node('shipper')
                b = BucketClient(sh, 's3', 30.0, attempts=10)

                async def fill(b=b, n=n):
                    await sh.sleep(12.0)
                    blocks = []
                    for k in range(n):
                        uid, d = ulid(k + 1), 't1/%s/' % ulid(k + 1)
                        index, chunks = blockfmt.write([[LAB, 1, [RANGE[0]]]])
                        await b.put(d + 'chunks/000001', chunks)
                        await b.put(d + 'index', index)
                        await b.put(d + 'meta.json', json.dumps({'ulid': uid, 'tenant': 't1', 'min_t': RANGE[0],
                                                                 'max_t': RANGE[1] + 1, 'level': 1}).encode())
                        blocks.append({'block_id': uid, 'min_time': RANGE[0], 'max_time': RANGE[1] + 1,
                                       'uploaded_at': 0, 'compaction_level': 1})
                    while True:  # the compactor's cleaner rewrites the index every 15 minutes
                        idx = {'version': 2, 'blocks': blocks, 'block_deletion_marks': [], 'updated_at': int(sh.wall())}
                        await b.put('t1/bucket-index.json.gz', zlib.compress(json.dumps(idx).encode()))
                        await sh.sleep(900.0)
                sh.spawn(fill(), 'fill')
                w.run(until=12.0 + 4 * n + 30)
                if version == 2:
                    for i in (1, 2, 3):
                        StoreGateway(w.node('sg%d' % i), 'consul', 's3', instance_id='sg%d' % i)
                q = Querier(w.node('q1'), 'consul', 's3', store_gateways=(version == 2))
                got = []

                async def ask(q=q):
                    got.append(await sh.rpc('q1', 'query', {'tenant': 't1', 'matchers': {}, 'start': RANGE[0],
                                                            'end': RANGE[1]}, 300.0))
                w.run(until=w.now() + 60)
                sh.spawn(ask(), 'warm-up')  # v1: the first sync is done; v2: the first query reads the index
                w.run(until=w.now() + 60)
                after_start = q.bucket.stats['attempts']
                w.run(until=w.now() + 3 * 900)  # three sync periods
                per_sync = (q.bucket.stats['attempts'] - after_start) / 3
                before = q.bucket.stats['attempts']
                sh.spawn(ask(), 'ask')
                w.run(until=w.now() + 60)
                w.end()
                self.assertEqual(w.errors, [])
                self.assertEqual(len(got), 2)
                self.assertEqual(len(got[1]['series']), 1)
                row['v%d_start_requests' % version] = after_start
                row['v%d_requests_per_sync' % version] = per_sync
                row['v%d_querier_bucket_requests_per_query' % version] = q.bucket.stats['attempts'] - before
            rows.append(row)
        self.assertLess(rows[0]['v1_start_requests'], rows[1]['v1_start_requests'])
        self.assertLess(rows[1]['v1_start_requests'], rows[2]['v1_start_requests'])
        self.assertLess(rows[0]['v1_requests_per_sync'], rows[2]['v1_requests_per_sync'])
        self.assertEqual(rows[0]['v1_querier_bucket_requests_per_query'], 10)
        self.assertEqual(rows[2]['v1_querier_bucket_requests_per_query'], 400)
        for r in rows:  # v2's querier: one index read per tenant, re-read every 15 min, and no block read
            self.assertEqual(r['v2_start_requests'], 1)
            self.assertEqual(r['v2_requests_per_sync'], 1)
            self.assertEqual(r['v2_querier_bucket_requests_per_query'], 0)
        FINDINGS['bucket_cost'] = {'rows': rows}

    def test_a_compactor_down_for_an_hour_fails_every_store_query(self):
        """Mimir #3708: with the compactor down, the bucket index ages; past
        -blocks-storage.bucket-store.bucket-index.max-stale-period (1 h) every query touching the store fails,
        though bucket and store-gateways are healthy. The model measures the onset after the compactor
        stops and the recovery after it returns."""
        e = Path()
        replicas(e)
        e.run(2 * 3600)
        writes = e.metric_times('cortex_bucket_index_last_successful_update_timestamp_seconds', 'compactor1')
        stopped = e.w.now()
        e.w.crash('compactor1')
        e.probe(stopped + 1, 60.0, stopped + 3 * 3600)
        e.run(stopped + 2 * 3600)
        loaded = {n: sg.loaded('t1') for n, sg in e.sgs.items()}
        e.start_compactor()
        e.run(stopped + 3 * 3600 + 60)
        last_write = max(t for t in writes if t <= stopped)
        failed = [t for t, outcome, _ in e.answers if outcome != 'ok']
        self.assertTrue(failed)
        self.assertTrue(all('bucket index is too old' in o for _, o, _ in e.answers if o != 'ok'))
        onset, last = min(failed), max(failed)
        self.assertGreaterEqual(onset, last_write + 3600)
        self.assertLess(onset, last_write + 3600 + 60 + 1)
        between = [o for t, o, _ in e.answers if onset <= t <= stopped + 2 * 3600]
        self.assertTrue(all(o != 'ok' for o in between))  # every store query fails
        self.assertTrue(all(loaded.values()))  # while every store-gateway still serves its blocks
        self.assertEqual(e.answers[-1][1], 'ok')
        FINDINGS['stale_index'] = {'onset_after_stop_s': round(onset - stopped), 'last_index_before_stop_s':
                                   round(stopped - last_write), 'failed_queries': len(failed),
                                   'recovered_after_restart_s': round(last - (stopped + 2 * 3600) + 60)}

    def test_compaction_handover_at_defaults_loses_and_doubles_nothing(self):
        """Thanos #564: a store that dropped compacted sources before it loaded their output answered with a
        gap; deletion marks with a delay (Thanos #1528, Mimir's defaults 50 min / 1 h / 12 h) close it. The
        model runs one first-level compaction of three replica blocks from upload to the sources' deletion,
        querying every minute."""
        e = Path()
        expected = replicas(e)
        e.probe(3600, 60.0, 15 * 3600)
        e.run(15 * 3600 + 120)
        marked = e.metric_times('cortex_compactor_blocks_marked_for_deletion_total', 'compactor1')
        self.assertEqual(len(marked), 3)
        self.assertEqual(sorted(k for k in e.server._index if k.startswith('t1/') and k.endswith('/meta.json')
                                and k.split('/')[1] in (ulid(1), ulid(2), ulid(3))), [])  # sources deleted
        bad = [(t, o) for t, o, got in e.answers if o != 'ok' or got != expected]
        self.assertEqual(bad, [])
        both = [t for t, _, blocks in e.asked if any(u in blocks for u in (ulid(1), ulid(2), ulid(3)))
                and any(u not in (ulid(1), ulid(2), ulid(3)) for u in blocks)]
        reads = {}
        for t, _, blocks in e.asked:
            reads.setdefault(round(t), set()).update(blocks)
        FINDINGS['handover'] = {'queries': len(e.answers), 'failed_or_incomplete': 0,
                                'marked_at_s': round(min(marked)),
                                'requests_reading_sources_and_output': len(both),
                                'max_blocks_per_query': max(len(b) for b in reads.values())}

    def test_a_deletion_delay_below_the_store_gateway_keep_window_fails_queries(self):
        """Mimir validates the querier's mark delay (50 min) against the store-gateway's (1 h) and the sync
        interval, but not against -compactor.deletion-delay. Thanos discussion #6445's symptom is "The
        specified key does not exist". The model sets the deletion delay to 30 minutes."""
        e = Path(compactor={'deletion_delay': 1800.0})
        expected = replicas(e)
        e.probe(3600, 60.0, 4 * 3600)
        e.run(4 * 3600 + 120)
        marked = min(e.metric_times('cortex_compactor_blocks_marked_for_deletion_total', 'compactor1'))
        failed = [(t, o) for t, o, _ in e.answers if o != 'ok']
        self.assertTrue(failed)
        self.assertTrue(all('consistency check failed' in o for _, o in failed))
        self.assertTrue(all(marked + 1800 < t <= marked + 3000 + 60 for t, _ in failed))
        self.assertTrue(all(got == expected for t, o, got in e.answers if o == 'ok'))
        # how many queries fail depends on when the querier re-reads the index after the deletion: an ensemble
        ensemble = []
        for seed in range(2, 8):
            f = Path(seed=seed, compactor={'deletion_delay': 1800.0})
            replicas(f)
            f.probe(3600, 60.0, 4 * 3600)
            f.run(4 * 3600 + 120)
            ensemble.append(sum(1 for _, o, _ in f.answers if o != 'ok'))
        FINDINGS['short_deletion_delay'] = {'failed_queries': len(failed),
                                            'first_failure_after_mark_s': round(min(t for t, _ in failed) - marked),
                                            'last_failure_after_mark_s': round(max(t for t, _ in failed) - marked),
                                            'ensemble_failed_queries_by_seed_2_to_7': ensemble}

    def test_a_late_bucket_index_makes_new_blocks_fail_the_consistency_check(self):
        """Mimir #9924: the consistency check's grace (3 x 15 min) runs from the block's upload, not from
        when the index first lists it. The model delays the index: the compactor is down when a block is
        uploaded and back 47 minutes later; a query sent as soon as the new index lands fails until a
        store-gateway owning the block syncs. An ensemble measures the same outage with a querier serving
        all along, whose cached index is re-read only every 15 minutes."""
        e = Path()
        e.run(1000)
        written = e.metric_times('cortex_bucket_index_last_successful_update_timestamp_seconds', 'compactor1')
        e.w.crash('compactor1')
        down = e.w.now()
        e.ship(down + 60, ulid(7), [[LAB, 1, [RANGE[0]]]])
        e.run(down + 47 * 60)
        e.start_compactor()
        while len(e.metric_times('cortex_bucket_index_last_successful_update_timestamp_seconds', 'compactor1')) == len(written):
            e.run(e.w.now() + 0.5)
        self.assertEqual([n for n, sg in e.sgs.items() if ulid(7) in sg.loaded('t1')], [])
        e.probe(e.w.now(), 30.0, e.w.now() + 1800)
        e.run(e.w.now() + 1800 + 60)
        failed = [t for t, o, _ in e.answers if o != 'ok']
        self.assertTrue(failed)
        self.assertEqual(failed[0], e.answers[0][0])
        self.assertTrue(all('consistency check failed' in o for _, o, _ in e.answers if o != 'ok'))
        self.assertEqual(e.answers[-1][1], 'ok')
        first_ok = min(t for t, o, _ in e.answers if o == 'ok')
        synced = [t for t in e.metric_times('cortex_storegateway_bucket_sync_total') if failed[0] < t <= first_ok]
        self.assertTrue(synced)  # a store-gateway synced in between, and loaded the block
        window = max(failed) - min(failed) + 30
        # the ensemble: a querier and probe running all along, seeds 1-6
        ensemble = []
        for seed in range(1, 7):
            f = Path(seed=seed)
            f.probe(900, 30.0, 6000)
            f.run(1000)
            f.w.crash('compactor1')
            t0 = f.w.now()
            f.ship(t0 + 60, ulid(7), [[LAB, 1, [RANGE[0]]]])
            f.run(t0 + 47 * 60)
            f.start_compactor()
            f.run(6000 + 60)
            ensemble.append(sum(1 for t, o, _ in f.answers if o != 'ok' and t > t0 + 47 * 60))
        FINDINGS['late_index'] = {'failing_window_s': round(window), 'failed_queries': len(failed),
                                  'ensemble_failed_queries_by_seed': ensemble}

    @classmethod
    def tearDownClass(cls):
        if FINDINGS:
            print('\nFINDINGS ' + json.dumps(FINDINGS, sort_keys=True))


if __name__ == '__main__':
    unittest.main()
