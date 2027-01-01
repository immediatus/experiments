"""Cairn v6: v5 with ingest storage (spec Section 4, row v6), in simulation; and Mimir's in-cluster migration to it.

What changes from v5, with v6.json beside this file (built from v5.json by `build`):
- **Writes go to a log.** Three brokers hold the topic's 8 partitions, each on all three, leaders spread over them,
  `min.insync.replicas` 2. A distributor produces each tenant's series to the active partitions of its
  partition shard, in one synchronous produce, and answers once every record is acknowledged (5 s remote timeout, as
  the jsonnet sets it under ingest storage; the ruler's embedded distributor keeps the 2 s default, as the jsonnet
  leaves it).
- **Ingesters consume.** Three zones of four ingesters (`ingester-zone-{a,b,c}-{0..3}`): each consumes the partition
  named by its pod's ordinal, so each of the 4 partitions has three owners, one per zone. An ingester replays its WAL,
  catches up on its partition, joins the instance ring, and only then starts its partition lifecycler, which creates the
  partition and turns it ACTIVE after 10 s of an owner. Offsets are committed every 5 s after the WAL is synced; the
  last produced offset is polled every 500 ms (the jsonnet's values). Zone c ships no blocks (the jsonnet sets
  `-blocks-storage.tsdb.ship-interval=0` there).
- **The partition ring is one more key in gossip**, `ingester-partitions` (the jsonnet's empty prefix), held by every
  gossip member next to the five rings, and so is the dedicated instance ring of the migration, `partition-ingesters/ring`.
- **Reads.** Queriers ask one owner per partition of the tenant's shard with lookback. Query-frontends poll the last
  produced offsets of the partitions in their partition ring; under the jsonnet they do not join
  gossip, so that ring stays empty and strong reads carry no offsets: each ingester waits for its own lookup. A
  frontend whose node has `join_gossip` joins the cluster and sends offsets (scenario 9).
- **Rules are evaluated remotely**: rulers send rule queries to the ruler query path (2 ruler
  query-frontends, 2 ruler query-schedulers, 4 ruler queriers), strongly for rules that read an earlier rule of their
  group; their recorded samples go to the log through the ruler's embedded distributor.
- **Partition shards** follow the jsonnet: the flag default is 1 (`ingester_partitions_shard_size`), and each user
  class gets its ingester shard over 3, at least 1. With 4 partitions the two smallest classes have 1 and 2, and every
  larger class has all 4.

**What each process runs comes from the jsonnet's switches**, `cfg['ingest']`, as its arguments come from them in the
manifests: `enabled` (ingest storage for every component), `dedicated_prefix` (ingesters on `partition-ingesters/`),
and the migration's `write_to_partition_ingesters`, `write_to_classic_ingesters`, `ignore_errors`, `max_wait` and
`querier`. A fresh v6 has `enabled` on. A process reads them when it starts, so a change reaches it at its next start.

**The migration** (`classic`, `migrate_ingest`) follows Mimir 3.2.7's jsonnet tests of the in-cluster procedure
(`operations/mimir-tests/test-ingest-storage-migration-step-*`); each step replaces the workloads whose pod template
changes in that step's generated manifests (`MIGRATION`). It starts at step 0, which already has what the procedure
requires: classic ingesters in three zones (the procedure overrides only the per-zone StatefulSets), ruler remote
evaluation, automated downscale, shuffle sharding. Steps 10 to 12 (autoscaling, ring tokens) are not modelled.

Everything else is v5's: the overrides file, the start order, readiness, rollouts, and clients that come once every pod
is ready. Mimir's pods start from second 5, so no ingester registers as a partition owner in wall second 0, where
dskit's merge would read its timestamp as missing.

Shared parameters:
- `cfg`: the version's configuration document, as `load` returns it
- `world`: the simulation World the nodes run in
- `rt`: the node's runtime, simulated or real
- `name`: the node's name, a key of `cfg['nodes']`
- `d`: the running Deployment, as `deploy_sim` returns it
- `v5cfg`: v5's configuration document, the base v6 is derived from
- `per_zone`: the ingesters in each of the three zones
"""
from __future__ import annotations

from typing import Any, Iterator

from ..components.distributor import Distributor
from ..components.frontend import Frontend, OffsetsReader
from ..components.ingester import Ingester
from ..components.querier import Querier, Reader
from ..components.ruler import Ruler
from ..components.scheduler import Scheduler
from ..media.kv import ConsensusClient
from ..media.log import Consumer, LogBroker, Producer
from ..media.partition_ring import PartitionCodec, PartitionRing, PartitionRingWatcher, partition_of
from ..media.ring import RingCodec
from ..rt.api import RpcError, RpcTimeout, RpcUnavailable
from ..workload import Tenant, Writer
from . import role_names, v4, v5

CONFIG = __file__[:-len('.py')] + '.json'  # v6.json beside this file
PARTITION_KEY = 'ingester-partitions'    # the jsonnet's -ingester.partition-ring.prefix ''
INSTANCE_RING = 'partition-ingesters/ring'  # the jsonnet's dedicated -ingester.ring.prefix, and dskit's key
GOSSIP = (*v5.GOSSIP, 'ruler-querier')
QUERY_PATHS = {'query-frontend': 'query-scheduler', 'ruler-query-frontend': 'ruler-query-scheduler'}
MIMIR = (*GOSSIP, 'query-scheduler', 'query-frontend', 'ruler-query-scheduler', 'ruler-query-frontend')
ORDER = ('consensus', 'bucket', 'log-broker', 'results-cache', 'chunks-cache', 'index-cache', 'metadata-cache',
         'rules-loader', 'ingester', 'distributor', 'compactor', 'store-gateway', 'query-scheduler',
         'ruler-query-scheduler', 'querier', 'ruler-querier', 'query-frontend', 'ruler-query-frontend', 'ruler',
         'writer', 'reader')
ZONES = ('a', 'b', 'c')
LOG_DEFAULTS = {'commit_interval': 5.0, 'lpo_poll': 0.5}  # the jsonnet's consumer and offset-poll settings
OFF = {'enabled': False, 'dedicated_prefix': False, 'write_to_partition_ingesters': False,
       'write_to_classic_ingesters': False, 'ignore_errors': False, 'max_wait': 0.0, 'querier': False}
REMOTE_TIMEOUT = 5.0  # the jsonnet's -distributor.remote-timeout under ingest storage (distributors only)
# The migration's steps, and the workloads whose pod template each changes (the generated manifests of Mimir 3.2.7's
# jsonnet tests). 8 and 9 go zone by zone, as the jsonnet's comment on the retained volumes says they are done.
MIGRATION = ('1', '2', '3', '4', '5a', '5b', '6', '7', '8a', '9a', '8b', '9b', '8c', '9c')
ROLLED = {
    '1': ('distributor', 'ingester', 'querier', 'ruler', 'ruler-querier'),  # the partition shard flag
    '2': ('distributor', 'ruler'),
    '3': ('querier', 'query-frontend', 'ruler-querier', 'ruler-query-frontend'),
    '4': ('distributor', 'ruler'),
    '7': ('compactor', 'distributor', 'ingester', 'query-scheduler', 'ruler', 'ruler-query-scheduler', 'store-gateway'),
}
SWITCHES = {
    '2': {'write_to_partition_ingesters': True, 'write_to_classic_ingesters': True},
    '3': {'querier': True},
    '4': {'write_to_classic_ingesters': False},
    '7': {'enabled': True, 'dedicated_prefix': True, 'write_to_partition_ingesters': False, 'querier': False},
}


def load(path: str = CONFIG) -> dict:
    """The configuration document at `path`, by default the JSON file beside this module."""
    return v5.load(path)


def assignment(cfg: dict) -> dict[int, list[str]]:
    """Each partition on every broker, leaders spread: partition p is led by broker p mod n."""
    brokers, n = cfg['log']['brokers'], len(cfg['log']['brokers'])
    return {p: [brokers[(p + k) % n] for k in range(n)] for p in range(cfg['log']['partitions'])}


def leaders(cfg: dict) -> dict[int, str]:
    """The broker that leads each partition, from `assignment`."""
    return {p: replicas[0] for p, replicas in assignment(cfg).items()}


def _partition_shards(cfg: dict) -> None:
    """The jsonnet's `ingest_storage_partitions_enabled`: the flag default 1, and each class its ingester shard over 3."""
    cfg['limits']['ingestion_partitions_tenant_shard_size'] = 1
    for limits in cfg['overrides'].values():
        if 'ingestion_tenant_shard_size' in limits:
            limits['ingestion_partitions_tenant_shard_size'] = max(1, limits['ingestion_tenant_shard_size'] // 3)


def _common(v5cfg: dict) -> dict:
    """What a fresh v6 and the migration's step 0 share: the log, the ruler query path, the binary's ingest defaults."""
    cfg = v5.copy_config(v5cfg)
    cfg['version'] = 6
    cfg['partition_ring_key'] = PARTITION_KEY
    cfg['log'] = {'brokers': ['kafka-0', 'kafka-1', 'kafka-2'], 'partitions': 8, 'replication_factor': 3,
                  'min_insync_replicas': 2}
    cfg['limits'] = dict(cfg['limits'], ingestion_partitions_tenant_shard_size=0,
                         ingestion_partitions_tenant_write_shard_size=0,
                         ingest_storage_read_consistency='eventual')  # -ingest-storage.read-consistency
    nodes, old = {}, cfg['nodes']
    for name in cfg['log']['brokers']:
        nodes[name] = {'role': 'log-broker'}
    for name, node in old.items():
        if node['role'] != 'ingester':
            nodes[name] = node
    first = {role: next(dict(n) for n in old.values() if n['role'] == role)
             for role in ('query-frontend', 'query-scheduler', 'querier')}
    for k in (1, 2):
        nodes['ruler-qf%d' % k] = dict(first['query-frontend'], role='ruler-query-frontend')
        nodes['ruler-qs%d' % k] = dict(first['query-scheduler'], role='ruler-query-scheduler')
    params = dict(first['querier'].get('params', {}), schedulers=['ruler-qs1', 'ruler-qs2'])
    for k in range(1, 5):
        nodes['ruler-q%d' % k] = {'role': 'ruler-querier', 'params': params}
    cfg['nodes'] = nodes
    return cfg


def _zone_ingesters(cfg: dict, per_zone: int, ship_c: bool) -> None:
    for z in ZONES:
        for k in range(per_zone):
            node = {'role': 'ingester', 'zone': 'zone-%s' % z}
            if z == 'c' and not ship_c:
                node['params'] = {'ship': False}
            cfg['nodes']['ingester-zone-%s-%d' % (z, k)] = node


def build(v5cfg: dict, per_zone: int = 4) -> dict:
    """v6.json from v5.json: the changes listed in this module's docstring, and nothing else."""
    cfg = _common(v5cfg)
    cfg['ingest'] = dict(OFF, enabled=True)
    _partition_shards(cfg)
    _zone_ingesters(cfg, per_zone, ship_c=False)
    return cfg


def classic(v5cfg: dict, per_zone: int = 4) -> dict:
    """The migration's step 0: v5 with the log, remote rule evaluation, and classic ingesters in three zones."""
    cfg = _common(v5cfg)
    cfg['ingest'] = dict(OFF)
    cfg['migration'] = {'per_zone': per_zone}
    _zone_ingesters(cfg, per_zone, ship_c=True)
    return cfg


class NotJoined:
    """The partition ring of a process outside the gossip cluster: it never sees a partition."""

    def ring(self) -> PartitionRing:
        return PartitionRing(None)


class Process(v5.Process):
    """A pod of v6: v5's, with the partition ring and the dedicated instance ring in gossip, and its arguments from
    the jsonnet's switches."""

    def _codecs(self, rt: Any) -> dict:
        return dict(super()._codecs(rt), **{PARTITION_KEY: PartitionCodec(rt.wall), INSTANCE_RING: RingCodec(rt.wall)})

    def _partitions(self, rt: Any) -> Any:
        if self.gossip is None:
            return NotJoined()
        return PartitionRingWatcher(rt, self.gossip, PARTITION_KEY)

    def _switches(self) -> dict:
        return self.deployment.cfg['ingest']

    def _ring(self, reads: bool) -> str:
        """The instance ring a process looks ingesters up in (`-ingester.ring.prefix`): the read path moves to the
        dedicated prefix with the querier switch (step 3), the write path when ingest storage is enabled (step 7)."""
        s = self._switches()
        dedicated = (s['querier'] and reads) or (s['enabled'] and s['dedicated_prefix'])
        return INSTANCE_RING if dedicated else self.deployment.cfg['ring_key']

    def _write_args(self, rt: Any, distributor: bool) -> dict:
        """A distributor's (or a ruler's embedded distributor's) ingest-storage arguments."""
        s = self._switches()
        if not (s['enabled'] or s['write_to_partition_ingesters']):
            return {}
        args = {'ingest': Producer(rt, leaders(self.deployment.cfg)), 'partitions': self._partitions(rt),
                'send_to_ingesters': s['write_to_classic_ingesters'], 'ignore_ingest_errors': s['ignore_errors'],
                'ingest_max_wait': s['max_wait']}
        if distributor:
            args['remote_timeout'] = REMOTE_TIMEOUT
        return args

    def _component(self, rt: Any) -> Any:
        cfg, name, role, limits = self.deployment.cfg, self.name, self.role, self.overrides
        s = self._switches()
        params = dict(self.node.get('params', {}))
        params.pop('join_gossip', None)
        reads = s['enabled'] or s['querier']
        if role in ('query-scheduler', 'ruler-query-scheduler'):
            return Scheduler(rt, overrides=limits, **params)
        if role in QUERY_PATHS:
            offsets = OffsetsReader(rt, leaders(cfg), self._partitions(rt), poll=LOG_DEFAULTS['lpo_poll']) if reads else None
            return Frontend(rt, role_names(cfg, QUERY_PATHS[role]), results_cache=role_names(cfg, 'results-cache'),
                            offsets=offsets, **params)
        kv = self._kv()
        if role == 'ingester' and (s['enabled'] or self.node.get('partition_ingester')):
            group = params.pop('consumer_group', name)
            consumer = Consumer(rt, leaders(cfg), group, partition_of(name),
                                commit_interval=LOG_DEFAULTS['commit_interval'])
            ring = INSTANCE_RING if self.node.get('partition_ingester') or s['dedicated_prefix'] else cfg['ring_key']
            return Ingester(rt, bucket=cfg['bucket'], kv=kv, ring_key=ring, zone=self.node.get('zone', ''),
                            overrides=limits, consumer=consumer, partitions=self._partitions(rt),
                            partition_kv=lambda _: self.gossip, partition_key=PARTITION_KEY,
                            lpo_poll=LOG_DEFAULTS['lpo_poll'], **params)
        if role == 'distributor':
            return Distributor(rt, kv, ring_key=self._ring(False), overrides=limits, ingestion_rate_strategy='global',
                               **self._write_args(rt, True), **params)
        if role in ('querier', 'ruler-querier'):
            extra = {'partitions': self._partitions(rt)} if reads else {}
            return Querier(rt, kv, cfg['bucket'], ring_key=self._ring(True), overrides=limits, **extra, **params)
        if role == 'ruler':
            querier = dict(params.pop('querier', {}), ring_key=self._ring(True))
            distributor = dict(params.pop('distributor', {}), ring_key=self._ring(False), **self._write_args(rt, False))
            return Ruler(rt, kv, cfg['rules_bucket'], cfg['bucket'], instance_id=name, overrides=limits,
                         querier=querier, distributor=distributor,
                         query_frontends=role_names(cfg, 'ruler-query-frontend'), **params)
        return super()._component(rt)

    async def _running(self) -> bool:
        if self.role in ('ruler-query-scheduler', 'ruler-query-frontend'):
            return True
        if self.role == 'ruler-querier':
            return bool(self.component.ring.ring.desc['ingesters'])
        return await super()._running()


class Deployment(v5.Deployment):
    process_class = Process
    order = ORDER

    def __init__(self, world: Any, cfg: dict):
        super().__init__(world, cfg)
        joined = tuple(n for n, node in cfg['nodes'].items() if node.get('params', {}).get('join_gossip'))
        self.gossip_roles = GOSSIP + tuple(cfg['nodes'][n]['role'] for n in joined if cfg['nodes'][n]['role']
                                           not in GOSSIP)
        self._operator: Any = None

    def members(self) -> list[str]:
        return [n for n in self.service(*GOSSIP, *QUERY_PATHS) if self.processes[n].gossip is not None]

    def sequence(self, work: Iterator[None]) -> v5.Done:
        """Run an operator's procedure, one look every half second, until it ends."""
        done = v5.Done()

        def tick() -> None:
            if next(work, done) is done:
                done.set()
            else:
                self.world.after(v5.POLL, tick)
        self.world.after(0.0, tick)
        return done

    def wait(self, done: v5.Done) -> Iterator[None]:
        while not done.is_set():
            yield

    def operator(self) -> Any:
        """The rollout-operator's host, which calls the prepare-downscale endpoint of pods it is about to remove."""
        if self._operator is None:
            self._operator = self.world.node('rollout-operator')
        return self._operator

    def scale_down(self, names: list[str]) -> Iterator[None]:
        """The rollout-operator's prepared downscale of these pods, all at once (`podManagementPolicy: Parallel`):
        prepare-shutdown on each, retried until it answers, then each pod stops gracefully and is deleted."""
        rt, prepared = self.operator(), set()

        async def prepare(name: str) -> None:
            while True:
                try:
                    await rt.rpc(name, 'ingester_prepare_shutdown', {}, 5.0)
                    prepared.add(name)
                    return
                except (RpcError, RpcTimeout, RpcUnavailable):
                    await rt.sleep(5.0)
        for name in names:
            rt.spawn(prepare(name), 'prepare-downscale')
        while len(prepared) < len(names):
            yield
        for name in names:
            p = self.processes[name]
            p.rt.spawn(p.stop(), 'stop')
        while not all(self.processes[n].stopped or not self.world.nodes[n].alive for n in names):
            yield
        for name in names:
            self.world.delete(name)
            self.config_map.unmount(name)
            self.processes.pop(name)
            self.pop(name, None)

    def add(self, names: list[str], disks: dict[str, str] | None = None) -> Iterator[None]:
        for name in names:
            self.start(name, disk_of=(disks or {}).get(name))
        while not all(self.processes[n].ready for n in names):
            yield


def migrate_ingest(d: Deployment, step: str) -> v5.Done:
    """One step of Mimir's in-cluster migration to ingest storage (`MIGRATION`); the returned Done is set when the
    step's pods are replaced, added or removed and every new one is ready."""
    return d.sequence(_step(d, step))


def _step(d: Deployment, step: str) -> Iterator[None]:
    cfg, per_zone = d.cfg, d.cfg['migration']['per_zone']
    if step == '1':
        _partition_shards(cfg)
        d.publish(overrides=cfg['overrides'])
        new = []
        for z in ZONES:
            for k in range(per_zone):
                name = 'ingester-zone-%s-partition-%d' % (z, k)
                params = {'consumer_group': 'ingester-zone-%s-%d' % (z, k)}
                if z == 'c':
                    params['ship'] = False
                cfg['nodes'][name] = {'role': 'ingester', 'zone': 'zone-%s' % z, 'partition_ingester': True,
                                      'params': params}
                new.append(name)
        rolled = d.rollout(sorted(n for n, p in d.processes.items() if p.role in ROLLED['1']), d.store)
        yield from d.add(new)
        yield from d.wait(rolled)
        return
    if step in SWITCHES:
        cfg['ingest'].update(SWITCHES[step])
        names = sorted(n for n, p in d.processes.items() if p.role in ROLLED[step])
        yield from d.wait(d.rollout(names, d.store))
        return
    if step == '5b':  # zone a leads, b follows a, c follows b, with no wait between zones (step 5a)
        for z in ZONES:
            yield from d.scale_down(['ingester-zone-%s-%d' % (z, k) for k in range(per_zone)])
        return
    if step[0] == '8':
        yield from d.scale_down(['ingester-zone-%s-partition-%d' % (step[1], k) for k in range(per_zone)])
        return
    if step[0] == '9':  # the StatefulSet recreated under the classic name, on the partition ingesters' volumes
        z, disks = step[1], {}
        for k in range(per_zone):
            old, new = 'ingester-zone-%s-partition-%d' % (z, k), 'ingester-zone-%s-%d' % (z, k)
            node = cfg['nodes'].pop(old)
            params = {key: v for key, v in node.get('params', {}).items() if key != 'consumer_group'}
            cfg['nodes'][new] = dict({'role': 'ingester', 'zone': node['zone']}, **({'params': params} if params else {}))
            disks[new] = old
        yield from d.add(sorted(disks), disks)
        return
    if step == '6':  # the classic StatefulSets, already at 0 replicas, are deleted
        for z in ZONES:
            for k in range(per_zone):
                cfg['nodes'].pop('ingester-zone-%s-%d' % (z, k))
        return
    if step != '5a':  # 5a sets a StatefulSet label: no pod changes
        raise ValueError('unknown migration step %r' % step)


# The roles real mode starts, those test_v6's real-mode test deploys: the write path through the log and a strong
# read. The ruler's query path, the caches, the compactor and the store-gateways, and gossip rings, run in the
# simulation only.
REAL_ROLES = ('consensus', 'log-broker', 'bucket', 'ingester', 'distributor', 'querier')


def real_problems(cfg: dict) -> list[str]:
    """What keeps the configuration `cfg` from starting whole on the real runtime, empty when nothing does."""
    problems = []
    outside = sorted({node['role'] for node in cfg['nodes'].values()} - set(REAL_ROLES))
    if outside:
        problems.append('roles %s run in the simulation only' % ', '.join(outside))
    if cfg['rings']['store'] != 'consul':
        problems.append('rings on %s are gossip, which runs in the simulation only; real mode keeps them on Consul'
                        % cfg['rings']['store'])
    if cfg['nodes'].get(cfg['kv'], {}).get('role') != 'consensus':
        problems.append('no consensus node named %r for the rings and partitions' % cfg['kv'])
    return problems


def start(rt: Any, name: str, cfg: dict) -> Any:
    """A node of a v6 configuration on the real runtime, outside the pod model: rings and partitions on `cfg['kv']`.
    Only REAL_ROLES start; the simulation's processes build their components in `Process._component`, over gossip."""
    node = cfg['nodes'][name]
    role, params = node['role'], dict(node.get('params', {}))
    if role not in REAL_ROLES:
        raise ValueError('role %r of node %s runs in the simulation only; real mode starts %s'
                         % (role, name, ', '.join(REAL_ROLES)))
    lead, kv, ring = leaders(cfg), cfg['kv'], cfg['ring_key']

    def partitions() -> PartitionRingWatcher:
        return PartitionRingWatcher(rt, ConsensusClient(rt, kv), cfg['partition_ring_key'])
    if role == 'log-broker':
        return LogBroker(rt, assignment(cfg), min_insync_replicas=cfg['log']['min_insync_replicas'], **params)
    if role == 'ingester':
        consumer = Consumer(rt, lead, name, partition_of(name), commit_interval=LOG_DEFAULTS['commit_interval'])
        return Ingester(rt, bucket=cfg['bucket'], kv=kv, ring_key=ring, zone=node.get('zone', ''), consumer=consumer,
                        partitions=partitions(), partition_kv=kv, partition_key=cfg['partition_ring_key'],
                        lpo_poll=LOG_DEFAULTS['lpo_poll'], **params)
    if role == 'distributor':
        return Distributor(rt, kv, ring_key=ring, ingest=Producer(rt, lead), partitions=partitions(),
                           remote_timeout=REMOTE_TIMEOUT, **params)
    if role == 'querier':
        return Querier(rt, kv, cfg['bucket'], ring_key=ring, partitions=partitions(), **params)
    return v4.start(rt, name, cfg)


def start_outside(d: Deployment, rt: Any, name: str) -> Any:
    """Start node `name`, one that is not a Mimir process (a client, the bucket, a cache, a broker), on `rt`."""
    node = d.cfg['nodes'][name]
    params = dict(node.get('params', {}))
    if node['role'] == 'log-broker':
        return LogBroker(rt, assignment(d.cfg), min_insync_replicas=d.cfg['log']['min_insync_replicas'], **params)
    if node['role'] == 'writer':
        t = d.cfg['tenants'][node['tenant']]
        return Writer(rt, lambda: d.service('distributor'),
                      Tenant(node['tenant'], t['active_series'], t.get('churn_per_h', 0.0)), **params)
    if node['role'] == 'reader':
        return Reader(rt, lambda: d.service('query-frontend'), node['tenant'], **params)
    return v4.start(rt, name, d.cfg)


def deploy_sim(world: Any, cfg: dict) -> Deployment:
    """v5's deploy_sim over v6's roles: the brokers start with the other stores at second 0."""
    unknown = sorted(n for n, node in cfg['nodes'].items() if node['role'] not in ORDER)
    if unknown:
        raise ValueError('unknown role %r for node %s' % (cfg['nodes'][unknown[0]]['role'], unknown[0]))
    d, clients = Deployment(world, cfg), []
    for name in sorted(cfg['nodes'], key=lambda n: (ORDER.index(cfg['nodes'][n]['role']), n)):
        if cfg['nodes'][name]['role'] in MIMIR:
            d.start(name)
            continue

        async def main(rt: Any, name: str = name) -> None:
            d[name] = start_outside(d, rt, name)
        world.restart_policy(name, main)
        rt = world.node(name, cfg['nodes'][name].get('zone', 'z0'))
        if cfg['nodes'][name]['role'] in v5.CLIENTS:
            clients.append((name, rt))
        else:
            d[name] = start_outside(d, rt, name)

    def admit() -> None:
        if all(p.ready for p in d.processes.values()):
            for name, rt in clients:
                d[name] = start_outside(d, rt, name)
        else:
            world.after(v5.POLL, admit)
    world.after(v5.POLL, admit)
    return d
