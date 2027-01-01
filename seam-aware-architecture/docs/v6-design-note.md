# Cairn v6: design note

The sections down to "What the diagram leaves out" were written before any v6 mechanism existed, except the rulings marked as added during the acceptance scenarios. The findings below come from the acceptance scenarios.

## Requirement

Ingesters serve writes and reads. A heavy query competes with live writes for the same processes, so the read load of one tenant shows up as write latency, refused pushes and lagging replication for every tenant on those ingesters. Mimir's ingest storage page states the problem in the same terms: in the classic architecture ingesters "participate in both writes and reads. This can lead to heavy queries disrupting live writes."

## Change

- **Writes end at a partitioned log.** The distributor shards each tenant's series over the partitions of the tenant's shard and acknowledges the push after the log has acknowledged every partition's records. Replication is the log's: three replicas, two in sync before an acknowledgement.
- **Ingesters consume.** Each ingester reads one partition, the one named by the ordinal at the end of its pod name, and three zones of ingesters each read every partition. An ingester joins the ring and passes readiness only once it has caught up with its partition.
- **Strong reads wait for end offsets.** A query that asks for strong consistency carries the last produced offset of every partition, and each ingester waits until it has consumed that far, up to 20 seconds.
- **Limits divide by partitions.** A tenant's series limit is divided by the active partitions of its shard, with no replication factor.
- **Rules are evaluated remotely,** through a query path of their own.
- **A rolling migration runs both paths side by side:** partition ingesters beside classic ones, distributors writing to both, queriers switched, classic ingesters retired.

## Genesis moves

- **Indirection:** the log sits between the components that write and the components that hold recent data. A push no longer reaches an ingester, and an ingester no longer answers a distributor. What used to be a request is now a stock with offsets, a retention and a lag.
- **Control:** an ingester's readiness, a partition's state in the ring, and the wait of a strong read are all computed from the same offsets.
- **Coexistence:** for the length of the migration two rings of ingesters hold the same tenants, distributors write to both, and the answer a client receives comes from one of them.

## Precedent

- The prototype was upstreamed in December 2023 (Mimir PR #6888, opened 2023-12-11): "an alternative Mimir architecture where the write and read path are fully decoupled".
- Deployable with the jsonnet, experimentally, from Mimir 2.13.0 (2024-07-05, #8028), and listed as an experimental feature in 2.14.0 (2024-10-10).
- Stable and "the preferred architecture" from Mimir 3.0.0 (2025-10-31).

## Rulings

The design decisions of this version, in short:

- **Zones arrive in v6.** The jsonnet refuses ingest storage with fewer than two ingester zones. v6 runs three zones of four ingesters, and zone c ships no blocks.
- **Topology.** Four partitions in the ring, eight in the topic; three brokers. The tenant classes of v5 give partition shards of one and two to the two smallest classes and all four to every other.
- **The log's durability settings are Kafka's own recommendation,** replication factor 3 and `min.insync.replicas` 2, because Mimir's Kafka page sets none.
- **The specimen migrates in place,** by the jsonnet's procedure. The published procedure with two clusters on one bucket is one acceptance scenario.
- **Ruler remote evaluation enters v6,** since the jsonnet asserts it with ingest storage.
- **Not modelled:** read compartments, several Kafka clusters, WarpStream, concurrent fetchers, the offset file in the TSDB directory, the block builder, producer compression.
- **Consumption runs Mimir's parallel pusher** (added during the acceptance scenarios, when the CPU scenarios found the ingester applying a fetch on one core): every tenant of a fetch is ingested on shards of its own, side by side, max(1, min(samples / (150 x 40), 8)) of them, so a backlog spreads over the cores and a trickle does not. The batching queues inside a shard are not modelled.
- **A pod's partition is its ordinal,** and its consumer group is named after its zone and partition, as the jsonnet names it.
- **Query-frontends stay outside the gossip cluster,** as the jsonnet deploys them with its default scheduler discovery, so their partition ring is empty and strong reads reach ingesters without offsets. One scenario compares them with frontends that join.
- **Real mode in v6 covers the write path and a strong read.** The consensus store, the brokers, the bucket, the ingesters, the distributors and the queriers start on the real runtime with the rings on Consul (`REAL_ROLES` in `v6.py`). The ruler's query path, the caches, the compactor, the store-gateways and gossip rings run in the simulation only, and real mode refuses a configuration that asks for them, naming what it asks for. Part 3's instruments read the simulation's spans, configuration and placement, so no campaign in real mode was run.

## What the diagram leaves out

`diagrams/v6.mmd` follows the text and the overview diagram of Mimir's "About ingest storage architecture" page (transcribed in `data/mimir_diagrams.json`). It leaves out what the page leaves out:
- the three zones, and the fact that every zone reads every partition;
- the partition ring, its states and its owners, which decide where a key goes and which ingesters a querier asks;
- the offsets: the last produced offset each query-frontend polls, each ingester's committed offset, and the lag that gates readiness;
- the classic ingesters and the double write of the migration;
- the separate read path for rules.

One difference from the page is deliberate. The page draws the arrow from Kafka to the ingester, the direction data moves. Cairn's diagrams draw requests, as v1 to v5 do, so the arrow runs from the ingester, which fetches, to the log.

## Findings from the acceptance scenarios

These are measurements of the model. Each scenario's assertions pin a mechanism, and these numbers are what the runs showed (`tests/test_v6_scenarios.py`). They are frozen in `expected/findings.json`: a run that measures a different value fails, and the numbers the series quotes are checked against the frozen file by `tests/test_quoted_findings.py`. The heavy queries are section T12 of `reproduce.py`, and `tests/test_v6_sections.py` checks their mechanism on its frozen output. Counts are Mimir's divided by 1,000 unless a line says otherwise. Three figures stand for the least, the median and the most over the seeds. Ten seeds an arm unless a line says otherwise.

- **Strong reads without offsets pay two waits where one would do.** Rules of one group that read an earlier rule's output are evaluated strongly through the ruler's query path. The jsonnet starts the ruler query-frontends without `-memberlist.join`, so their partition ring is empty.
  - Every strong request reached the ingesters without an offset, in every seed: the `StrongConsistencyOffsetMissing` ratio was 1.0. With frontends that join, it was 0.
  - The frontend waits for its next offset poll either way (0.04 / 0.25 / 0.38 s, the median of each run), because an empty ring still waits for the poll. Without offsets each ingester then waits for its own next lookup of the last produced offset: 0.13 / 0.24 / 0.35 s, at most 0.50 s, the poll interval. With offsets the ingesters had always consumed past them by the time the request arrived, and waited 0 s.
  - The chained group took 0.50 / 0.63 / 0.77 s against 0.07 / 0.27 / 0.40 s with joined frontends. No request failed in either arm.
  - The lookups cost nothing extra per query: each ingester asks the log twice a second whether or not a query waits (Mimir's comment: "a constant load on the Kafka backend"). Frontends that join add their own polls, 16 requests a second for two frontends and four partitions.
- **A zone rolled while another is down fails reads only when there is no third zone, and rolling one pod at a time fails more.** Zone b's ingesters were lost; 100 s later zone a was rolled. A probe per tenant read every 2 s.
  - With three zones nothing failed, whether zone a went all at once (the jsonnet's `rollout-max-unavailable` 50 covers a whole zone of four) or one pod at a time. Every partition still had an owner in zone c, and one zone answering is enough.
  - With two zones (the migration test's `ingest_storage_ingester_zones: 2`), every tenant failed 5 / 5 / 6 probes with the whole zone at once and 20 / 20 / 24 one pod at a time.
  - Every tenant failed, those with a shard of one partition too, because each tenant's read shard held all four partitions: they all changed state when the cluster started, within the 13 h lookback. Each pod's restart therefore opened a failure window for every tenant, and four windows fail more than one.
  - With ingest storage the jsonnet's zone-aware disruption budget allows one unavailable pod per partition (`multi_zone_ingester_zpdb_max_unavailable: 1`), which would refuse these evictions. The budget governs evictions; the rollout above is the operator's own.
- **A partition added divides the series limit at once, and the refusals never reach the writer.** One tenant on every partition used part of its global limit, one series per stripe. A fifth partition was added; a minute after it was ACTIVE, a fifth of the tenant's series were replaced. Three seeds an arm.
  - Each ingester allows the global limit over the active partitions of the shard, with no replication factor: at 70% of a limit of 1,143 the share fell from 285 series to 228 while the old partitions held 225 / 227 / 247. The new partition went ACTIVE 50 s after its pods started.
  - After the replacement the old partitions refused 906 / 975 / 1,011 samples of series new to them, in every run. A fifth of the tenant's existing series moved to the new partition (178 / 184 / 196 of them), and they stay in the old partitions' heads until head compaction, so the old counts did not fall with the share. Without the new partition nothing was refused.
  - At 90% of the limit the fullest partition already sat at its share without any change (222 of 222), because a tenant's series do not hash evenly over four partitions: it refused 3 / 90 / 1,764 samples before the replacement and 1,581 / 1,617 / 1,830 after. With the fifth partition the new one filled to its cap of 177 at once.
  - **No writer was told.** A write is acknowledged when the log has it, and the ingester refuses at consumption: writers dropped 0 samples in every run while the ingesters discarded thousands.
- **The querier switch hides everything the log never had.** The migration ran steps 1 to 3 on a running cluster with 600 s of dual write before the switch, and a querier was asked for each tenant's whole history 60 s later.
  - Every sample acknowledged before the dual write began, 10,000 / 10,050 / 10,200, was missing, in every arm: it lives only in the classic ingesters, which queriers no longer ask, and the store is asked only for data older than 12 h. It comes back when it ages past 12 h. The documented steps state switches, not waits; this one needs a wait at least as long as `query-store-after`.
  - With both followers of every partition lost for 120 s during the dual write and `ingest_storage_migration_ignore_ingest_storage_errors` on, 1,329 / 1,364.5 / 1,394 samples were acknowledged by the classic ingesters alone and were missing after the switch.
  - With the default (errors not ignored) none was missing. The writers retried 26 / 26.5 / 28 times, and when the log came back their backlog met the rate limit: 0 / 172 / 1,382 samples were dropped on a 429.
- **A lost follower stalls every write until the leader drops it, and a lost log becomes loss at the rate limiter when it returns.** Cairn's leaders are fixed (M2-d), so the scenario takes down a broker that leads no active partition, the state after Kafka's election.
  - With one follower lost, writes stalled and the writers retried until 25 / 28 / 30 s after the loss: the leader waits for the follower's acknowledgement until `replica.lag.time.max.ms` (30 s) removes it from the in-sync set. Nothing was lost.
  - With two brokers lost, the in-sync replicas fell below `min.insync.replicas` and no write succeeded for 300 s. The writers held 31,706 / 31,726 / 32,440 samples and lost none.
  - When both returned, the writers sent the backlog as fast as it was acknowledged, the distributors' rate limiter refused part of it (`rate_limited` was the only discard reason), and Prometheus drops a 429: 17,420 / 18,739 / 18,816 samples, 54% to 59% of the backlog, were lost after the outage was over. v5's finding, behind the log.
- **Heavy queries slow the writes in v5 and the strong reads in v6.** The CPU question needs a cluster where a request costs what a real one does: 32 tenants of 60 series, each written in requests of 2 samples (Prometheus's 2,000 over the scale of 1,000), with the ingesters' per-sample CPU at 1,000 times Mimir's and the jsonnet's four cores. The busiest ingester ran at 54% to 59% in v5 and 53% in v6 with no extra queries. From 600 s, 32 or 64 extra readers asked every second for the last hour of tenant c00, which spans every ingester; a probe read tenant c01 every 2 s, strongly in v6. Five seeds an arm.
  - v5: the busiest ingester was saturated at both loads (99% to 100%). The writers' p99 push latency rose from 0.11 / 0.17 / 0.25 s to 0.41 / 0.58 / 0.94 s at 32 readers and 0.41 / 0.59 / 0.95 s at 64; in every seed it more than doubled. The heavy readers got 5,471 / 7,733 / 8,179 answers in 300 s at 32 and about the same at 64, where 10,687 / 11,141 / 13,498 of their queries failed: the ingesters, not the readers, set the rate.
  - v6: every push took 8 ms at every load, because the log acknowledges it. The ingesters answered every heavy query at 32 (9,581 / 9,588 / 9,592 of 9,600) and almost all at 64, ran up to 77% busy at 32 and up to 97% at 64, and the cost moved to the reads that wait for consumption: the probe's strong waits at the ingesters went from a p99 of 2.0 / 2.6 / 2.7 s to 2.7 / 3.0 / 3.4 s and 4.4 / 4.6 / 6.1 s, rising at each step in four of five seeds, and its median latency from 1.2 s to 1.5 s and 2.6 s.
  - The versions read differently. A v6 query asks one zone: four ingesters, one per partition, each holding 15 of c00's 60 series. A v5 query asks all but one of the twelve ingesters of c00's replication set (`max(total, RF) - RF/2` must answer, and request minimization asks no more), each holding 15 series (60 times the replication factor of 3, over 12). The same query costs v6's ingesters 60 series' scans against v5's 165, about 36%. At no load v6's strong probe took 1.08 / 1.19 / 1.39 s at the median against 0.05 s for v5's reads, which wait for nothing.
- **A compactor handover has 45 minutes in the worst case, and the procedure asks for 15.** The published two-cluster migration moves the compactors from the old cluster to the new one on the shared bucket: the old scaled to zero, the new scaled out "ideally within 15 minutes". Only the compactor updates the bucket index, and queriers refuse an index older than `-blocks-storage.bucket-store.bucket-index.max-stale-period` (1 h). Here one cluster's compactor was gone for 15 or 75 minutes from 4.5 h, after the first blocks and the first index existed, while a probe per tenant asked every 30 s for the last hour (the queriers' `query-store-after` lowered to 10 minutes so that the store path is asked in a cluster younger than 12 h). Both clusters uploading to one bucket is not modelled. Three seeds a gap.
  - 15 minutes: no store read failed.
  - 75 minutes: 139 / 141 / 166 probes failed, every tenant's. The first failed 2,720 to 2,740 s after the compactor left, when the index, 886 to 893 s old as the compactor left, passed an hour. The last failed 400 to 980 s after the new compactor started. The new compactor writes a fresh index once it sees itself ACTIVE in its ring and finishes its first cleanup, but a querier re-reads an index it loaded without error only every `-blocks-storage.bucket-store.sync-interval` (15 minutes), so it went on refusing the stale copy it held.
  - The limit is the stale period minus the index's age when the compactor stops, and the compactor's cleanup interval (15 minutes) bounds that age: 45 minutes at worst, 60 at best. The procedure's 15 minutes leaves room. The limit lives in settings of two components that share one object: the compactor's cleanup interval on the writing side, the queriers' stale period and sync interval on the reading side, and the bucket index between them. The procedure names none of them, and recovery after a late handover takes up to one more sync interval after the fresh index.
- **A restarted ingester comes back with a lag of about a second, and its old ring entry sends it queries while it is still catching up.** In the CPU cluster (`cpu_cluster`), ingester `ingester-zone-a-0` was killed at 600 s and restarted after 10 s (the kubelet's backoff) or 300 s, while a probe read tenant c01, which spans every partition, strongly every 2 s. Three seeds an outage.
  - The catch-up does not stop at the maximum lag of 15 s. After the passes that honour the maximum, a target pass consumes until the lag is under 2 s, and every catch-up ended with a lag of 0.78 to 1.84 s. The ingester then served the probe's strong reads with waits of at most 1.49 to 2.10 s; none came near the 20 s timeout. If the target pass timed out (after twice the maximum), the ingester would fall back to the maximum; by that reasoning, not by a run, a strong read would then wait for the remaining lag, under 15 s, plus the 0.5 s poll, still under 20 s.
  - The catch-up took 174.5 / 178 / 186 s after a 10 s outage and 384 / 385 / 392 s after a 300 s one (the first pass alone 138.5 to 145.5 s and 256.5 to 262 s), with the WAL replayed on one core before it.
  - The queriers judge an ingester by its entry in the instance ring, which a crash leaves ACTIVE with its last heartbeat. After the 10 s outage that entry stayed healthy for another 18.5 to 38.5 s, until the heartbeat timeout (1 minute from the last heartbeat) ran out, and the queriers sent the restarting ingester 3 to 6 of the probe's queries. It refused them (not running), and the next zone answered: no probe failed. After the 300 s outage the entry had long expired, and nothing was sent before the catch-up ended.
  - Once running, the ingester waits for its first heartbeat to be seen: it became healthy in the queriers' view 15 to 16.5 s later, and after the 300 s outage it was first asked 1.2 to 7.5 s after that.
