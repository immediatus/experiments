"""The store-gateway (Mimir 3.2.7 pkg/storegateway, dskit ring).

- it registers JOINING with 512 tokens, waits to see itself in the ring, loads the blocks it owns, turns
  ACTIVE, and from then syncs every 15 minutes (+-20%, drawn once) and whenever the healthy members of the
  ring change (checked every 5 s);
- a sync reads the tenant's bucket index and keeps a block when the store-gateway is among the block's
  RF = 3 owners (HashBlockID, BlocksOwnerSync: JOINING, ACTIVE, LEAVING, unhealthy owners filtered), its
  minimum time is over 10 h old, and its deletion mark is at most 1 h old; a block it loses is dropped
  only once some ACTIVE owner can serve it;
- a Series request names the blocks; the store-gateway reads the ones it has loaded and reports those as
  queried; a block's index header is read into memory on its first query and dropped after 1 h idle.

Run: python3 -m unittest discover -s tests -p test_store_gateway.py
"""
import json
import unittest
import zlib

import model_path  # noqa: F401
from fixed_limits import FixedLimits
from tally import blockfmt
from tally.components.store_gateway import BLOCKS_OWNER_SYNC, StoreGateway, hash_block_id
from tally.media.bucket import BucketClient, BucketServer
from tally.media.kv import ConsensusClient, ConsensusServer
from tally.media.ring import ACTIVE, IGNORE_UNHEALTHY, JOINING, Lifecycler, Ring, RingClient
from tally.rt.api import RpcError
from tally.rt.sim import World
from tally.series import http_status

H = 3600 * 1000
LAB = [['__name__', 'm'], ['pod', 'p']]


def ulid(k):
    return '%032X' % (k * 0x9E3779B97F4A7C15 % 2 ** 128)  # spread, so the hashes spread


class Env:
    def __init__(self, n=1, seed=1, start=True, **params):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        self.server = BucketServer(self.w.node('s3'))
        self.client = self.w.node('client')
        self.bucket = BucketClient(self.client, 's3', 30.0, attempts=10)
        self.w.run(until=12.0)  # Consul is up and has elected itself
        self.params = params
        self.names = ['sg%d' % (i + 1) for i in range(n)]
        self.sg = {}
        self.observer = RingClient(self.w.node('observer'), ConsensusClient(self.w.nodes['observer'], 'consul'),
                                   'store-gateway', strategy=IGNORE_UNHEALTHY)
        self.gets, self.ranges = [], []
        get, get_range = self.server._get, self.server._get_range

        async def watch(caller, p):
            self.gets.append((self.w.now(), p['key']))
            return await get(caller, p)

        async def watch_range(caller, p):
            self.ranges.append((self.w.now(), p['key'], p['offset'], p['length']))
            return await get_range(caller, p)
        self.w.nodes['s3'].serve('get', watch)
        self.w.nodes['s3'].serve('get_range', watch_range)
        if start:
            self.start_all()

    def start_all(self):
        for name in self.names:
            self.start(name)

    def start(self, name):
        if name not in self.w.nodes:
            self.w.configure_memory(name)
        self.sg[name] = StoreGateway(self.w.node(name), 'consul', 's3', instance_id=name, **self.params)

    def put(self, key, data):
        async def go():
            await self.bucket.put(key, data)
        self.client.spawn(go(), 'put')
        self.w.run(until=self.w.now() + 1.0)

    def block(self, tenant, uid, min_t, max_t, series):
        index, chunks = blockfmt.write(series)
        self.put('%s/%s/chunks/000001' % (tenant, uid), chunks)
        self.put('%s/%s/index' % (tenant, uid), index)
        meta = {'ulid': uid, 'tenant': tenant, 'min_t': min_t, 'max_t': max_t, 'level': 1, 'sources': [uid]}
        self.put('%s/%s/meta.json' % (tenant, uid), json.dumps(meta).encode())
        return {'block_id': uid, 'min_time': min_t, 'max_time': max_t, 'uploaded_at': int(self.w.now()),
                'compaction_level': 1}

    def index(self, tenant, blocks, marks=()):
        idx = {'version': 2, 'blocks': blocks, 'block_deletion_marks': list(marks), 'updated_at': int(self.w.now())}
        self.put('%s/bucket-index.json.gz' % tenant, zlib.compress(json.dumps(idx).encode()))

    def run(self, until):
        self.w.run(until=until)
        self.w.end()
        assert not self.w.errors, self.w.errors

    def state(self, name):
        inst = self.observer.ring.desc['ingesters'].get(name)
        return inst and inst['state']

    def owners(self, uid):
        ring = Ring(self.observer.ring.desc, 3, 60.0, now=self.w.nodes['observer'].wall, strategy=IGNORE_UNHEALTHY)
        return sorted(ring.name_of(i) for i in ring.get(hash_block_id(uid), BLOCKS_OWNER_SYNC).instances)

    def series(self, name, tenant, blocks, start=-100 * H, end=0, matchers=None):
        out = []

        async def go():
            try:
                out.append(await self.client.rpc(name, 'store_series', {
                    'tenant': tenant, 'matchers': matchers or {}, 'start': start, 'end': end, 'blocks': blocks},
                    timeout=30.0))
            except RpcError as e:
                out.append(e)
        self.client.spawn(go(), 'series')
        self.w.run(until=self.w.now() + 5.0)
        return out[0]


class StoreGatewayTest(unittest.TestCase):
    def test_hash_block_id_is_fnv1_32_over_the_ulid_bytes(self):
        # mimirpb.HashNew32 / HashAddByte32: multiply by the prime, then xor the byte (FNV-1, not FNV-1a)
        h = 2166136261
        for b in bytes.fromhex(ulid(7)):
            h = (h * 16777619) % 2 ** 32 ^ b
        self.assertEqual(hash_block_id(ulid(7)), h)

    def test_a_new_store_gateway_joins_loads_its_blocks_then_turns_active(self):
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start('sg1')
        seen = []
        while e.state('sg1') != ACTIVE:
            if e.state('sg1') and (not seen or seen[-1] != e.state('sg1')):
                seen.append(e.state('sg1'))
            self.assertEqual(e.sg['sg1'].loaded('t1'), [] if not seen else e.sg['sg1'].loaded('t1'))
            e.run(e.w.now() + 0.05)
        self.assertEqual(seen, [JOINING])
        self.assertEqual(e.sg['sg1'].loaded('t1'), [ulid(1)])  # loaded before it turned ACTIVE
        load = [t for t, k, off, _ in e.ranges if k == 't1/%s/index' % ulid(1) and off == 0]
        self.assertEqual(len(load), 1)  # one index-header build
        self.assertEqual(len(e.sg['sg1'].lifecycler.tokens), 512)

    def test_each_block_is_loaded_by_its_three_ring_owners(self):
        e = Env(n=5, start=False)
        blocks = [e.block('t1', ulid(k), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]]) for k in range(1, 21)]
        e.index('t1', blocks)
        e.start_all()
        e.run(e.w.now() + 1200)  # past one periodic sync
        for k in range(1, 21):
            have = sorted(n for n in e.names if ulid(k) in e.sg[n].loaded('t1'))
            self.assertEqual(have, e.owners(ulid(k)))
            self.assertEqual(len(have), 3)
        self.assertGreater(len({n for n in e.names for _ in e.sg[n].loaded('t1')}), 3)

    def test_a_block_marked_for_deletion_is_dropped_one_hour_after_its_mark(self):
        e = Env(sync_interval=60.0, start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        marked = int(e.w.now())
        e.index('t1', [b], [{'block_id': ulid(1), 'deletion_time': marked}])
        e.run(marked + 3600 - 1)
        self.assertEqual(e.sg['sg1'].loaded('t1'), [ulid(1)])
        e.run(marked + 3600 + 1 + 72 + 1)  # the next sync after the hour (60 s, +20% at most)
        self.assertEqual(e.sg['sg1'].loaded('t1'), [])

    def test_blocks_younger_than_ten_hours_are_not_loaded(self):
        e = Env(start=False)
        old = e.block('t1', ulid(1), -11 * H, -9 * H, [[LAB, 1, [-11 * H]]])
        young = e.block('t1', ulid(2), -9 * H, -7 * H, [[LAB, 1, [-9 * H]]])
        e.index('t1', [old, young])
        e.start_all()
        e.run(200)
        self.assertEqual(e.sg['sg1'].loaded('t1'), [ulid(1)])
        e.run(3600 + 900 * 1.2 + 10)  # min time is over 10 h old after an hour; the next sync loads it
        self.assertEqual(e.sg['sg1'].loaded('t1'), sorted([ulid(1), ulid(2)]))

    def test_a_lost_store_gateways_blocks_are_loaded_by_the_next_owner_after_the_ring_changes(self):
        e = Env(n=4, start=False)
        blocks = [e.block('t1', ulid(k), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]]) for k in range(1, 13)]
        e.index('t1', blocks)
        e.start_all()
        e.run(200)
        lost = 'sg2'
        theirs = [u for u in e.sg[lost].loaded('t1')]
        self.assertTrue(theirs)
        e.w.crash(lost)
        t0 = e.w.now()
        # unhealthy after the heartbeat timeout, but still in the ring and still an owner: two copies left
        e.run(t0 + 300)
        for u in theirs:
            self.assertEqual(len([n for n in e.names if n != lost and u in e.sg[n].loaded('t1')]), 2)
        # forgotten after 10 heartbeat timeouts: the next instance clockwise now owns its blocks. Forgetting an
        # instance that was already unhealthy leaves the healthy set unchanged, so no ring-change sync runs:
        # the new owner loads them at its next periodic sync (15 min +20% at most)
        e.run(t0 + 600 + 15 + 5)
        self.assertNotIn(lost, e.observer.ring.desc['ingesters'])
        e.run(t0 + 600 + 15 + 900 * 1.2 + 30)
        for u in theirs:
            self.assertEqual(len([n for n in e.names if n != lost and u in e.sg[n].loaded('t1')]), 3)
        syncs = [lb['reason'] for t, node, name, lb, _ in e.w.recorder.metrics
                 if name == 'cortex_storegateway_bucket_sync_total' and node != lost and t >= t0]
        self.assertEqual(syncs.count('ring-change'), 3)  # one per survivor, when the lost one turned unhealthy

    def test_a_block_handed_to_joining_owners_stays_loaded_until_one_of_them_is_active(self):
        # FilterBlocks: a block this instance no longer owns is dropped only once BlocksOwnerRead finds an
        # ACTIVE owner. Three store-gateways still loading (JOINING) take the blocks over.
        e = Env(start=False)
        blocks = [e.block('t1', ulid(k), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]]) for k in range(1, 13)]
        e.index('t1', blocks)
        e.start_all()
        e.run(e.w.now() + 30)
        self.assertEqual(len(e.sg['sg1'].loaded('t1')), 12)
        joining = {}
        for name in ('j1', 'j2', 'j3'):
            rt = e.w.node(name)
            joining[name] = Lifecycler(rt, ConsensusClient(rt, 'consul'), 'store-gateway', name,
                                       num_tokens=512, register_state=JOINING)
        e.run(e.w.now() + 30)  # registered, seen, and a ring-change sync has run
        lost = [u for u in (ulid(k) for k in range(1, 13)) if 'sg1' not in e.owners(u)]
        self.assertTrue(lost)
        self.assertEqual(len(e.sg['sg1'].loaded('t1')), 12)  # no ACTIVE owner for those yet

        async def activate():
            await joining['j1'].change_state(ACTIVE)
        e.w.nodes['j1'].spawn(activate(), 'activate')
        e.run(e.w.now() + 30)
        dropped = sorted(set(ulid(k) for k in range(1, 13)) - set(e.sg['sg1'].loaded('t1')))
        self.assertEqual(dropped, sorted(u for u in lost if 'j1' in e.owners(u)))
        self.assertTrue(dropped)

    def test_a_request_for_an_unloaded_block_does_not_report_it_queried(self):
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H, -23 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        out = e.series('sg1', 't1', [ulid(1), ulid(2)])
        self.assertEqual(out['queried'], [ulid(1)])
        self.assertEqual(out['series'], [[LAB, 1, [-24 * H, -23 * H]]])
        out = e.series('sg1', 't1', [ulid(1)], start=-23 * H - 1, matchers={'pod': 'p'})
        self.assertEqual(out['series'], [[LAB, 1, [-23 * H]]])
        self.assertEqual(e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'q'})['series'], [])

    def test_the_index_header_is_built_at_sync_from_four_ranges_of_the_index(self):
        # WriteBinary: the 5-byte header, the TOC at the end, the symbols, the postings offset table
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        key = 't1/%s/index' % ulid(1)
        self.assertNotIn(key, [k for _, k in e.gets])
        reads = [(off, length) for _, k, off, length in e.ranges if k == key]
        self.assertEqual(len(reads), 4)
        self.assertIn((0, blockfmt.HEADER_LEN), reads)

    def test_a_query_reads_postings_series_and_chunks_by_range(self):
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 5, [-24 * H, -23 * H]], [[['__name__', 'm'], ['pod', 'q']], 5, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        before, gets = len(e.ranges), len(e.gets)
        out = e.series('sg1', 't1', [ulid(1)], matchers={'pod': 'p'})
        self.assertEqual(out['series'], [[LAB, 5, [-24 * H, -23 * H]]])
        kinds = [k.rsplit('/', 1)[-1] for _, k, _, _ in e.ranges[before:]]
        self.assertEqual(kinds, ['index', 'index', '000001'])  # postings, series, chunks
        self.assertEqual(len(e.gets), gets)  # no whole-object read

    def test_a_request_past_the_chunk_limit_is_refused_with_422(self):
        """Source: -querier.max-fetched-chunks-per-query (2e6) is enforced in the store-gateway per
        Series() call; the stripe of 5 series holds 2 chunks each, so 10 chunks."""
        ts = [-24 * H + 15_000 * k for k in range(240)]
        for limit, ok in ((9, False), (10, True)):
            e = Env(start=False, max_fetched_chunks_per_query=limit)
            b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 5, ts]])
            e.index('t1', [b])
            e.start_all()
            e.run(100)
            out = e.series('sg1', 't1', [ulid(1)])
            if ok:
                self.assertEqual(out['chunks'], 10)
            else:
                self.assertEqual(http_status(out), 422)

    def test_every_matcher_must_match(self):
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]],
                                                       [[['__name__', 'm'], ['pod', 'q']], 1, [-24 * H]],
                                                       [[['__name__', 'n'], ['pod', 'p']], 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        out = e.series('sg1', 't1', [ulid(1)], matchers={'__name__': 'm', 'pod': 'p'})
        self.assertEqual(out['series'], [[LAB, 1, [-24 * H]]])

    def test_a_series_entry_longer_than_17_kib_is_refetched_at_its_length(self):
        ts = [-24 * H + k * 15000 for k in range(480)]
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 300, ts]])  # 300 x (16 + 8 + 48) = 21,600 bytes
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        before = len(e.ranges)
        out = e.series('sg1', 't1', [ulid(1)])
        self.assertEqual(out['series'], [[LAB, 300, ts]])
        lengths = [length for _, k, _, length in e.ranges[before:] if k.endswith('/index')]
        self.assertEqual(lengths[1:], [blockfmt.MAX_SERIES_SIZE, 300 * (16 + 4 * 2 + 12 * 4)])

    def test_ranges_closer_than_the_gap_are_merged_into_one_request(self):
        # every other stripe, first chunk only: one postings list, series entries 17 KiB apart at most,
        # six chunk ranges separated by the unselected stripes' chunks
        stripes = [[[['__name__', 'm'], ['job', 'ab'[i % 2]], ['pod', 'p%02d' % i]], 50,
                    [-24 * H + k * 15000 for k in range(240)]] for i in range(12)]
        counts = []
        for gap in (512 * 1024, 0):
            e = Env(start=False, partitioner_max_gap_bytes=gap)
            b = e.block('t1', ulid(1), -24 * H, -22 * H, stripes)
            e.index('t1', [b])
            e.start_all()
            e.run(100)
            before = len(e.ranges)
            out = e.series('sg1', 't1', [ulid(1)], start=-24 * H, end=-24 * H + 60 * 15000, matchers={'job': 'a'})
            self.assertEqual(len(out['series']), 6)
            self.assertEqual({len(ts) for _, _, ts in out['series']}, {61})
            counts.append(len(e.ranges) - before)
        self.assertEqual(counts, [3, 1 + 1 + 6])

    def test_reading_a_deleted_block_fails_the_request(self):
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)

        async def delete():
            await e.bucket.delete('t1/%s/chunks/000001' % ulid(1))
        e.client.spawn(delete(), 'delete')
        e.run(101)
        out = e.series('sg1', 't1', [ulid(1)])
        self.assertIsInstance(out, RpcError)
        self.assertIn('NotFound', str(out))

    def test_an_index_header_is_loaded_on_first_query_and_dropped_after_an_hour_idle(self):
        e = Env(start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)
        live = lambda: e.w.memory_stats('sg1')['live']  # noqa: E731
        idle = live()
        e.series('sg1', 't1', [ulid(1)])
        index, _ = blockfmt.write([[LAB, 1, [-24 * H]]])
        toc = blockfmt.toc(index)
        header = (toc['series'] - toc['symbols']) + (len(index) - toc['postings_table'])
        self.assertEqual(live() - idle, header)  # the symbols and the offset table read at sync
        e.run(e.w.now() + 3600 - 400)
        self.assertGreater(live(), idle)
        e.run(e.w.now() + 400 + 360 + 1)  # idle checks run every 6 minutes
        self.assertEqual(live(), idle)

    def test_a_store_gateway_started_before_the_consensus_store_has_a_leader_restarts_and_joins(self):
        # a failed registration fails `starting`: the container exits and the kubelet starts it again
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(w.node('consul'))
        BucketServer(w.node('s3'))
        w.configure_memory('sg1')
        sg = StoreGateway(w.node('sg1'), 'consul', 's3', instance_id='sg1')
        w.run(until=120)
        w.end()
        self.assertEqual(w.errors, [])
        self.assertGreaterEqual(sg.stats['start_failures'], 1)
        self.assertEqual(sg.lifecycler.state, ACTIVE)

    def test_a_sync_longer_than_the_ring_check_period_delays_the_next_tick(self):
        # a Go ticker keeps one missed tick pending; the loop must not sleep a negative time
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(w.node('consul'))
        BucketServer(w.node('s3'), service_time=lambda rng, op, size: 4.0 if op == 'get' else 0.0)
        client = w.node('client')

        async def put():
            await client.sleep(1.0)
            idx = {'version': 2, 'blocks': [], 'block_deletion_marks': [], 'updated_at': 0}
            await BucketClient(client, 's3', 30.0, attempts=10).put('t1/bucket-index.json.gz',
                                                                     zlib.compress(json.dumps(idx).encode()))
        client.spawn(put(), 'put')  # a tenant: every sync reads its index, which takes 4 s
        w.run(until=12.0)
        w.configure_memory('sg1')
        sg = StoreGateway(w.node('sg1'), 'consul', 's3', instance_id='sg1', sync_interval=6.0)
        w.run(until=300)
        w.end()
        self.assertEqual(w.errors, [])
        self.assertGreater(sg.stats['syncs'], 10)

    def test_a_missing_bucket_index_unloads_every_block(self):
        # BucketIndexBlockMetadataFetcher: index not found is "no blocks", and the sync drops what it had
        e = Env(sync_interval=60.0, start=False)
        b = e.block('t1', ulid(1), -24 * H, -22 * H, [[LAB, 1, [-24 * H]]])
        e.index('t1', [b])
        e.start_all()
        e.run(100)

        async def delete():
            await e.bucket.delete('t1/bucket-index.json.gz')
        e.client.spawn(delete(), 'delete')
        e.run(100 + 80)
        self.assertEqual(e.sg['sg1'].loaded('t1'), [])



class TenantShardTest(unittest.TestCase):
    """Shuffle sharding of the store-gateways (sharding_strategy.go, bucket_stores.go)."""

    def env(self, n=6, size=3, blocks=12, **params):
        self.limits = FixedLimits({'store_gateway_tenant_shard_size': 0}, t1={'store_gateway_tenant_shard_size': size})
        e = Env(n=n, start=False, overrides=self.limits, **params)
        for tenant in ('t1', 't2'):
            self.ids = [ulid(k) for k in range(1, blocks + 1)]
            e.index(tenant, [e.block(tenant, u, -48 * H, -46 * H, [[LAB, 1, [-48 * H]]]) for u in self.ids])
        e.start_all()
        e.run(e.w.now() + 60)
        return e

    def holders(self, e, tenant):
        return {n: sorted(sg.stores[tenant]) for n, sg in e.sg.items() if tenant in sg.stores}

    def test_a_gateway_loads_only_its_tenants_blocks(self):
        e = self.env()
        t1 = self.holders(e, 't1')
        self.assertEqual(sorted(t1), e.sg['sg1'].ring.ring.shuffle_shard('t1', 3).names())
        self.assertEqual(set(map(tuple, t1.values())), {tuple(sorted(self.ids))})  # three gateways, three copies
        t2 = self.holders(e, 't2')
        self.assertEqual(len(t2), 6)
        self.assertEqual(sum(len(v) for v in t2.values()), 36)

    def test_a_new_shard_size_is_applied_at_the_next_sync(self):
        e = self.env(size=3)
        before = self.holders(e, 't1')
        self.limits.tenants['t1']['store_gateway_tenant_shard_size'] = 5
        e.run(e.w.now() + 300)  # the ring has not changed, so the gateways wait for the 15-minute sync
        self.assertEqual(self.holders(e, 't1'), before)
        e.run(e.w.now() + 900)
        self.assertEqual(sorted(self.holders(e, 't1')), e.sg['sg1'].ring.ring.shuffle_shard('t1', 5).names())

    def test_a_gateway_that_leaves_the_shard_drops_the_whole_tenant_at_its_sync(self):
        e = self.env(size=5)
        self.limits.tenants['t1']['store_gateway_tenant_shard_size'] = 3
        e.run(e.w.now() + 1200)
        self.assertEqual(sorted(self.holders(e, 't1')), e.sg['sg1'].ring.ring.shuffle_shard('t1', 3).names())


if __name__ == '__main__':
    unittest.main()
