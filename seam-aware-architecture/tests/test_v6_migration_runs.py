"""Mimir's in-cluster migration to ingest storage, step by step on a running cluster, in simulation.

The steps are those of Mimir 3.2.7's jsonnet tests (`operations/mimir-tests/test-ingest-storage-migration-step-*`),
whose generated manifests say which workloads each step replaces; see `v6.MIGRATION`.

Run: python3 -m unittest discover -s tests -p test_v6_migration_runs.py
"""
import collections
import copy
import json
import unittest

import model_path  # noqa: F401
from cairn import blockfmt
from cairn.rt.sim import World
from cairn.versions import v5, v6

KEEP = {'distributor': 2, 'querier': 2, 'store-gateway': 3, 'ruler': 1, 'ruler-querier': 2, 'writer': 2, 'reader': 2}
PER_ZONE = 2


def small(cfg, tenants=2):
    cfg, seen = copy.deepcopy(cfg), collections.Counter()
    kept = sorted(cfg['tenants'])[:tenants]
    for name in sorted(cfg['nodes']):
        node = cfg['nodes'][name]
        if node.get('tenant', kept[0]) not in kept:
            del cfg['nodes'][name]
            continue
        seen[node['role']] += 1
        if seen[node['role']] > KEEP.get(node['role'], 99):
            del cfg['nodes'][name]
    for part in ('tenants', 'overrides', 'rules'):
        cfg[part] = {t: v for t, v in cfg[part].items() if t in kept}
    for name, node in cfg['nodes'].items():
        if node['role'] == 'writer':
            node['params'] = dict(node.get('params', {}), record_acks=True)
    return cfg


def held(w, d, tenant):
    """Each live ingester's samples of the tenant, by stripe, from its query RPC (its local blocks and its head)."""
    asker, out = w.nodes.get('auditor') or w.node('auditor'), {}

    async def ask(name):
        answer = await asker.rpc(name, 'ingester_query', {'tenant': tenant, 'matchers': {}, 'start': 0,
                                                            'end': 10 ** 15}, 60.0)
        got = collections.defaultdict(set)
        for labels, _, ts in answer['series']:
            got[json.dumps(labels, separators=(',', ':'))].update(ts)
        out[name] = got
    for name in sorted(n for n, p in d.processes.items() if p.role == 'ingester' and w.nodes[n].alive):
        asker.spawn(ask(name), 'ask')
    w.run(until=w.now() + 5)
    return out


def stored(w, d, cfg, tenant):
    """Every sample of the tenant that some store holds: an ingester's TSDB, or a block in the bucket."""
    got = collections.defaultdict(set)
    for one in held(w, d, tenant).values():
        for key, ts in one.items():
            got[key].update(ts)
    disk, server = w.disks[cfg['bucket']], d[cfg['bucket']]
    for path in disk.list('obj/%s/' % tenant):
        if path.endswith('/chunks/000001'):
            for labels, _, ts in blockfmt.read_chunks(server._unframe(disk.read(path))[1]):
                got[json.dumps(labels, separators=(',', ':'))].update(ts)
    return got


class MigrationTest(unittest.TestCase):
    def test_the_documented_steps_end_on_a_v6_cluster_with_no_lost_acknowledged_sample(self):
        cfg = small(v6.classic(v5.load(), per_zone=PER_ZONE))
        w = World(seed=1)
        d = v6.deploy_sim(w, cfg)
        self.addCleanup(lambda: [w.crash(n) for n in sorted(w.nodes)])
        w.run(until=600)
        writers = {node['tenant']: n for n, node in cfg['nodes'].items() if node['role'] == 'writer'}
        clock, began = w.nodes[writers[sorted(writers)[0]]], {}
        for step in v6.MIGRATION:
            began[step] = clock.wall() * 1000
            if step == '4':  # until now the classic ingesters took every write (dual write since step 2)
                fresh = (clock.wall() - 60) * 1000
                for t in cfg['tenants']:
                    newest = max((d[n].head(t) or {'max_t': 0})['max_t'] for n, p in d.processes.items()
                                 if p.role == 'ingester' and not p.node.get('partition_ingester'))
                    self.assertGreater(newest, fresh, t)
            done = v6.migrate_ingest(d, step)
            while not done.is_set():
                w.run(until=w.now() + 5)
            if step == '2':
                dual = clock.wall() * 1000  # every distributor now writes the log
            w.run(until=w.now() + (600 if step == '2' else 60))
        names = ['ingester-zone-%s-%d' % (z, k) for z in 'abc' for k in range(PER_ZONE)]
        self.assertEqual(sorted(n for n, p in d.processes.items() if p.role == 'ingester'), names)
        for n in names:
            ing = d[n]
            self.assertEqual((ing.consumer.partition, ing.consumer.group, ing.ring_key),
                             (int(n[-1]), n, 'partition-ingesters/ring'))
            self.assertEqual(ing.ship, not n.startswith('ingester-zone-c'))
        dist = [d[n] for n, p in d.processes.items() if p.role == 'distributor']
        self.assertEqual({(x.ingest is not None, x.send_to_ingesters) for x in dist}, {(True, False)})
        ring = dist[0].partitions.ring()
        self.assertEqual(ring.active_partition_ids(), list(range(PER_ZONE)))
        self.assertEqual({p: sorted(ring.owners(p)) for p in range(PER_ZONE)},
                         {p: ['ingester-zone-%s-%d' % (z, p) for z in 'abc'] for p in range(PER_ZONE)})
        settled = (clock.wall() - 30) * 1000
        for t in cfg['tenants']:
            got = stored(w, d, cfg, t)
            acked = [(k, ts) for k, (_, tss) in d[writers[t]].acked.items() for ts in tss if ts <= settled]
            self.assertGreater(len(acked), 0)
            self.assertEqual([a for a in acked if a[1] not in got.get(a[0], ())], [], t)
            # each zone consumes every partition, so since the dual write began every zone holds every sample, on the
            # volumes its renamed pods took over, except the scrape in flight when its own pods were flushed (step 8):
            # the flush lifts the TSDB's lowest valid time past the newest sample, and the records left in the log
            # for the renamed pods carry samples of that scrape
            zones = collections.defaultdict(lambda: collections.defaultdict(set))
            for name, one in held(w, d, t).items():
                for key, ts in one.items():
                    zones[name[:len('ingester-zone-a')]][key].update(ts)
            since = [a for a in acked if dual <= a[1]]
            self.assertGreater(len(since), 0)
            for zone, have in sorted(zones.items()):
                self.assertLessEqual(min(min(ts) for ts in have.values()), dual, (t, zone))
                flushed = began['8' + zone[-1]]
                self.assertEqual([a for a in since if a[1] not in have.get(a[0], ()) and not
                                  flushed - 30000 <= a[1] <= flushed], [], (t, zone))
            for n in names:  # each went on from its predecessor's committed offset: at most that scrape is refused
                lost = d[n].discarded(t)
                self.assertLessEqual(set(lost), {'sample-timestamp-too-old'}, (t, n))
                self.assertLessEqual(sum(lost.values()), cfg['tenants'][t]['active_series'], (t, n))
        w.end()
        self.assertEqual(w.errors, [])


if __name__ == '__main__':
    unittest.main()
