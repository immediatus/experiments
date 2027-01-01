# Cairn v1: design note

## Requirement

Durable multi-tenant writes and reads beyond one machine. A batch of samples is acknowledged only when durable; any sample written can be read back, recent ones within seconds and old ones for the retention period.

## Change

- **Distributors** accept a tenant's batch, check its rate and its timestamps, and send each series to the three ingesters that own the series' token on the ingester ring. A series is written when two of the three accept it.
- **Ingesters** append each batch to a write-ahead log before acknowledging, keep one in-memory head per tenant, cut a 2 h block when the head spans more than 3 h, and ship the block to the bucket with `meta.json` last.
- **Queriers** read the last 13 h from the ingesters and anything older than 12 h from the bucket. They sync the bucket's block list themselves every 15 minutes.
- **Rings** for distributors and ingesters live in one consensus store.

## Genesis moves

- **Replication:** every series has three copies on three ingesters, chosen by a hash ring.
- **Substrate:** the consensus store under both rings.

## Precedent

Cortex blocks storage, 2020: Cortex 1.0 (2020-04-02) ships the blocks engine with ingesters that upload 2 h TSDB blocks and queriers that "periodically iterate over the storage bucket to discover recently uploaded Blocks" (Cortex 1.0 blocks-storage page). The ring, replication, head, write-ahead log, shipping and query routing are unchanged in Mimir 3.2.7's classic architecture, whose defaults Cairn copies.

## Rulings

- **Cortex 1.0 supplies the structure and Mimir 3.2.7 the defaults.** Mimir 3.2.7 has no querier that reads the bucket itself, and it divides global limits by the healthy distributors, which is v5's move. *Cost if wrong:* v1 would carry a later version's mechanism early.
- **Zone awareness is off**, as Mimir's default is. Zones arrive with the version that needs them.
- **The ingester's per-tenant series limit is local:** a fixed number per ingester. The ring-derived global form is v5's move.
- **Fidelity:** series as label sets with counts; samples are counted, not stored, in simulation. Memory per in-memory series is a stated parameter, with sensitivity reported.

## What the diagram leaves out

It is drawn the way the family draws its architecture: boxes, request arrows, the bucket as a cylinder. It shows no ring, no consensus store, no write-ahead log, no block protocol and no roles. That is deliberate: the diagram was drawn before the mechanisms were built, so the later extraction is scored against what a competent team publishes. The experiment entered this repository in one commit, so the repository's history does not record that order.

## Findings from the acceptance scenarios

These are measurements of the model (seeds 1 to 4, one run each). Each scenario's assertions pin a mechanism, and these numbers are what the runs showed. They are frozen in `expected/findings.json`: a run that measures a different value fails, and the numbers the series quotes are checked against the frozen file by `tests/test_quoted_findings.py`.

- **Series churn exhausts every ingester's memory at once.** GitLab's incident of 28 October 2025 reports "OOM kill on multiple ingesters due to high numbers of in-memory series", then a lack of quorum; its root cause is unconfirmed. In the model, one tenant runs 24,000 series under RF 3, so each of the 6 ingesters holds about 12,700 series, about 50 MB live, with the heap peaking near 100 MB at GOGC 100. The container limit is set to 160 MB, which is this scenario's assumption. A rollout then replaces every writer pod. The old series stay in the head until they age out, so live memory doubles on every ingester at the same moment. The first OOM kill came 376 s after the rollout and the second 75 s after the first. All 6 ingesters were killed within 30 minutes, 16 kills in all, because a restarted ingester replays a WAL that holds both generations again. Writers retried 40 times. No component broke its contract: the rollout, the head's retention of idle series, and the ring's even spread together made the failures simultaneous.
- **Two unhealthy ingesters out of 6 fail every recent read.** The read quorum is max(6, 3) − ⌊3/2⌋ = 5 healthy instances. After two hosts were lost and their heartbeats timed out, 44 reads failed in ten minutes and none succeeded, whatever tenant or series they asked for.
- **One lost host loses no acknowledged sample.** 480,000 samples were acknowledged and every one was read back after the host returned with what its disk had kept.
- **Two lost hosts during one ingester's restart lose acknowledged samples.** Ingester 1 was restarted at 600 s, as a rollout does, and the hosts of ingesters 2 and 3 were lost at 615 s. The series those three own were acknowledged by ingesters 2 and 3 alone, and only into page cache, while ingester 1 was down. In the model 300 samples were lost across 5 series, all from the one scrape that landed in that window (614.6 s). Every write had been acknowledged, and no single failure was outside the design. The window is the restart time overlapping the WAL's unsynced tail; Prometheus fsyncs a segment only when it cuts the next.
