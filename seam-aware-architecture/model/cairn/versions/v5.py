"""Cairn v5: v4 at Mimir's shipped shape for shared control (spec Section 4, row v5), in simulation.

What changes from v4, with v5.json beside this file:
- **The rings are on gossip.** Every ring member and every querier runs one memberlist node that holds all five rings
  (`collectors/ring`, `distributor`, `store-gateway`, `ruler`, `compactor`). There is no Consul. `cfg['rings']['store']`
  may also be `consul`, or `multi` while a deployment moves between them (`migrate_kv`).
- **One overrides file** reaches every process that keeps a ring and the query-frontends, each through its own kubelet's
  sync and its own reload. The query-schedulers have it mounted, and Mimir's jsonnet does not name it to them
  (`-runtime-config.file` is missing from their arguments), so they go by their flags.
- **Limits are global and shuffle-sharded**, by the jsonnet's user classes scaled 1/1000: 30 Pareto tenants on 12
  ingesters, 3 distributors, 24 queriers, 6 store-gateways, 3 rulers and 2 each of the query path's front half.

**A process's start** (dskit's module order): the overrides file, then the memberlist cluster's fast join, then the
component. An ingester that reaches no member exits (`-memberlist.abort-if-fast-join-fails`, set on ingesters only), and
the kubelet starts it again after its backoff. Members are found through the `gossip-ring` headless service, which lists
the pods that are ready; so in a new deployment the first ingesters exit until some other pod has become ready. A pod is
ready at the first probe that finds its component running: 15 s after its start, then every 10 s.

**A rollout** (`Deployment.rollout`) replaces the pods of every workload side by side, as applying the new manifests
does, and within a workload one at a time: the pod stops gracefully (its component leaves its ring, then its process
leaves the cluster), a new one starts in its place, and the next follows when it is ready. Kubernetes surges the
stateless workloads, a new pod before an old one goes; here each has one pod away. Side by side matters: the first
ingester moved onto gossip exits until some other workload's new pod is ready.

**The writers' requests are scaled with the limits**: a tenth of the tenant's burst. A push spends the tenant's rate
before it is replicated, so a request that fails with 500 and is sent again spends it again. A request that is a large
part of the burst would turn a few retries into a 429, which Prometheus drops; 2,000 samples of 200,000 are not.

**Every write goes to a distributor of its own** (`idle_timeout` 0, a new connection each time), as behind a gateway
that balances requests. A distributor admits the tenant's rate divided by the number of distributors, so a writer that
keeps one connection has a third of its rate: with v4's kept connections the larger extra-small tenants lose samples.

**Clients come once every pod is ready.** Writes that arrive while the first ingesters are up land on those few. When
the ring has grown, each ingester's share of a tenant's series limit has shrunk below what the first ones hold, and they
refuse every series new to them until they compact: a running cluster that is scaled out meets this, a new one need not.

Writers and readers connect through a Service, so a new connection goes only to a ready distributor or query-frontend; a
kept connection stays until it ends. Every other role is started by v4's `start`, at second 0: caches, buckets and the
rules loader. Mimir's pods start from second 5 on, when the rules are stored: a ruler that lists them earlier puts an
empty listing in the shared metadata cache, and every ruler then works from it for 10 minutes.

Shared parameters:
- `cfg`: the version's configuration document, as `load` returns it
- `world`: the simulation World the nodes run in
- `rt`: the node's runtime, simulated or real
- `name`: the node's name, a key of `cfg['nodes']`
- `d`: the running Deployment, as `deploy_sim` returns it
"""
from __future__ import annotations

import json
from typing import Any, Iterator

from ..components.compactor import Compactor
from ..components.distributor import Distributor
from ..components.frontend import Frontend
from ..components.ingester import Ingester
from ..components.querier import Querier, Reader
from ..components.ruler import Ruler
from ..components.scheduler import Scheduler
from ..components.store_gateway import StoreGateway
from ..media.gossip import GossipNode
from ..media.kv import ConsensusClient
from ..media.multikv import MultiClient, multi_kv
from ..media.overrides import ConfigMap, Overrides, RuntimeConfig
from ..media.ring import ACTIVE, RingCodec
from ..workload import Tenant, Writer
from . import role_names, v4

CONFIG = __file__[:-len('.py')] + '.json'  # v5.json beside this file
RING_KEYS = ('collectors/ring', 'distributor', 'store-gateway', 'ruler', 'compactor')
GOSSIP = ('ingester', 'distributor', 'compactor', 'store-gateway', 'querier', 'ruler')  # gossip_ring_member: "true"
CLIENTS = ('writer', 'reader')
# The jsonnet passes -runtime-config.file to neither scheduler, so neither rereads the overrides (Part 1, T1's drops).
NO_RUNTIME_CONFIG = ('query-scheduler', 'ruler-query-scheduler')
MIMIR = (*GOSSIP, 'query-scheduler', 'query-frontend')
ORDER = v4.ORDER
STEPS = {  # multi_kv_config after each step of the migration page: (primary, mirror_enabled)
    1: ('consul', False), 2: ('consul', True), 3: ('memberlist', True), 4: ('memberlist', False),
    5: ('memberlist', False), 6: None}
READY_DELAY, READY_PERIOD = 15.0, 10.0  # the manifests' initialDelaySeconds; Kubernetes' default periodSeconds
FIRST_START = 5.0                       # the first pod starts after this: buckets, caches and rules are there by then
POLL = 0.5                              # how often a rollout looks whether a pod has stopped or become ready


def copy_config(doc: dict) -> dict:
    """A deep copy of `doc`, a configuration or overrides document, through JSON."""
    return json.loads(json.dumps(doc))  # configurations and the overrides file are JSON


def load(path: str = CONFIG) -> dict:
    """The configuration document at `path`, by default the JSON file beside this module."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def on_consul(cfg: dict) -> dict:
    """The same deployment with its rings on Consul: where the documented migration starts."""
    cfg = copy_config(cfg)
    cfg['rings'] = {'store': 'consul'}
    cfg['nodes'][cfg['kv']] = {'role': 'consensus'}
    return cfg


class Process:
    """One pod of a Mimir component: its stores and its overrides, and then the component itself."""

    def __init__(self, deployment: 'Deployment', name: str):
        self.deployment, self.name = deployment, name
        self.node = deployment.cfg['nodes'][name]
        self.role = self.node['role']
        self.store = deployment.store      # the pod's flags: a container restart keeps them, a rollout replaces them
        self.incarnation = 0               # how many times a rollout has replaced the pod
        self._reset()

    def _reset(self) -> None:
        self.rt: Any = None
        self.started: float | None = None
        self.overrides: Overrides | None = None
        self.gossip: GossipNode | None = None
        self.clients: list[MultiClient] = []
        self.component: Any = None
        self.ready = self.stopped = False

    async def main(self, rt: Any) -> None:
        """One incarnation of the process: mount the configuration, start the runtime-config watcher where the role
        reads it, fast-join memberlist where the role gossips (an ingester exits if it reaches no member), build the
        component, and for a distributor exit if it cannot register in the ring; readiness is then tracked in the
        background."""
        self._reset()
        self.deployment.pop(self.name, None)
        self.rt, cfg = rt, self.deployment.cfg
        self.started = self.deployment.world.now()
        self.deployment.config_map.mount(self.name)
        config = None
        if self.role not in NO_RUNTIME_CONFIG:
            config = RuntimeConfig(rt)
            await config.start()
        self.overrides = Overrides(config, cfg['limits'])
        if self.role in self.deployment.gossip_roles and self.store != 'consul':
            self.gossip = GossipNode(rt, self.deployment.members, self._codecs(rt), defer_join=True,
                                     **self.deployment.cfg.get('memberlist', {}))  # M10: absent in v5 and v6
            if not await self.gossip.fast_join() and self.role == 'ingester':
                self.deployment.exit(self, 'fast-join reached no member')
                return
        self.component = self.deployment[self.name] = self._component(rt)
        if self.role == 'distributor':  # the other ring members start again by themselves after a failed start
            await self.component.lifecycler.registered.wait()
            if self.component.lifecycler.error is not None:
                self.deployment.exit(self, 'cannot register in the ring')
                return
        rt.spawn(self._readiness(), 'readiness')

    def _codecs(self, rt: Any) -> dict:
        """The keys the process's memberlist node holds, each with its merge."""
        return {key: RingCodec(rt.wall) for key in RING_KEYS}

    def _kv(self) -> Any:
        """The components' `kv` parameter: a server's name, or a function from the process to a client."""
        kv = self.deployment.cfg['kv']
        if self.store == 'consul':
            return kv
        if self.store == 'memberlist':
            return lambda rt: self.gossip
        make = multi_kv({'consul': ConsensusClient(self.rt, kv), 'memberlist': self.gossip}, self.overrides, 'consul')

        def client(rt: Any) -> MultiClient:
            self.clients.append(make(rt))
            return self.clients[-1]
        return client

    def _component(self, rt: Any) -> Any:
        cfg, name, role, limits = self.deployment.cfg, self.name, self.role, self.overrides
        params = dict(self.node.get('params', {}))
        if role == 'query-scheduler':
            return Scheduler(rt, overrides=limits, **params)
        if role == 'query-frontend':
            return Frontend(rt, role_names(cfg, 'query-scheduler'), results_cache=role_names(cfg, 'results-cache'), **params)
        kv, ring = self._kv(), cfg['ring_key']
        if role == 'ingester':
            return Ingester(rt, bucket=cfg['bucket'], kv=kv, ring_key=ring, overrides=limits, **params)
        if role == 'distributor':
            return Distributor(rt, kv, ring_key=ring, overrides=limits, ingestion_rate_strategy='global', **params)
        if role == 'compactor':
            return Compactor(rt, cfg['bucket'], kv=kv, **params)
        if role == 'store-gateway':
            return StoreGateway(rt, kv, cfg['bucket'], instance_id=name, overrides=limits, **params)
        if role == 'querier':
            return Querier(rt, kv, cfg['bucket'], ring_key=ring, overrides=limits, **params)
        querier = dict(params.pop('querier', {}), ring_key=ring)
        distributor = dict(params.pop('distributor', {}), ring_key=ring)
        return Ruler(rt, kv, cfg['rules_bucket'], cfg['bucket'], instance_id=name, overrides=limits,
                     querier=querier, distributor=distributor, **params)

    async def _readiness(self) -> None:
        left = self.started + READY_DELAY - self.deployment.world.now()  # the kubelet counts from the container's start
        await self.rt.sleep(left if left >= 0 else left % READY_PERIOD)
        while not await self._running():
            await self.rt.sleep(READY_PERIOD)
        self.ready = True

    async def _running(self) -> bool:
        """Mimir's /ready: every service of the process runs; an ingester has also been ACTIVE for its minimum."""
        if self.role in ('query-scheduler', 'query-frontend'):
            return True
        if self.role == 'querier':
            return bool(self.component.ring.ring.desc['ingesters'])
        if self.role in ('distributor', 'compactor'):
            return self.component.running()
        lifecycler = self.component.lifecycler
        if lifecycler is None or lifecycler.state != ACTIVE:
            return False
        return await lifecycler.check_ready() if self.role == 'ingester' else True

    async def stop(self) -> None:
        """A graceful end: the component leaves its ring, and only then the process leaves the cluster."""
        self.ready = False
        stop = getattr(self.component, 'shutdown' if self.role == 'ingester' else 'stop', None)
        if stop is not None:
            await stop()
        if self.gossip is not None:
            await self.gossip.leave()
        self.stopped = True


class Done:
    def __init__(self) -> None:
        self._set = False

    def set(self) -> None:
        self._set = True

    def is_set(self) -> bool:
        return self._set


class Deployment(dict):
    """The running components by node name, as every version's `deploy_sim` returns them, with the processes around
    them, the ConfigMap they share, and the operator's two actions: publish a document and roll the pods."""

    process_class: type = Process
    gossip_roles: tuple[str, ...] = GOSSIP
    order: tuple[str, ...] = ORDER

    def __init__(self, world: Any, cfg: dict):
        super().__init__()
        self.world, self.cfg, self.store = world, cfg, cfg['rings']['store']
        self.processes: dict[str, Process] = {}
        self.exits: list[tuple[float, str, str]] = []  # (time, process, why): starts that gave up
        self._overrides = copy_config(cfg['overrides'])
        self._multi: tuple[str, bool] | None = None
        self.config_map = ConfigMap(world, 'overrides', self.document())

    def document(self) -> dict:
        """The overrides file as it was last published."""
        doc = {'overrides': copy_config(self._overrides)}
        if self._multi is not None:
            doc['multi_kv_config'] = {'primary': self._multi[0], 'mirror_enabled': self._multi[1]}
        return doc

    def publish(self, overrides: dict | None = None, **multi: Any) -> int:
        if overrides is not None:
            self._overrides = copy_config(overrides)
        if 'multi' in multi:
            self._multi = multi['multi']
        return self.config_map.publish(self.document())

    def service(self, *roles: str) -> list[str]:
        """The endpoints of the Kubernetes Service over these roles: the pods that are ready now."""
        return sorted(n for n, p in self.processes.items() if p.role in roles and p.ready and self.world.nodes[n].alive)

    def members(self) -> list[str]:
        """The `gossip-ring` headless service. Its selector is a label, so a pod still on Consul is not behind it."""
        return [n for n in self.service(*self.gossip_roles) if self.processes[n].gossip is not None]

    def exit(self, process: Process, why: str) -> None:
        self.exits.append((self.world.now(), process.name, why))
        self.world.after(0.0, lambda: self.world.crash(process.name))

    def start(self, name: str, disk_of: str | None = None) -> None:
        """A new pod; with `disk_of`, on the volume of that deleted pod."""
        process = self.processes[name] = self.process_class(self, name)
        rt = self.world.node(name, process.node.get('zone', 'z0'), disk_of=disk_of)
        delay = FIRST_START + self.cfg['pod_start_spread'] * rt.rng('pod.start').random()  # scheduling and container start

        async def first() -> None:
            await rt.sleep(delay)
            await process.main(rt)
        rt.spawn(first(), 'main')
        self.world.restart_policy(name, process.main)

    def rollout(self, names: list[str], store: str) -> Done:
        """Replace the pods with ones whose flags name `store`: the workloads side by side, one pod at a time in each."""
        self.store, done = store, Done()
        roles = sorted({self.processes[n].role for n in names}, key=self.order.index)
        work = [self._roll([n for n in names if self.processes[n].role == role], store) for role in roles]

        def tick() -> None:
            work[:] = [w for w in work if next(w, done) is not done]
            if work:
                self.world.after(POLL, tick)
            else:
                done.set()
        self.world.after(0.0, tick)
        return done

    def _roll(self, names: list[str], store: str) -> Iterator[None]:
        for name in names:
            p = self.processes[name]
            while p.component is None:  # between an exit and its next start there is no process to stop
                yield
            p.rt.spawn(p.stop(), 'stop')
            rt = p.rt
            while not p.stopped and p.rt is rt and self.world.nodes[name].alive:
                yield
            self.world.crash(name)
            p.store, p.incarnation = store, p.incarnation + 1
            self.world.restart_policy(name, p.main)
            self.world.restart(name, p.main)
            yield
            while not p.ready:
                yield


def start_outside(d: Deployment, rt: Any, name: str) -> Any:
    """Start node `name`, one that is not a Mimir process (a client, the bucket, a cache, a broker), on `rt`."""
    node = d.cfg['nodes'][name]
    params = dict(node.get('params', {}))
    if node['role'] == 'writer':
        t = d.cfg['tenants'][node['tenant']]
        return Writer(rt, lambda: d.service('distributor'),
                      Tenant(node['tenant'], t['active_series'], t.get('churn_per_h', 0.0)), **params)
    if node['role'] == 'reader':
        return Reader(rt, lambda: d.service('query-frontend'), node['tenant'], **params)
    return v4.start(rt, name, d.cfg)


def deploy_sim(world: Any, cfg: dict) -> Deployment:
    """Every node as a host of `world`; the processes of Mimir start at their own moments, `pod_start_spread` seconds apart at most."""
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
        if cfg['nodes'][name]['role'] in CLIENTS:
            clients.append((name, rt))
        else:
            d[name] = start_outside(d, rt, name)

    def admit() -> None:
        if all(p.ready for p in d.processes.values()):
            for name, rt in clients:
                d[name] = start_outside(d, rt, name)
        else:
            world.after(POLL, admit)
    world.after(POLL, admit)
    return d


def migrate_kv(d: Deployment, step: int) -> Done:
    """One step of Mimir's page "Migrate from Consul to memberlist KV store for hash rings without downtime". Steps 1 and
    5 roll every pod that keeps a ring; the others only publish the file, so their end is the change's beginning.
    Step 5 also removes Consul, once the last pod that could read it is gone."""
    d.publish(multi=STEPS[step])
    if step not in (1, 5):
        done = Done()
        done.set()
        return done
    names = [n for role in ORDER if role in GOSSIP for n in role_names(d.cfg, role)]
    done = d.rollout(names, 'multi' if step == 1 else 'memberlist')
    if step == 5:
        consul = d.cfg['kv']

        def remove() -> None:
            if done.is_set():
                d.world.crash(consul, host=True)
                d.pop(consul, None)
            else:
                d.world.after(POLL, remove)
        d.world.after(POLL, remove)
    return done
