"""The ruler (v4): Mimir 3.2.7's `pkg/ruler` with internal evaluation, and the vendored Prometheus
`rules` group loop.

**Rule storage** (`storage.go`, `rulestore/bucketclient`): rule groups live in their own bucket at
`rules/<tenant>/<b64url(namespace)>/<b64url(group)>`. With a cache configured, the bucket is wrapped in a
caching bucket with ID "ruler" that caches every listing whose directory is not `''` and every object
under `rules/`, all for the poll interval. The rule store lists tenants through its `rules` prefix, so
the tenants listing reaches the cache as `rules/` and is cached too, although the code's comment says
it is meant not to be. Listings are never invalidated; a write through the caching bucket deletes the
object's entries.

**Ownership** (`ruler.go` tokenForGroup, instanceOwnsRuleGroup; `ruler_ring.go`): each group belongs to
the first instance the ruler ring (RF 1) returns for FNV-32a of `tenant/namespace/group`: under an op
of JOINING or ACTIVE instances for the initial sync, of ACTIVE ones after it. A group whose ring lookup
fails is skipped. The ring ignores unhealthy instances, but a lookup walks past an instance only for its
state, so an owner past its heartbeat timeout is still the one instance found, and the lookup fails:
its groups run nowhere. Forgetting it, two timeouts after its last heartbeat, does not change the
healthy members the ruler watches, so no sync follows; the next periodic sync hands its groups over.
With `overrides`, a tenant's `ruler_tenant_shard_size` above 0 limits its groups to its shuffle shard of the
rulers, and the owner is looked up there; the embedded querier and distributor read the same overrides, and
the distributor has no rate limit (Mimir gives the ruler's the infinite strategy).

**Lifecycle** (`ruler.go` starting, run, syncRules): register JOINING with 128 tokens, sync (three
attempts, dskit backoff 3 s to 15 s), go ACTIVE, then sync every poll interval (10 min, +-10% drawn
once) and whenever the ring's healthy ACTIVE members change (checked every 5 s, +-20%). A sync lists
the tenants, lists each tenant's groups, keeps the owned ones, loads them (10 at a time) and hands the
full set to the manager. A failed listing or load leaves the running groups as they are.

**Config API** (`api.go`, `ruler.go` NotifySyncRulesAsync, notifySyncRules, SyncRules;
`ruler_sync_queue.go`): `set_rule_group` writes a group through the rule store, so a cache's entries
for it are invalidated, and puts the tenant in an outbound set (with `sync_rules_on_changes`, Mimir's
default). Each ruler drains its outbound set every 10 s, from its start, into a SyncRules call to every
healthy JOINING or ACTIVE ruler, fire and forget; a receiver puts the tenants in its inbound set, drained
every 10 s into the run loop, which takes them when it is next free. Those tenants alone are synced
(reason api-change): their groups listed past the cache, the listing stored all the same, then loaded
through it, and only their groups replaced (SyncPartialRuleGroups). A write straight to the bucket
notifies no one and waits for the next poll.

**Groups** (Prometheus `rules/group.go` run, EvalTimestamp, Eval; `manager.go` Update): a group kept
unchanged keeps running; a changed one is stopped, its evaluation in flight allowed to finish, and
started anew; a group no longer owned is stopped. A group waits for the first slot on its grid after
start, `interval` apart, offset by the hash of its name and file. At each tick of a Go ticker (one tick
held), the iterations missed since the last slot are counted and the evaluation is stamped with the
latest slot.

**Rules:** Cairn has no PromQL. A recording rule counts the series one selector matches with a sample in
the 5-minute lookback ending at the slot minus the evaluation delay (1 min, Prometheus's query offset),
queried through an embedded querier, and writes one sample at that time through an embedded
distributor. An empty count writes nothing. A failure is the user's if it is a 4xx other than 429, else
the operator's (`rulerErrorClassifier`).

**Remote evaluation (v6)** (`remotequerier.go`, `rule_query_consistency.go`; Prometheus `buildDependencyMap`).
With `query_frontends`, a rule's query goes to a query-frontend (one of the list at random, as a Kubernetes
Service spreads connections) within the querier's timeout (2 min); a failure other than a 4xx is retried up to
3 times, backing off from 100 ms to 2 s. A rule reads strongly when it depends on an earlier rule of its group
(its selector's metric name is an earlier rule's name), and every rule of a group does when some selector has no
metric name, as the dependencies cannot be told then; a group of one rule never does. The level travels with the
query, to the remote frontend or the embedded querier. Not modelled: the retry rate limit (170 per second).
"""
from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from cairn.components.distributor import Distributor
from cairn.components.querier import Querier
from cairn.media.bucket import BucketClient, BucketError, NotFound
from cairn.media.bucketcache import CachingBucket, CachingBucketConfig
from cairn.media.cache import CacheClient
from cairn.media.kv import Backoff, ConsensusClient
from cairn.media.ring import ACTIVE, IGNORE_UNHEALTHY, JOINING, EmptyRing, Lifecycler, Op, RingClient, TooFewReplicas
from cairn.media.sync import Gate, Ticker, wait_for
from cairn.rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable
from cairn.series import HttpError, http_status

DEFAULTS: dict[str, Any] = {
    'evaluation_interval': 60.0,             # -ruler.evaluation-interval
    'poll_interval': 600.0,                  # -ruler.poll-interval
    'evaluation_delay': 60.0,                # -ruler.evaluation-delay-duration
    'lookback': 300.0,                       # Prometheus -query.lookback-delta
    'ring_check_period': 5.0,                # RingCheckPeriod (not a flag)
    'num_tokens': 128,                       # -ruler.ring.num-tokens
    'heartbeat_period': 15.0,                # -ruler.ring.heartbeat-period
    'heartbeat_timeout': 60.0,               # -ruler.ring.heartbeat-timeout
    'auto_forget_periods': 2,                # -ruler.ring.auto-forget-unhealthy-periods
    'bucket_timeout': 120.0,
    'rule_storage_cache': None,              # -ruler-storage.cache.memcached.addresses
    'rule_storage_cache_client': {'timeout': 0.5, 'max_item_size': 1024 * 1024},  # jsonnet
    'sync_rules_on_changes': True,           # -ruler.sync-rules-on-changes-enabled
    'outbound_sync_queue_poll_interval': 10.0,  # -ruler.outbound-sync-queue-poll-interval
    'inbound_sync_queue_poll_interval': 10.0,   # -ruler.inbound-sync-queue-poll-interval
    'grpc_client_keepalive_time': 20.0,      # -ruler.client.* keepalive (dskit grpcclient defaults)
    'grpc_client_keepalive_timeout': 10.0,
    'querier': None,                         # the embedded querier's parameters
    'distributor': None,                     # the embedded distributor's parameters
}
RING_KEY = 'ruler'
RULES_PREFIX = 'rules/'
S3_ATTEMPTS = 10                     # minio-go's MaxRetry
SYNC_BACKOFF = (3.0, 15.0, 3)        # syncBackoffConfig: min, max, attempts
LOAD_CONCURRENCY = 10                # rulestore/bucketclient loadConcurrency
PERIODIC_SYNC_JITTER = 0.1           # rulerPeriodicSyncJitter
CRASH_LOOP_BACKOFF = (10.0, 300.0)
RULE_EVAL = Op((ACTIVE,), lambda s: s != ACTIVE)                                # RuleEvalRingOp
RULE_SYNC = Op((JOINING, ACTIVE), lambda s: s != ACTIVE and s != JOINING)       # RuleSyncRingOp
FAILURES = (BucketError, RpcError, RpcTimeout, RpcUnavailable, HttpError)


def token_for_group(tenant: str, namespace: str, name: str) -> int:
    """tokenForGroup: FNV-32a of `tenant/namespace/name`."""
    h = 0x811c9dc5
    for c in ('%s/%s/%s' % (tenant, namespace, name)).encode():
        h = ((h ^ c) * 0x01000193) & 0xFFFFFFFF
    return h


def group_file(tenant: str, namespace: str) -> str:
    return '%s/%s' % (tenant, namespace)


def group_offset(tenant: str, namespace: str, name: str, interval: float) -> float:
    """Group.EvalTimestamp's offset: the hash of the labels {file, name}, modulo the interval, in seconds.
    Prometheus hashes with xxHash-64; the model uses BLAKE2b-64 of the same bytes."""
    raw = b'file\xff%s\xffname\xff%s\xff' % (group_file(tenant, namespace).encode(), name.encode())
    h = int.from_bytes(hashlib.blake2b(raw, digest_size=8).digest(), 'big')
    return (h % int(round(interval * 1e9))) / 1e9


def rule_group_key(tenant: str, namespace: str, name: str) -> str:
    enc = base64.urlsafe_b64encode
    return '%s%s/%s/%s' % (RULES_PREFIX, tenant, enc(namespace.encode()).decode(), enc(name.encode()).decode())


def _parse_key(tenant: str, key: str) -> tuple[str, str] | None:
    """parseRuleGroupObjectKey: `<b64 namespace>/<b64 group>` below the tenant's prefix, else None."""
    parts = key[len('%s%s/' % (RULES_PREFIX, tenant)):].split('/')
    if len(parts) != 2:
        return None
    try:
        ns, name = (base64.urlsafe_b64decode(p.encode()).decode() for p in parts)
    except ValueError:  # binascii.Error and UnicodeDecodeError are ValueErrors
        return None
    return (ns, name) if ns and name else None


def strong_rules(rules: list[dict]) -> list[bool]:
    """Which rules read strongly: Prometheus's dependency map, then Mimir's `!NoDependencyRules`. A rule depends on
    an earlier rule whose name its selector's metric name equals; a selector without a metric name leaves the
    map indeterminate, and then no rule is known to be independent."""
    if len(rules) <= 1:
        return [False] * len(rules)
    if any('__name__' not in r['matchers'] for r in rules):
        return [True] * len(rules)
    return [any(r['matchers']['__name__'] == other['record'] for other in rules[:i]) for i, r in enumerate(rules)]


def operator_controllable(e: Exception) -> bool:
    """rulerErrorClassifier.IsOperatorControllable: a 4xx other than 429 is the user's, the rest the operator's."""
    return not (isinstance(e, HttpError) and 400 <= e.status < 500 and e.status != 429)


class _Group:
    """A Prometheus rules.Group: its own loop, `interval` apart on its offset grid."""

    def __init__(self, ruler: 'Ruler', key: tuple[str, str, str], spec: dict, previous: '_Group | None'):
        self.ruler, self.key, self.spec = ruler, key, spec
        self.interval = float(spec.get('interval') or ruler.p['evaluation_interval'])
        self.offset = group_offset(*key, self.interval)
        self.strong = strong_rules(spec['rules'])
        self.label = '%s;%s' % (group_file(key[0], key[1]), key[2])  # GroupKey(file, name)
        self.next_ts: float | None = None
        self.done = False
        self.evaluating = False
        self.stopped = ruler.rt.event()
        self.task = ruler.rt.spawn(self._run(previous), 'ruler.group')

    def eval_timestamp(self, now: float) -> float:
        """EvalTimestamp: the latest slot on the group's grid at or before now."""
        iv, off = int(round(self.interval * 1e9)), int(round(self.offset * 1e9))
        adj = int(round(now * 1e9)) - off
        return (adj - adj % iv + off) / 1e9

    def stop(self) -> None:
        self.done = True
        if not self.evaluating:
            self.task.cancel()
            self.stopped.set()

    async def _run(self, previous: '_Group | None') -> None:
        rt = self.ruler.rt
        try:
            if previous is not None:
                await previous.stopped.wait()  # Manager.Update: the old group stops before the new one runs
            ts = self.eval_timestamp(rt.wall()) + self.interval
            self.next_ts = ts
            await rt.sleep(max(0.0, ts - rt.wall()))
            ticker = Ticker(rt, self.interval, rt.monotonic() + self.interval)
            while not self.done:
                await self._iterate(ts)
                if self.done:
                    break
                self.next_ts = ts + self.interval
                await ticker.wait()
                missed = int((rt.wall() - ts) // self.interval) - 1
                if missed > 0:
                    self.ruler.metric('cortex_prometheus_rule_group_iterations_missed_total', missed, self)
                    self.ruler.metric('cortex_prometheus_rule_group_iterations_total', missed, self)
                ts += (max(missed, 0) + 1) * self.interval
        finally:
            self.stopped.set()

    async def _iterate(self, ts: float) -> None:
        rt = self.ruler.rt
        self.ruler.metric('cortex_prometheus_rule_group_iterations_total', 1, self)
        self.evaluating = True
        start = rt.monotonic()
        try:
            self.ruler.evaluations.append((*self.key, ts))
            for rule, strong in zip(self.spec['rules'], self.strong):
                await self.ruler.evaluate(self, rule, ts, strong)
        finally:
            self.evaluating = False
        rt.metric('cortex_prometheus_rule_group_last_duration_seconds', rt.monotonic() - start,
                  rule_group=self.label, user=self.key[0])


class Ruler:
    def __init__(self, rt: Any, kv: Any, rules_bucket: str, blocks_bucket: str, ring_key: str = RING_KEY,
                 instance_id: str | None = None, overrides: Any = None, *,
                 query_frontends: list[str] | None = None, **params: Any):
        unknown = sorted(set(params) - set(DEFAULTS))
        if unknown:
            raise TypeError('unknown ruler parameters: %s' % ', '.join(unknown))
        self.rt, self.p, self.overrides = rt, dict(DEFAULTS, **params), overrides
        self.id, self.addr, self.ring_key = instance_id or rt.name, rt.name, ring_key
        self.kv = ConsensusClient(rt, kv) if isinstance(kv, str) else kv(rt)
        self.ring = RingClient(rt, self.kv, ring_key, self.p['heartbeat_timeout'], replication_factor=1,
                               strategy=IGNORE_UNHEALTHY)  # NewIgnoreUnhealthyInstancesReplicationStrategy
        self.store = self._rule_store(BucketClient(rt, rules_bucket, self.p['bucket_timeout'], attempts=S3_ATTEMPTS))
        self.outbound: set[str] = set()     # tenants whose rules changed through this ruler's API
        self.inbound: set[str] = set()      # tenants other rulers asked this one to sync
        self.handoff: list[str] | None = None
        self.poll: float | None = None
        self.run_started: float | None = None
        self._run_waiter: Any = None
        self._taken: Any = None
        self.querier = Querier(rt, kv, blocks_bucket, overrides=overrides, **(self.p['querier'] or {}))
        self.query_frontends = list(query_frontends or [])
        strategy = {} if overrides is None else {'overrides': overrides, 'ingestion_rate_strategy': 'infinite'}
        self.distributor = Distributor(rt, kv, **{**strategy, **(self.p['distributor'] or {})})
        self.rng = rt.rng('ruler')
        self.lifecycler: Lifecycler | None = None
        self.groups: dict[tuple[str, str, str], _Group] = {}
        self.evaluations: list[tuple[str, str, str, float]] = []      # (tenant, namespace, group, slot)
        self.rule_evaluations: list[tuple[float, str]] = []           # (slot, record)
        self.recorded: list[tuple[str, str, int, int]] = []           # (tenant, record, t ms, count)
        self.syncs: list[tuple[float, str, dict]] = []                # (time, reason, group -> records)
        self.stats = {'syncs': 0, 'sync_failures': 0, 'start_failures': 0, 'ring_check_errors': 0,
                      'notify_failures': 0}
        rt.serve('set_rule_group', self._set_rule_group)
        rt.serve('sync_rules', self._sync_rules)
        rt.spawn(self._main(), 'ruler')
        rt.spawn(self._outbound_loop(), 'ruler.outbound-sync-queue')
        rt.spawn(self._inbound_loop(), 'ruler.inbound-sync-queue')

    def _rule_store(self, raw: BucketClient) -> Any:
        """wrapBucketWithCache: listings except of `''`, and objects under `rules/`, cached for the poll
        interval under bucket ID "ruler"; with no cache, the plain client."""
        p = self.p
        if not p['rule_storage_cache']:
            return raw
        cache = CacheClient(self.rt, p['rule_storage_cache'], **p['rule_storage_cache_client'])
        ttl = p['poll_interval']
        cfg = CachingBucketConfig()
        cfg.cache_iter('iter', cache, lambda d: d != '', ttl)                 # isNotTenantsDir
        cfg.cache_get('rule-group', cache, lambda n: n.startswith(RULES_PREFIX),
                      p['rule_storage_cache_client']['max_item_size'], ttl, ttl, ttl)
        return CachingBucket(self.rt, raw, 'ruler', cfg)

    def metric(self, name: str, value: float, group: _Group, **labels: Any) -> None:
        self.rt.metric(name, value, rule_group=group.label, user=group.key[0], **labels)

    def next_evaluation(self, tenant: str, namespace: str, name: str) -> float | None:
        g = self.groups.get((tenant, namespace, name))
        return None if g is None else g.next_ts

    async def stop(self) -> None:
        for g in self.groups.values():
            g.stop()
        if self.lifecycler is not None:
            await self.lifecycler.stop()

    # -- lifecycle

    async def _main(self) -> None:
        backoff = CRASH_LOOP_BACKOFF[0]
        while True:
            self.lifecycler = Lifecycler(
                self.rt, self.kv, self.ring_key, self.id, num_tokens=self.p['num_tokens'],
                heartbeat_period=self.p['heartbeat_period'], heartbeat_timeout=self.p['heartbeat_timeout'],
                register_state=JOINING, auto_forget_periods=self.p['auto_forget_periods'])
            await self.lifecycler.registered.wait()
            if self.lifecycler.error is None:
                await self._wait_state(JOINING)
                if await self._initial_sync():
                    break
                await self.lifecycler.stop()
            self.stats['start_failures'] += 1  # `starting` failed: the container exits and is started again
            await self.rt.sleep(backoff)
            backoff = min(2 * backoff, CRASH_LOOP_BACKOFF[1])
        await self.lifecycler.change_state(ACTIVE)
        await self._wait_state(ACTIVE)
        await self._run()

    async def _wait_state(self, state: str) -> None:
        """ring.WaitInstanceState: poll the ring client, backing off from 100 ms to 1 s."""
        wait = 0.1
        while True:
            inst = self.ring.ring.desc['ingesters'].get(self.id)
            if inst is not None and inst['state'] == state:
                return
            await self.rt.sleep(wait)
            wait = min(2 * wait, 1.0)

    async def _initial_sync(self) -> bool:
        lo, hi, attempts = SYNC_BACKOFF
        boff = Backoff(self.rng, lo, hi)
        for _ in range(attempts):
            if await self._sync('initial'):
                return True
            await self.rt.sleep(boff.next_delay())
        return False

    def _jittered(self, d: float, jitter: float) -> float:
        """util.DurationWithJitter: d + U[-jitter d, jitter d)."""
        return d + (2 * self.rng.random() - 1) * jitter * d

    async def _run(self) -> None:
        """`run`: a select over the periodic and ring tickers, each holding at most one missed tick."""
        poll = self._jittered(self.p['poll_interval'], PERIODIC_SYNC_JITTER)
        check = self._jittered(self.p['ring_check_period'], 0.2)
        self.poll, self.run_started = poll, self.rt.wall()  # for scenarios: the drawn period and its phase
        last = self._healthy_members()
        now = self.rt.monotonic()
        periodic, ring_ticker = Ticker(self.rt, poll, now + poll), Ticker(self.rt, check, now + check)
        while True:
            wait = min(periodic.next, ring_ticker.next) - self.rt.monotonic()
            if self.handoff is None and wait > 0:  # the select's third case: the inbound queue's channel
                self._run_waiter = self.rt.event()
                await wait_for(self.rt, self._run_waiter, wait)
                self._run_waiter = None
            if self.handoff is not None:
                tenants, self.handoff = self.handoff, None
                self._taken.set()
                await self._sync_tenants(tenants)
                continue
            if periodic.next <= ring_ticker.next:
                await periodic.wait()
                await self._sync('periodic')
                continue
            await ring_ticker.wait()
            current = self._healthy_members()
            if current != last:
                last = current
                await self._sync('ring-change')

    def _healthy_members(self) -> list:
        """GetAllHealthy(RuleEvalRingOp), compared as HasReplicationSetChanged does: all but the timestamp."""
        ring = self.ring.ring
        out = []
        for name in ring.names():
            inst = ring.instance(name)
            if ring.healthy(inst, RULE_EVAL):
                out.append((name, inst['addr'], inst.get('zone', ''), inst['state'], tuple(inst['tokens'])))
        return out

    # -- sync

    async def _sync(self, reason: str) -> bool:
        self.stats['syncs'] += 1
        self.rt.metric('cortex_ruler_sync_rules_total', 1, reason=reason)
        try:
            configs = await self._load(await self._list(RULE_SYNC if reason == 'initial' else RULE_EVAL))
        except Cancelled:
            raise
        except (*FAILURES, ValueError):
            self.stats['sync_failures'] += 1
            return False
        self.syncs.append((self.rt.wall(), reason, {k: [r['record'] for r in g['rules']] for k, g in configs.items()}))
        self._update(configs)
        return True

    async def _list(self, op: Op) -> list[tuple[str, str, str]]:
        tenants = [k[len(RULES_PREFIX):-1] for k in await self.store.iter(RULES_PREFIX) if k.endswith('/')]
        owned = []
        for tenant in tenants:
            owned.extend(await self._owned(tenant, op))
        return owned

    async def _owned(self, tenant: str, op: Op, lookup: bool = True) -> list[tuple[str, str, str]]:
        """The tenant's groups this ruler owns; `lookup` off lists past the cache (WithCacheDisabled)."""
        size = 0 if self.overrides is None else self.overrides.get(tenant, 'ruler_tenant_shard_size')
        ring = self.ring.shuffle_shard(tenant, size) if size > 0 else self.ring.ring
        if size > 0 and not any(i['addr'] == self.addr for i in ring.desc['ingesters'].values()):
            return []  # outside the tenant's shard: its groups are not even listed
        prefix = '%s%s/' % (RULES_PREFIX, tenant)
        keys = (await self.store.list_all(prefix, lookup=False) if not lookup and isinstance(self.store, CachingBucket)
                else await self.store.list_all(prefix))
        owned = []
        for key in keys:
            parsed = _parse_key(tenant, key)
            if parsed is None:
                continue
            try:
                rs = ring.get(token_for_group(tenant, *parsed), op)
            except (EmptyRing, TooFewReplicas):
                self.stats['ring_check_errors'] += 1
                self.rt.metric('cortex_ruler_ring_check_errors_total', 1)
                continue
            if rs.instances[0]['addr'] == self.addr:
                owned.append((tenant, *parsed))
        return owned

    async def _sync_tenants(self, tenants: list[str]) -> bool:
        """syncRules for the given tenants (reason api-change, cache lookup off), then
        SyncPartialRuleGroups: only these tenants' groups change."""
        self.stats['syncs'] += 1
        self.rt.metric('cortex_ruler_sync_rules_total', 1, reason='api-change')
        try:
            owned = []
            for tenant in tenants:
                owned.extend(await self._owned(tenant, RULE_EVAL, lookup=False))
            configs = await self._load(owned)
        except Cancelled:
            raise
        except (*FAILURES, ValueError):
            self.stats['sync_failures'] += 1
            return False
        self.syncs.append((self.rt.wall(), 'api-change', {k: [r['record'] for r in g['rules']] for k, g in configs.items()}))
        self._update(configs, tenants=set(tenants))
        return True

    # -- the config API and the sync queues

    async def _set_rule_group(self, caller: str, p: dict) -> dict:
        tenant, g = p['tenant'], p['group']
        await self.store.put(rule_group_key(tenant, g['namespace'], g['name']), json.dumps(g, sort_keys=True).encode())
        if self.p['sync_rules_on_changes']:
            self.outbound.add(tenant)
        return {}  # 202 Accepted

    async def _sync_rules(self, caller: str, p: dict) -> dict:
        self.inbound.update(p['tenants'])
        return {}

    async def _outbound_loop(self) -> None:
        """rulerSyncQueue.running drained into notifySyncRules: drain at once, then on every tick."""
        interval = self.p['outbound_sync_queue_poll_interval']
        ticker = Ticker(self.rt, interval, self.rt.monotonic() + interval)
        while True:
            tenants = sorted(self.outbound)
            self.outbound.clear()
            if tenants:
                await self._notify(tenants)
            await ticker.wait()

    async def _notify(self, tenants: list[str]) -> None:
        """SyncRules on every healthy JOINING or ACTIVE ruler, concurrently; failures are only counted."""
        ring = self.ring.ring
        targets = sorted(ring.instance(n)['addr'] for n in ring.names() if ring.healthy(ring.instance(n), RULE_SYNC))
        timeout = self.p['grpc_client_keepalive_time'] + self.p['grpc_client_keepalive_timeout']

        async def one(addr: str) -> None:
            try:
                await self.rt.rpc(addr, 'sync_rules', {'tenants': tenants}, timeout)
            except (RpcError, RpcTimeout, RpcUnavailable):
                self.stats['notify_failures'] += 1
        for task in [self.rt.spawn(one(a), 'ruler.notify') for a in targets]:
            await task

    async def _inbound_loop(self) -> None:
        """rulerSyncQueue.running: the drained tenants wait on an unbuffered channel until the run loop
        takes them, then the next tick."""
        interval = self.p['inbound_sync_queue_poll_interval']
        ticker = Ticker(self.rt, interval, self.rt.monotonic() + interval)
        while True:
            tenants = sorted(self.inbound)
            self.inbound.clear()
            if tenants:
                self._taken = self.rt.event()
                self.handoff = tenants
                if self._run_waiter is not None:
                    self._run_waiter.set()
                await self._taken.wait()
            await ticker.wait()

    async def _load(self, owned: list[tuple[str, str, str]]) -> dict:
        """LoadRuleGroups: 10 at a time; a group gone since the listing is dropped, any other failure
        fails the sync."""
        gate = Gate(self.rt, LOAD_CONCURRENCY)
        loaded: dict[tuple[str, str, str], dict] = {}

        async def one(key: tuple[str, str, str]) -> None:
            await gate.acquire()
            try:
                data, _ = await self.store.get(rule_group_key(*key))
            except NotFound:
                return
            finally:
                gate.release()
            spec = json.loads(data)
            if (spec.get('namespace'), spec.get('name')) != key[1:]:
                raise ValueError('mismatch between requested rule group and loaded rule group')
            loaded[key] = spec
        tasks = [self.rt.spawn(one(k), 'ruler.load') for k in owned]
        failure: BaseException | None = None
        for t in tasks:
            try:
                await t
            except (*FAILURES, ValueError) as e:
                failure = failure or e
        if failure is not None:
            raise failure
        return loaded

    def _update(self, configs: dict, tenants: set[str] | None = None) -> None:
        """SyncFullRuleGroups and Manager.Update: keep equal groups, replace changed ones, stop the rest;
        with `tenants`, SyncPartialRuleGroups: the rest of those tenants only."""
        mine = set(self.groups) if tenants is None else {k for k in self.groups if k[0] in tenants}
        for key in sorted(mine - set(configs)):
            self.groups.pop(key).stop()
        for key in sorted(configs):
            old = self.groups.get(key)
            if old is not None and old.spec == configs[key]:
                continue
            if old is not None:
                old.stop()
            self.groups[key] = _Group(self, key, configs[key], old)

    # -- evaluation

    async def _remote_query(self, req: dict) -> dict:
        """RemoteQuerier.sendRequest: up to 3 retries of a failure that is not a 4xx, within the timeout."""
        deadline = self.rt.monotonic() + self.querier.p['timeout']
        backoff = Backoff(self.rng, 0.1, 2.0)
        retries = 0
        while True:
            frontend = self.rng.choice(self.query_frontends)
            try:
                return await self.rt.rpc(frontend, 'query', req, max(0.001, deadline - self.rt.monotonic()))
            except RpcError as e:
                status = http_status(e) or 500
                err: Exception = HttpError(status, str(e))
                if status // 100 == 4:
                    raise err from None
            except (RpcTimeout, RpcUnavailable) as e:
                err = e
            delay = backoff.next_delay()
            if retries == 3 or self.rt.monotonic() + delay >= deadline:
                raise err
            retries += 1
            await self.rt.sleep(delay)

    async def evaluate(self, group: _Group, rule: dict, slot: float, strong: bool = False) -> None:
        """Evaluate one recording rule of `group` at `slot`: query the lookback window ending at the slot minus the
        evaluation delay (through the query-frontends when configured, strongly consistent when `strong`), and push
        one sample of the recorded series when any series matched. A failure is counted as operator- or user-caused."""
        tenant = group.key[0]
        self.metric('cortex_prometheus_rule_evaluations_total', 1, group)
        self.rule_evaluations.append((slot, rule['record']))
        t_ms = int(round((slot - self.p['evaluation_delay']) * 1000))
        req = {'tenant': tenant, 'matchers': rule['matchers'], 'start': t_ms - int(self.p['lookback'] * 1000) + 1,
               'end': t_ms}
        if strong:
            req['consistency'] = 'strong'
        try:
            if self.query_frontends:
                out = await self._remote_query(req)
            else:
                out = await self.querier.query(self.rt.name, req)
            count = sum(n for _, n, _ in out['series'])  # each series returned has a sample in the window
            if count:
                await self.distributor.push(self.rt.name, {'tenant': tenant, 'series': [
                    {'labels': [['__name__', rule['record']]], 'n': 1, 't': t_ms}]})
                self.recorded.append((tenant, rule['record'], t_ms, count))
        except Cancelled:
            raise
        except FAILURES as e:
            reason = 'operator' if operator_controllable(e) else 'user'
            self.metric('cortex_prometheus_rule_evaluation_failures_total', 1, group, reason=reason)
