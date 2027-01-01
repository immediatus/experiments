# Milestone 10: controls as parties, design note

Milestone 10 adds three controls to Cairn v6 as options, each off by default, and measures what each does to the medium it reads and acts on. It supplies the Estimates of Part 4 (*Every Control Is a Party*), sections T15 and T16.

## Requirement

A control reads a medium, acts on it, or both, so it is a party of that medium. Part 4 asks two questions of that claim:

- What do copies of one adaptive controller do to a queue they all fill, and does pooling them or a cap held by the queue's owner change it?
- What does a limit divided over a membership view admit when the view splits (Proposition 8)?

## Change

Every option reproduces v6 exactly when absent. The small-run digest (seed 3, 120 s) is unchanged after every change: `4a96e8653285d85427aa17ab28522e73d0cd3916da9e1aa318d8c5908972414f`.

- **Adaptive concurrency in the query-frontend** (`adaptive`: absent, `copy` or `pooled`). The controller follows Envoy's gradient controller as read from its source on 2026-12-25: gradient = minRTT x 1.25 / sampleRTT, clamped to [0.5, 2]; new limit = int(limit x g + sqrt(limit x g)), bounded to [3, 1000]; sampleRTT the window's median; minRTT measured every 60 s plus up to 15% jitter, with the limit pinned to the floor until 50 requests sent after the window began have completed. A blocked request gets a local 503, which the frontend retries like any 503. `pooled` runs the update on the pool's limit (each copy's limit times the configured copies) and keeps each copy's share. Frontends do not join the gossip cluster in v6, so the pool divides by the configured copies.
- **The owner's cap in the query-scheduler** (`owner_capacity`). The scheduler refuses a tenant's query with 429 once the tenant's queued and in-flight queries reach the cap. The frontend returns the 429 without a retry.
- **A bounded membership count in the distributor** (`membership: bounded`, with `membership_floor` and `membership_hold`). The count is max(ceil(floor x replicas), seen). A rise applies at once, a drop applies after it has held for `hold` seconds, and a view with no heartbeat increase for longer than the timeout counts as the configured replicas. A drop seen after such a stall waits the whole hold again. It requires the global rate strategy.
- **The memberlist block passes through** (`memberlist` in the deployment configuration), so a scenario can set `rejoin_interval`. Mimir 3.2.7 leaves it at dskit's default of zero outside the multi-zone memberlist-bridge variant.

## Rulings

- **M10-a. Off by default.** Every mechanism is an option of v6's configuration whose default reproduces v6 exactly, checked by the run digest above.
- **M10-b. The controller is Envoy's,** coded to the values of its source as read on 2026-12-25 and listed under Change.
- **M10-c. The pool needs no coordinator.** Frontends do not join the gossip cluster in v6, so a pooled copy cannot count its peers. Each copy runs the update on the pool's limit, an integer as Envoy keeps it, and admits the whole part of its share, so the pool probes with one controller's headroom and its copies together never admit more than the pool's limit. (Until 2026-12-31 a copy held its share as a fraction and admitted the next whole request above it, up to 20 against a pool of 18 at four copies; the fix moved the pooled medians of T15 by at most 0.014 s.) The share is a membership view that is never wrong, the best case for pooling. Proposition 8's changing view is tested on the distributors.
- **M10-d. The owner's cap** counts a tenant's queued and in-flight queries and refuses the rest with 429, which the frontend returns without a retry.
- **M10-e. One offered load at every k.** The query workload is fixed in queries per second and split evenly over the k frontend copies, so only the number of controllers moves.
- **M10-f. The split cuts one distributor off.** v6's distributors carry no zone, so a zone cut never splits their view. The scenario cuts `dist3` alone from the gossip cluster and keeps v6's three distributors in the small topology. The tenant's rate is cut to 26 samples/s, with a burst of 400, above the writer's largest push of 350 samples, since a push larger than the burst is never admitted.

## Scenarios

- **T15, one shared queue** (`model/incidence/commons.py`). A real scheduler and k frontends in front of 16 querier workers, exponential service with a mean of 0.2 s, Poisson clients at 1.5 times capacity split evenly over the frontends, single-split queries, a 5 s client deadline, 600 s runs after 120 s of warm-up. Policies: Mimir's default, Envoy's limit per copy, one pooled limit, the owner's cap at 16 to 32. k in {1, 2, 4, 8}, five seeds.
- **T16, a divided limit** (`model/incidence/divided.py`). v6's small topology with three distributors. `dist3` is cut off from the gossip cluster for 20 minutes from minute 15, with its network to clients and ingesters intact. One tenant offers about twice its rate of 26 samples/s, with a burst of 400, evenly over the three. The admitted rate in four windows (before, minutes 2 to 3 of the cut, minutes 4 to 20, and minutes 1 to 5 after the heal) is taken as a ratio to the level before the cut. Mimir's count and the bounded count (floor 1/2, hold 120 s), each without and with a 60 s rejoin, five seeds.

## Findings

- **T15.** One copy with Envoy's limit answers 53.9/s at a median of 0.305 s. Eight copies answer 78.5/s at 0.682 s, and pooling gives 0.636 s at eight. The owner's cap of 16 answers 72.2/s at 0.144 s at every k. Raising the cap traces the frontier: 20 gives 77.5/0.178, 24 gives 78.3/0.227, 32 gives 78.4/0.331. Mimir's default cap of 100 answers 78.4/s at 1.418 s. The cap dominates every client policy at k of 4 or fewer. At k = 8 the cap of 32 answers 0.1/s less, inside the seeds' spread, at half the median. The measured means exceed Proposition 7's fluid bounds at every k.
- **T16.** Mimir's count admits 1.52 times the level during the cut, against 1.69 predicted from the counts. The bounded count holds 1.07 through its hold and then admits 1.34, under its bound of 1.5. Both sit about 0.9 of prediction, because admission is in whole pushes. Without a rejoin, the split outlives the heal in 5 of 5 seeds (1.53 and 1.23 after it). A 60 s rejoin merges the views in every seed (1.01 and 1.00). This reproduces Mimir issue #16254.

## Not modelled

- Several tenants or mixed query sizes on the shared queue.
- Zone-aware distributor rings.
- Envoy's limit on any path other than frontend to scheduler.
- The v6-SA items beyond the bounded count: readiness from gossip freshness, queue lanes by cost class, delays measured from visibility, and the invariant check on every overrides reload. None of them is built.
