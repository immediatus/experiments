"""The compactor (Mimir 3.2.7 pkg/compactor, merge-only: -compactor.split-and-merge-shards 0).

- a run starts at once, then after interval - U[0, interval), then every interval +-5% (drawn once);
- per tenant: list the blocks (meta.json present), drop those whose sources another block covers
  (ShardAwareDeduplicateFilter) and mark those for deletion (GarbageCollect); plan merge jobs for the
  ranges 2 h, 12 h, 24 h (a range with two or more blocks wholly inside it; a range overlapping a job
  already planned for a smaller range waits; a job whose range is not over yet and is not full waits
  unless it holds only level-1 blocks); a job of level-1 blocks waits until every source's Last-Modified
  is 25 minutes old; jobs run smallest span first, then oldest; the tenant is planned again after any
  job ran, until nothing is left or an hour has passed;
- a job merges the series of its sources (replicas deduplicated), uploads the output with meta.json last,
  then marks every source for deletion: `<ulid>/deletion-mark.json`, then `markers/<ulid>-deletion-mark.json`;
- a failed tenant, or a failed tenant listing, is tried 3 times with dskit backoff (10 s to 1 min).

Run: python3 -m unittest discover -s tests -p test_compactor.py
"""
import json
import types
import unittest
import zlib

import model_path  # noqa: F401
from cairn import blockfmt
from cairn.components.compactor import Compactor
from cairn.media.bucket import BucketClient, BucketServer
from cairn.media.kv import ConsensusClient, ConsensusServer
from cairn.media.ring import ACTIVE, RingClient
from cairn.rt.sim import World
from test_media_metrics import samples

H = 3600 * 1000
LAB = [['__name__', 'm'], ['pod', 'p']]


def ulid(k):
    return '%032d' % k  # Cairn's ULID form: 32 hex digits


class Env:
    def __init__(self, seed=1, start=True, **params):
        self.w = World(seed=seed)
        self.w.writeback(phase=0.0)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        self.server = BucketServer(self.w.node('s3'))
        self.client = self.w.node('client')
        self.bucket = BucketClient(self.client, 's3', 30.0)
        self.params = params
        self.installed = []
        install = self.server._install

        def watch(key, *args):
            self.installed.append(key)
            install(key, *args)
        self.server._install = watch
        self.c = None
        if start:
            self.start()

    def start(self):
        async def main(rt):
            self.c = Compactor(rt, bucket='s3', **self.params)
        if 'compactor' in self.w.nodes:
            self.w.restart('compactor', main)
        else:
            self.c = Compactor(self.w.node('compactor'), bucket='s3', **self.params)

    def put_block(self, tenant, uid, min_t, max_t, series, level=1, sources=None, at=1.0):
        async def go():
            await self.client.sleep(at - self.client.monotonic())
            body = {'samples': sum(n * len(ts) for _, n, ts in series), 'series': series}
            meta = {'ulid': uid, 'tenant': tenant, 'min_t': min_t, 'max_t': max_t, 'level': level,
                    'sources': sources or [uid], 'samples': body['samples'], 'series': len(series),
                    'bytes': 0}
            index, chunks = blockfmt.write(series)
            await self.bucket.put('%s/%s/chunks/000001' % (tenant, uid), chunks)
            await self.bucket.put('%s/%s/index' % (tenant, uid), index)
            await self.bucket.put('%s/%s/meta.json' % (tenant, uid), json.dumps(meta).encode())
        self.client.spawn(go(), 'put')

    def read(self, key):
        return BucketServer._unframe(self.w.disks['s3'].read('obj/' + key))[1]

    def keys(self):
        return sorted(self.server._index)

    def live(self, tenant='t1'):
        """Visible blocks (meta.json present) without a deletion mark, by ULID."""
        keys = set(self.keys())
        out = {}
        for k in sorted(keys):
            parts = k.split('/')
            if len(parts) == 3 and parts[0] == tenant and parts[2] == 'meta.json':
                if '%s/%s/deletion-mark.json' % (tenant, parts[1]) not in keys:
                    out[parts[1]] = json.loads(self.read(k))
        return out

    def body(self, tenant, uid):
        return {'series': blockfmt.read_chunks(self.read('%s/%s/chunks/000001' % (tenant, uid)))}

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors


class CompactorTest(unittest.TestCase):
    def test_three_replica_blocks_of_one_range_become_one_deduplicated_block(self):
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0, 15000, 30000]]])
        e.put_block('t1', ulid(2), 0, 2 * H, [[LAB, 1, [0, 15000, 30000]]])
        e.put_block('t1', ulid(3), 0, 2 * H, [[LAB, 1, [0, 15000, 45000]]])
        e.run(3 * 3600)
        [(out, meta)] = e.live().items()
        self.assertEqual((meta['min_t'], meta['max_t'], meta['level']), (0, 2 * H, 2))
        self.assertEqual(meta['sources'], [ulid(1), ulid(2), ulid(3)])
        self.assertEqual(meta['samples'], 4)
        self.assertEqual(e.body('t1', out)['series'], [[LAB, 1, [0, 15000, 30000, 45000]]])
        for k in (1, 2, 3):
            mark = json.loads(e.read('t1/%s/deletion-mark.json' % ulid(k)))
            self.assertEqual((mark['id'], mark['version']), (ulid(k), 1))
            self.assertEqual(e.read('t1/markers/%s-deletion-mark.json' % ulid(k)), e.read('t1/%s/deletion-mark.json' % ulid(k)))

    def test_first_level_blocks_wait_twenty_five_minutes_after_upload(self):
        e = Env(compaction_interval=60.0)
        for k in (1, 2):
            e.put_block('t1', ulid(k), 0, 2 * H, [[LAB, 1, [0]]], at=100.0)
        e.run(100 + 1500 - 1)
        self.assertEqual(sorted(e.live()), [ulid(1), ulid(2)])
        e.run(100 + 1500 + 70)
        [(_, meta)] = e.live().items()
        self.assertEqual(meta['level'], 2)

    def test_two_hour_blocks_merge_into_twelve_then_twenty_four_hour_blocks(self):
        e = Env()
        for k in range(13):  # one block per 2 h, 0 to 26 h
            e.put_block('t1', ulid(k + 1), 2 * H * k, 2 * H * (k + 1), [[LAB, 1, [2 * H * k]]])
        e.run(3 * 3600)
        live = e.live()
        self.assertEqual(sorted((m['min_t'], m['max_t'], m['level']) for m in live.values()),
                         [(0, 24 * H, 3), (24 * H, 26 * H, 1)])
        [big] = [u for u, m in live.items() if m['level'] == 3]
        self.assertEqual(live[big]['sources'], [ulid(k + 1) for k in range(12)])
        self.assertEqual(e.body('t1', big)['series'], [[LAB, 1, [2 * H * k for k in range(12)]]])

    def test_one_run_compacts_through_every_level_and_marks_every_source(self):
        e = Env(start=False)
        for k in range(13):
            e.put_block('t1', ulid(k + 1), 2 * H * k, 2 * H * (k + 1), [[LAB, 1, [2 * H * k]]])
        e.run(1600)  # past the first-level wait
        e.start()
        while not samples(e.w, 'cortex_compactor_runs_completed_total', 'compactor'):
            e.run(e.w.now() + 1)
        self.assertEqual(sorted((m['min_t'], m['max_t']) for m in e.live().values()), [(0, 24 * H), (24 * H, 26 * H)])
        for k in range(12):
            self.assertIn('t1/%s/deletion-mark.json' % ulid(k + 1), e.keys())
        # a job marks its sources before the next job uploads anything
        metas = [json.loads(e.read(k)) for k in e.keys() if k.endswith('/meta.json')]
        [second] = [m['ulid'] for m in metas if (m['min_t'], m['max_t']) == (12 * H, 24 * H)]
        started = e.installed.index('t1/%s/chunks/000001' % second)
        for k in range(6):
            self.assertLess(e.installed.index('t1/markers/%s-deletion-mark.json' % ulid(k + 1)), started)

    def test_an_unfinished_range_is_not_compacted_early(self):
        e = Env()
        for k in range(3):  # 0 to 6 h of a 12 h range, and it is not over yet
            e.put_block('t1', ulid(k + 1), 2 * H * k, 2 * H * (k + 1), [[LAB, 1, [2 * H * k]]])
            e.put_block('t1', ulid(k + 11), 2 * H * k, 2 * H * (k + 1), [[LAB, 1, [2 * H * k]]])
        e.run(3 * 3600)
        live = e.live()
        # each 2 h range's two replicas merge (level 1 jobs always run); the 12 h range waits
        self.assertEqual(sorted((m['min_t'], m['level']) for m in live.values()), [(0, 2), (2 * H, 2), (4 * H, 2)])

    def test_sources_are_marked_for_deletion_only_after_the_output_meta_json_is_uploaded(self):
        e = Env()
        for k in (1, 2):
            e.put_block('t1', ulid(k), 0, 2 * H, [[LAB, 1, [0]]])
        e.run(3 * 3600)
        [out] = e.live()
        order = e.installed
        meta = order.index('t1/%s/meta.json' % out)
        for k in (1, 2):
            self.assertLess(meta, order.index('t1/%s/deletion-mark.json' % ulid(k)))
            self.assertLess(order.index('t1/%s/deletion-mark.json' % ulid(k)),
                            order.index('t1/markers/%s-deletion-mark.json' % ulid(k)))

    def test_a_crash_mid_upload_leaves_sources_unmarked_and_no_visible_output(self):
        e = Env()
        for k in (1, 2):
            e.put_block('t1', ulid(k), 0, 2 * H, [[LAB, 1, [0]]])
        install = e.server._install
        crashed = []

        def crash_on_output_chunks(key, *args):
            install(key, *args)
            if key.endswith('/chunks/000001') and key.split('/')[1] not in (ulid(1), ulid(2)) and not crashed:
                crashed.append(key)
                e.w.crash('compactor')
        e.server._install = crash_on_output_chunks
        e.run(3 * 3600)
        self.assertEqual(len(crashed), 1)
        self.assertEqual(sorted(e.live()), [ulid(1), ulid(2)])
        self.assertNotIn('t1/%s/meta.json' % crashed[0].split('/')[1], e.keys())
        e.start()  # the next incarnation compacts again
        e.run(6 * 3600)
        [(_, meta)] = e.live().items()
        self.assertEqual(meta['sources'], [ulid(1), ulid(2)])

    def test_a_crash_after_upload_marks_the_covered_sources_on_the_next_run(self):
        e = Env()
        for k in (1, 2):
            e.put_block('t1', ulid(k), 0, 2 * H, [[LAB, 1, [0]]])
        install = e.server._install
        crashed = []

        def crash_on_output_meta(key, *args):
            install(key, *args)
            if key.endswith('/meta.json') and key.split('/')[1] not in (ulid(1), ulid(2)) and not crashed:
                crashed.append(key.split('/')[1])
                e.w.crash('compactor')
        e.server._install = crash_on_output_meta
        e.run(3 * 3600)
        self.assertEqual(sorted(e.live()), sorted([ulid(1), ulid(2), crashed[0]]))
        e.start()
        e.run(6 * 3600)
        self.assertEqual(sorted(e.live()), [crashed[0]])  # the sources are marked, not compacted again
        self.assertEqual(sum(1 for k in e.keys() if k.endswith('/meta.json')), 3)

    def test_a_block_marked_for_deletion_is_not_compacted(self):
        # FetchWithoutMarkedForDeletion: the markers are listed first and marked blocks are not synced
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0]]])
        e.put_block('t1', ulid(2), 0, 2 * H, [[LAB, 1, [0]]])

        async def mark():
            await e.client.sleep(2.0)
            await e.bucket.put('t1/markers/%s-deletion-mark.json' % ulid(1), b'{}')
        e.client.spawn(mark(), 'mark')
        e.run(3 * 3600)
        self.assertEqual(sorted(e.live()), [ulid(1), ulid(2)])  # no output: one block is left

    def test_of_two_blocks_with_the_same_sources_the_lesser_ulid_is_marked(self):
        # Thanos #9175's outcome (one compaction uploaded twice): deduplication keeps one
        e = Env()
        e.put_block('t1', ulid(5), 0, 2 * H, [[LAB, 1, [0]]], level=2, sources=[ulid(1), ulid(2)])
        e.put_block('t1', ulid(6), 0, 2 * H, [[LAB, 1, [0]]], level=2, sources=[ulid(1), ulid(2)])
        e.run(3 * 3600)
        self.assertEqual(sorted(e.live()), [ulid(6)])

    def test_a_mark_is_written_once(self):
        e = Env()
        e.put_block('t1', ulid(5), 0, 2 * H, [[LAB, 1, [0]]], level=2, sources=[ulid(1)])
        e.put_block('t1', ulid(6), 0, 2 * H, [[LAB, 1, [0]]], level=2, sources=[ulid(1), ulid(2)])
        e.run(6 * 3600)  # several runs see the duplicate
        self.assertEqual(e.installed.count('t1/%s/deletion-mark.json' % ulid(5)), 1)

    def test_runs_start_at_once_then_hourly_with_jitter(self):
        e = Env()
        e.run(5 * 3600)
        starts = [t for t, _ in samples(e.w, 'cortex_compactor_runs_started_total', 'compactor')]
        self.assertLess(starts[0], 1.0)
        self.assertLessEqual(starts[1] - starts[0], 3600 + 1)
        gaps = [round(b - a, 3) for a, b in zip(starts[1:], starts[2:])]
        self.assertEqual(len(set(gaps)), 1)  # the jittered interval is drawn once
        self.assertLessEqual(abs(gaps[0] - 3600), 180)
        self.assertEqual(len(samples(e.w, 'cortex_compactor_runs_completed_total', 'compactor')), len(starts))

    def test_a_failed_run_is_tried_three_times_with_backoff(self):
        e = Env(start=False)
        e.w.crash('s3')  # the bucket's process is down: every call is refused at once
        e.start()
        e.run(300)
        # 3 compaction listings and the cleaner's start-up listing (one client), 10 attempts each (minio-go)
        self.assertEqual(e.c.bucket.stats['attempts'], 3 * 10 + 10)
        self.assertEqual(len(samples(e.w, 'cortex_compactor_block_cleanup_failed_total', 'compactor')), 1)
        self.assertEqual(len(samples(e.w, 'cortex_compactor_runs_failed_total', 'compactor', reason='error')), 1)
        self.assertEqual(samples(e.w, 'cortex_compactor_runs_completed_total', 'compactor'), [])


class CleanerTest(unittest.TestCase):
    """The blocks cleaner (pkg/compactor/blocks_cleaner.go, pkg/storage/tsdb/bucketindex/updater.go).

    A cleanup runs at start, then every 15 minutes (-compactor.cleanup-interval). Per tenant: read the old
    index (missing or corrupted: start empty); list the global markers, then the block directories
    (marks before blocks, so a block never outlives its mark in the index); copy what the old index knew,
    read what is new (a block's uploaded_at is its meta.json's Last-Modified); delete each block whose
    mark is older than -compactor.deletion-delay (meta.json first, the mark last) and drop it from the
    index; delete a partial block that has a mark, and mark one whose every object is older than
    -compactor.partial-block-deletion-delay (1 day); then upload the index, or, with no block left,
    delete it."""

    def index(self, e, tenant='t1'):
        return json.loads(zlib.decompress(e.read('%s/bucket-index.json.gz' % tenant)))

    def put_mark(self, e, tenant, uid, deletion_time, at):
        async def go():
            await e.client.sleep(at - e.client.monotonic())
            body = json.dumps({'id': uid, 'deletion_time': deletion_time, 'version': 1}).encode()
            await e.bucket.put('%s/%s/deletion-mark.json' % (tenant, uid), body)
            await e.bucket.put('%s/markers/%s-deletion-mark.json' % (tenant, uid), body)
        e.client.spawn(go(), 'mark')

    def test_cleanup_writes_the_bucket_index_every_fifteen_minutes(self):
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0]]])
        e.put_block('t1', ulid(2), 24 * H, 26 * H, [[LAB, 1, [24 * H]]])
        e.run(3700)
        times = [t for t, _ in samples(e.w, 'cortex_bucket_index_last_successful_update_timestamp_seconds', 'compactor', user='t1')]
        self.assertEqual([round(t) for t in times], [900, 1800, 2700, 3600])
        idx = self.index(e)
        self.assertEqual((idx['version'], idx['updated_at'], idx['block_deletion_marks']), (2, int(times[-1]), []))
        lm = e.server._index['t1/%s/meta.json' % ulid(1)][2]
        self.assertEqual(idx['blocks'][0], {'block_id': ulid(1), 'min_time': 0, 'max_time': 2 * H,
                                            'uploaded_at': int(lm), 'compaction_level': 1})
        self.assertEqual([b['block_id'] for b in idx['blocks']], [ulid(1), ulid(2)])

    def test_a_marked_block_is_deleted_twelve_hours_after_its_mark_meta_json_first(self):
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0]]])
        e.put_block('t1', ulid(2), 24 * H, 26 * H, [[LAB, 1, [24 * H]]])
        self.put_mark(e, 't1', ulid(1), 100, at=100.0)
        removed = []
        remove = e.server._remove

        def watch(key):
            removed.append(key)
            remove(key)
        e.server._remove = watch
        e.run(100 + 43200 - 1)
        self.assertIn('t1/%s/meta.json' % ulid(1), e.keys())
        self.assertEqual(removed, [])
        e.run(100 + 43200 + 901)
        self.assertEqual([k for k in e.keys() if ulid(1) in k], [])
        self.assertEqual(removed[0], 't1/%s/meta.json' % ulid(1))
        self.assertEqual(removed[-2:], ['t1/%s/deletion-mark.json' % ulid(1), 't1/markers/%s-deletion-mark.json' % ulid(1)])
        self.assertEqual(sorted(removed), sorted(['t1/%s/%s' % (ulid(1), f) for f in ('meta.json', 'index', 'chunks/000001', 'deletion-mark.json')]
                                                 + ['t1/markers/%s-deletion-mark.json' % ulid(1)]))

    def test_the_index_lists_marked_blocks_until_they_are_deleted(self):
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0]]])
        e.put_block('t1', ulid(2), 24 * H, 26 * H, [[LAB, 1, [24 * H]]])
        self.put_mark(e, 't1', ulid(1), 100, at=100.0)
        e.run(100 + 43200 - 1)
        idx = self.index(e)
        self.assertEqual(idx['block_deletion_marks'], [{'block_id': ulid(1), 'deletion_time': 100}])
        self.assertEqual([b['block_id'] for b in idx['blocks']], [ulid(1), ulid(2)])
        e.run(100 + 43200 + 901)
        idx = self.index(e)
        self.assertEqual(([b['block_id'] for b in idx['blocks']], idx['block_deletion_marks']), ([ulid(2)], []))

    def test_a_partial_block_is_marked_after_a_day_without_modification(self):
        e = Env()
        e.put_block('t1', ulid(2), 24 * H, 26 * H, [[LAB, 1, [24 * H]]])

        async def partial():
            await e.client.sleep(1.0)
            await e.bucket.put('t1/%s/chunks/000001' % ulid(1), b'{}')
        e.client.spawn(partial(), 'partial')
        e.run(86400 - 1)
        self.assertNotIn('t1/%s/deletion-mark.json' % ulid(1), e.keys())
        e.run(86400 + 901)
        self.assertIn('t1/%s/deletion-mark.json' % ulid(1), e.keys())
        e.run(86400 + 901 + 900)  # a partial block with a mark is deleted at once
        self.assertEqual([k for k in e.keys() if ulid(1) in k], [])

    def test_a_failed_cleanup_leaves_the_previous_index_in_place(self):
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0]]])
        e.run(1000)
        before = e.read('t1/bucket-index.json.gz')
        e.w.crash('s3')
        e.run(1900)
        e.w.restart('s3', lambda rt: BucketServer.start(rt))
        e.run(1950)
        self.assertEqual(e.read('t1/bucket-index.json.gz'), before)
        self.assertGreaterEqual(len(samples(e.w, 'cortex_compactor_block_cleanup_failed_total', 'compactor')), 1)
        e.run(2800)
        self.assertGreater(self.index(e)['updated_at'], json.loads(zlib.decompress(before))['updated_at'])

    def test_a_cleanup_reads_the_meta_json_of_new_blocks_only(self):
        # blocks and marks are immutable: what the previous index holds is copied, not read again
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0]]])
        gets = []
        get = e.server._get

        async def watch(caller, p):
            gets.append(p['key'])
            return await get(caller, p)
        e.server._get = watch
        e.w.nodes['s3'].serve('get', watch)
        e.run(3700)
        self.assertEqual(gets.count('t1/%s/meta.json' % ulid(1)), 1 + 1)  # the cleaner once, the compactor once

    def test_a_tenant_without_blocks_has_no_index(self):
        e = Env()
        e.put_block('t1', ulid(1), 0, 2 * H, [[LAB, 1, [0]]])
        self.put_mark(e, 't1', ulid(1), 0, at=2.0)
        e.run(43200 + 1000)
        self.assertEqual(e.keys(), [])


class RingTest(unittest.TestCase):
    """The compactors' ring (compactor_ring.go), with the one replica v5 runs: it owns every tenant."""

    def env(self, consul=True):
        e = Env(start=False, kv='consul')
        host = e.w.node('consul')
        if consul:
            ConsensusServer(host)
        e.observer = RingClient(e.w.node('observer'), ConsensusClient(e.w.nodes['observer'], 'consul'), 'compactor')
        e.start()
        return e

    def test_it_works_once_it_sees_itself_active_in_its_ring(self):
        e = self.env()
        began, work, reads = [], e.c._work, []

        class Late:  # its view of the ring comes through its own watch, which may be behind its registration
            def __init__(self, client):
                self.client = client

            def __getattr__(self, name):
                return getattr(self.client, name)

            @property
            def ring(self):
                reads.append(e.w.now())
                return self.client.ring if len(reads) > 3 else types.SimpleNamespace(desc={'ingesters': {}})
        e.c.ring = Late(e.c.ring)

        def watch():
            began.append((e.c.ring.client.ring.desc['ingesters'].get('compactor', {}).get('state'), len(reads)))
            work()
        e.c._work = watch
        e.w.run(until=60)
        me = e.observer.ring.instance('compactor')
        self.assertEqual((me['state'], len(me['tokens'])), (ACTIVE, 512))
        self.assertEqual(began, [(ACTIVE, 4)])
        self.assertEqual(e.c.stats['runs'], 1)
        self.assertTrue(e.c.running())

    def test_without_its_ring_it_does_not_start_and_tries_again(self):
        e = self.env(consul=False)
        e.w.run(until=300)
        self.assertEqual(e.c.stats['runs'], 0)
        self.assertGreater(e.c.stats['start_failures'], 1)
        self.assertFalse(e.c.running())

    def test_a_stopping_compactor_leaves_its_ring(self):
        e = self.env()
        e.w.run(until=60)
        e.c.rt.spawn(e.c.stop(), 'stop')
        e.w.run(until=70)
        self.assertEqual(e.observer.ring.names(), [])


if __name__ == '__main__':
    unittest.main()
