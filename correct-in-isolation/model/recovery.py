"""Recovery of replicated components with start-time dependencies. A component is down when
every node holding one of its replicas has failed; a down component can start again once each
component it needs to start has at least one replica up. Recovery runs to its fixpoint.

Start-time edges in the Kubernetes instance come from documented contracts: a pod in a
namespace needs every admission webhook with failurePolicy Fail whose selectors match it
(Dynamic Admission Control), which is how a webhook that intercepts "resources required to
start its own Pods" deadlocks (Admission webhook good practices, "Avoid self-mutations").

rolling_drain() separates two kinds of edge. An availability edge holds when a webhook with
failurePolicy Fail must be up to admit a pod. A rejection edge holds when a running webhook's rules
reject the pod; an explicit rejection "always denies the API request, regardless of the
failurePolicy setting" (Dynamic Admission Control). A drain evicts through the Eviction API, which
refuses an eviction that would break a PodDisruptionBudget (API-initiated eviction).

Shared parameters:
- placement: component -> the nodes holding its replicas: a set in recover and the checks, a list with one entry
  per replica in the drains
- needs: component -> the components, or the webhooks that fail closed, it needs up in order to start
- failed: the set of failed nodes, which come back empty
- rejects: component -> the webhooks whose rules reject its pods while they run
- min_available: the minAvailable of a PodDisruptionBudget, per component as a dict, or for the one component
- order: the nodes in the order a rolling drain takes them
- nodes: every node of the cluster
- replicas: a component's replica count
- node_mtbf: the mean time to a node's failure, in the unit of the result
- runs: seeded draws averaged
- seed: the seed of the draws' random.Random
"""
import itertools
import math
import random


def recover(placement, needs, failed):
    """Components still down once recovery stops.

    placement: component -> set of nodes holding its replicas.
    needs: component -> set of components it needs in order to start.
    failed: set of failed nodes, which come back empty.
    """
    down = {c for c, nodes in placement.items() if nodes <= failed}
    changed = True
    while changed:
        changed = False
        for c in sorted(down):
            if not (needs.get(c, set()) & down):
                down.discard(c)
                changed = True
    return down



def start_rounds(needs, down):
    """The round in which each down component starts after a full restart: in each round every down component
    whose needs are all up starts at once. Components that never start, a cycle and whatever waits on one, are
    left out, so the keys are exactly the components recover() brings back."""
    rounds, waiting, r = {}, set(down), 0
    while True:
        ready = {c for c in waiting if not (needs.get(c, set()) & waiting)}
        if not ready:
            return rounds
        r += 1
        for c in ready:
            rounds[c] = r
        waiting -= ready


def unrecoverable_fraction(placement, needs, nodes, k):
    """Share of the k-node failure sets, all equally likely, after which some component never
    comes back; exact, by enumeration."""
    bad = total = 0
    for failed in itertools.combinations(sorted(nodes), k):
        total += 1
        bad += bool(recover(placement, needs, set(failed)))
    return bad / total


def each_component_check(placement, needs, failed):
    """The per-component check, a component at a time: it guarantees to start whenever all it
    needs is up. True for every component on every trace, including one where nothing ever
    starts, because the guarantee is conditional on the others."""
    down = recover(placement, needs, failed)
    return all(bool(needs.get(c, set()) & down) or c not in down for c in placement)


def _admitted(c, needs, rejects, count) -> bool:
    """Whether a pod of component c is admitted with these replica counts: every webhook it needs has a replica up,
    and no webhook that rejects it has one."""
    return all(count.get(w, 0) > 0 for w in needs.get(c, ())) and not any(count.get(w, 0) > 0 for w in rejects.get(c, ()))


def _restore(count, desired, needs, rejects) -> dict:
    """One pass of the ReplicaSet controller over every component: each one short of its desired count creates all
    its missing pods at once, and each pod is admitted or rejected against the replicas up before the pass, since
    none it creates is ready yet. Updates count and returns {component: pods created}."""
    before, made = dict(count), {}
    for c in sorted(desired):
        missing = desired[c] - count[c]
        if missing > 0 and _admitted(c, needs, rejects, before):
            count[c] += missing
            made[c] = missing
    return made


def rolling_drain(placement, needs, rejects, order, min_available=None, bypass=False):
    """Drain the nodes one at a time in `order`, as a rolling node upgrade does, each node coming back
    empty before the next is drained.

    placement: component -> list of nodes holding its replicas, one per entry.
    needs: component -> webhooks with failurePolicy Fail that must be up to admit its pods.
    rejects: component -> webhooks whose rules reject its pods while they run.
    min_available: component -> minAvailable of its PodDisruptionBudget.
    After each eviction every component short of its desired count is restored at once, on nodes already
    drained, if its pods are admitted (_restore): every webhook they need is up and no webhook that rejects
    them is up. A rejected pod is retried at the next eviction, as its ReplicaSet keeps retrying. An eviction that would leave fewer
    healthy replicas than the budget is refused, and the drain stalls there.
    Returns {'replicas': component -> replicas at the end, 'stalled': the node the drain stalled on, or None}.
    With bypass, an operator meets each refused eviction as the eviction guide suggests, by deleting the
    pod directly, which the budget does not govern; the result then also lists the nodes where that
    happened under 'bypassed'.
    """
    budget = min_available or {}
    count = {c: len(nodes) for c, nodes in placement.items()}
    desired = dict(count)
    bypassed = []
    for node in order:
        for c in sorted(placement):
            for _ in range(placement[c].count(node)):
                if c in budget and count[c] - 1 < budget[c]:
                    if not bypass:
                        return {'replicas': count, 'stalled': node}
                    bypassed.append(node)
                count[c] -= 1
                _restore(count, desired, needs, rejects)
    if bypass:
        return {'replicas': count, 'stalled': None, 'bypassed': bypassed}
    return {'replicas': count, 'stalled': None}


def drain_losses(replicas, min_available):
    """Replicas a component whose own pods are rejected loses before a budget of min_available stalls the
    drain: each eviction the budget allows is one replica that cannot be replaced, n - m in all."""
    return replicas - min_available


def simulated_life(replicas, node_mtbf, runs=20000, seed=1):
    """Mean, over `runs` seeded draws, of the time until every node holding one of `replicas` replicas
    has failed once, each failing at an exponential time with mean node_mtbf: the life of a webhook
    that rejects its own pods, which replaces no replica it loses."""
    rng = random.Random(seed)
    return math.fsum(max(rng.expovariate(1.0 / node_mtbf) for _ in range(replicas)) for _ in range(runs)) / runs


def drain_order_losses(placement, needs, rejects, orders=2000, seed=1, min_available=None):
    """Distribution of the application's replicas lost to one rolling drain, over `orders` seeded random
    drain orders of the nodes in placement: {replicas lost: number of orders}."""
    rng = random.Random(seed)
    nodes = sorted({n for v in placement.values() for n in v})
    start = len(placement['app'])
    dist = {}
    for _ in range(orders):
        order = nodes[:]
        rng.shuffle(order)
        lost = start - rolling_drain(placement, needs, rejects, order, min_available)['replicas']['app']
        dist[lost] = dist.get(lost, 0) + 1
    return dict(sorted(dist.items()))


def placed_drain(placement, needs, rejects, order, min_available=None, policy='spread', nodes=None):
    """rolling_drain with each replacement placed on a node, as the scheduler would place it, so that a
    replacement put on a node not yet drained is evicted again when that node's turn comes.

    policy: 'out of reach' puts every replacement where no later drain reaches it, which is
    rolling_drain; 'spread' puts it on the schedulable node with the fewest pods (the scheduler's
    default, LeastAllocated); 'pack' on the one with the most (MostAllocated). Ties go to the lowest
    node number. The node being drained is cordoned; every other node, drained or not, is
    schedulable. nodes is the number of nodes, numbered from 0.
    Returns {'replicas', 'stalled', 'evictions'}.
    """
    budget = min_available or {}
    nodes = nodes if nodes is not None else 1 + max(n for v in placement.values() for n in v)
    where = [(c, n) for c in sorted(placement) for n in placement[c]]
    count = {c: len(v) for c, v in placement.items()}
    desired = dict(count)
    evictions = 0
    for node in order:
        residents = sorted((i for i, (c, n) in enumerate(where) if n == node), key=lambda i: (where[i][0], i))
        for i in residents:
            c = where[i][0]
            if c in budget and count[c] - 1 < budget[c]:
                return {'replicas': count, 'stalled': node, 'evictions': evictions}
            count[c] -= 1
            evictions += 1
            where[i] = (c, None)
            for made in sorted(_restore(count, desired, needs, rejects)):
                for k in [k for k, (d, n) in enumerate(where) if d == made and n is None]:
                    where[k] = (made, _place(where, node, nodes, policy))
    return {'replicas': count, 'stalled': None, 'evictions': evictions}


def _place(where, node, nodes, policy):
    """The node a new pod lands on while `node` is drained: out of reach of later drains, or the schedulable node
    with the fewest pods ('spread') or the most ('pack'), ties to the lowest number."""
    if policy == 'out of reach':
        return 'out'
    load = {m: 0 for m in range(nodes) if m != node}
    for _, m in where:
        if m in load:
            load[m] += 1
    pick = min if policy == 'spread' else max
    return pick(sorted(load), key=lambda m: load[m])


def simulated_time_to_bind(replicas, node_mtbf, window, runs=2000, seed=1):
    """Mean, over seeded runs, of the time until a node failure finds every other replica already down:
    each replica runs for an exponential time with mean node_mtbf, is then down for `window`, and comes
    back on another node only if some replica is up to admit it, which holds until the moment of
    binding."""
    rng = random.Random(seed)
    times = []
    for _ in range(runs):
        down_until = [0.0] * replicas
        next_fail = [rng.expovariate(1.0 / node_mtbf) for _ in range(replicas)]
        while True:
            i = min(range(replicas), key=lambda k: next_fail[k])
            t = next_fail[i]
            if all(down_until[k] > t for k in range(replicas) if k != i):
                times.append(t)
                break
            down_until[i] = t + window
            next_fail[i] = t + window + rng.expovariate(1.0 / node_mtbf)
    return math.fsum(times) / runs


def heartbeat_unknown(q, hours=10, seed=1, renew=10.0, first=0.2, cap=7.0, grace=50.0, long_spell=300.0, fail_after=0.0,
                      status='free', sync=10.0, report=300.0, tries=5):
    """One node's heartbeats behind a webhook that fails each call it intercepts with probability q.

    Lease (Node Status, heartbeats): after a success the kubelet renews again `renew` seconds later; after a failure
    it retries after `first` seconds, doubling, capped at `cap`. A failed call returns `fail_after` seconds after it
    starts, 0 for a refused connection and the webhook's timeout for one that hangs, and the backoff starts then.

    Node status (kubelet tryUpdateNodeStatus): every `sync` seconds the kubelet compares the status it computes with
    the stored one and patches it when they differ, as they do once the node controller has marked the node Unknown,
    or when `report` seconds have passed since its last report; one sync makes up to `tries` attempts. The node
    controller counts a successful status update as a heartbeat (node_lifecycle_controller.go, tryUpdateNodeHealth).
    status 'free' is a webhook whose rules do not match the nodes/status subresource, as a rule on Leases or on
    every resource ('*', which excludes subresources) does not, so every status update succeeds; 'matched' is one
    whose rules match it too, so each attempt fails with probability q.

    The node is Unknown whenever neither path has succeeded for `grace` seconds. Returns the share of time Unknown,
    the rate of Unknown spells of at least `long_spell` seconds (after which tolerating pods are evicted), the
    longest spell, and the Lease attempts a node gets after a success that start in time to renew before it turns
    Unknown. hours is the length of the run."""
    if status not in ('free', 'matched'):
        raise ValueError("status is 'free' or 'matched'")
    q_status = q if status == 'matched' else 0.0
    rng = random.Random(seed)
    end = hours * 3600.0
    last_ok, last_report, backoff = 0.0, 0.0, first
    unknown, spells = [], 0
    next_lease, next_sync = renew, rng.uniform(0.0, sync)   # the status loop runs on its own timer, at any phase

    def heard(t):
        nonlocal last_ok, spells
        if t - last_ok > grace:
            spell = t - (last_ok + grace)
            unknown.append(spell)
            spells += spell >= long_spell
        last_ok = t

    while min(next_lease, next_sync) < end:
        if next_lease <= next_sync:
            t = next_lease
            if rng.random() >= q:
                heard(t)
                backoff = first
                next_lease = t + renew
            else:
                next_lease = t + fail_after + backoff
                backoff = min(backoff * 2, cap)
        else:
            t = next_sync
            if t - last_ok > grace or t - last_report >= report:
                if any(rng.random() >= q_status for _ in range(tries)):
                    heard(t)
                    last_report = t
            next_sync = t + sync
    if end - last_ok > grace:
        spell = end - (last_ok + grace)
        unknown.append(spell)
        spells += spell >= long_spell
    attempts, a, b = 0, renew, first
    while a <= grace:
        attempts += 1
        a += fail_after + b
        b = min(b * 2, cap)
    return {'unknown_share': math.fsum(unknown) / end, 'long_spells_per_hour': spells / hours,
            'longest_spell': max(unknown, default=0.0), 'attempts_per_grace': attempts}


def eviction_regime(unhealthy_share, nodes, eligible_per_hour, rate=0.1, secondary=0.01, threshold=0.55, large=50):
    """Node evictions per hour under the node controller's documented limits (Nodes, rate limits on
    eviction), for one zone holding every node: none when every node is unhealthy, which it reads as a
    connectivity problem; at an unhealthy share of at least the threshold, stopped in a cluster of `large`
    nodes or fewer and `secondary` nodes per second above; otherwise `rate` nodes per second. The result is
    the smaller of that limit and the nodes eligible for eviction per hour. unhealthy_share is the share of the
    zone's nodes unhealthy, and eligible_per_hour the nodes that become eligible for eviction each hour."""
    if unhealthy_share >= 1.0:
        return 0.0
    if unhealthy_share >= threshold:
        limit = 0.0 if nodes <= large else secondary * 3600.0
    else:
        limit = rate * 3600.0
    return min(limit, eligible_per_hour)
