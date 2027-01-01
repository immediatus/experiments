# Cairn v2: design note

## Requirement

The querier's cost grows with the bucket. In v1 every querier lists every tenant's blocks and reads each new `meta.json` every 15 minutes, and holds what it finds. Old blocks also become too many, because every ingester uploads one block per 2 hours and the three replicas of a series are stored three times.

## Change

- **A compactor** merges the three ingesters' overlapping blocks for each 2 h range into one, deduplicating the replicas, and then merges them into 12 h and 24 h blocks. It marks the source blocks for deletion and deletes them 12 hours later.
- **The compactor also writes a bucket index** per tenant every 15 minutes: the blocks and their deletion marks, with the time of the update.
- **Store-gateways** shard the blocks among themselves by a ring: each block is loaded by three of them. They read the bucket index every 15 minutes, stop serving a block an hour after it is marked for deletion, and do not load blocks younger than 10 hours.
- **Queriers** read the bucket index instead of listing the bucket. They ask store-gateways for the blocks older than 12 hours and check that every expected block was answered, retrying a missing one on another owner.

## Genesis moves

- **Pooling:** one bucket shared by ingesters, compactor, store-gateways and queriers, each with its own view and timing.
- **Indirection:** the bucket index between the compactor and the readers.
- **Control:** the store-gateway ring decides which gateway serves which block.

## Precedent

- The Thanos bucket contract (2019): blocks are immutable, `meta.json` is written last, and a compactor deletes sources behind deletion marks with a delay (thanos-io/thanos#564, fixed by #1528).
- The store-gateway and its ring: Cortex 1.1 (2020).
- The bucket index: Cortex 1.7 (2021).
- Mimir 3.2.7's classic architecture keeps all three, and Cairn copies its defaults.

## Rulings

- **Mimir 3.2.7 supplies the semantics and the defaults of everything v2 adds.** Two later mechanisms stay out: dynamic replication (off by default) and split-and-merge compaction (0 shards by default).
- **One compactor, without a compactor ring.** This is Cortex 1.x's default. It makes the compactor a single point of failure. Mimir always runs compactors on a ring, and #3708 reports the ring's version of the same consequence: when one of several compactors turns unhealthy, no other takes over its tenants, because `Ring.Get()` does not extend the replication set past unhealthy instances. v2 reproduces the consequence (a stale index), not that cause.
- **The store-gateway ring lives on the consensus store,** as the other rings do in v1. Gossip arrives with v5. Every tenant is on every store-gateway: shuffle sharding is also v5's move.
- **The bucket index is compressed with zlib** under Mimir's object name. gzip frames the same deflate stream with 18 more bytes.
- **Fidelity:** a compacted block holds label sets with counts and their sample timestamps. Compaction CPU and memory are stated estimates.
- **Blocks are laid out as Prometheus lays them out, and the store-gateway reads them by range** (corrected while building v4: the first v2 read whole objects).
  - The index has a fixed header and table of contents, the symbols, 16-byte-aligned series entries, the postings lists and their offset table. The chunks object holds chunks of at most 120 samples.
  - Each record is JSON padded to an estimate of its encoded size: 1.5 bytes per sample, 16 bytes plus 4 per label pair and 12 per chunk for a series, and 4 bytes per series in a postings list.
  - A block's index-header is built at sync from the index's attributes and four ranges of it, and its in-memory size is the bytes those ranges hold.
  - A query reads the postings, then each series entry as 17 KiB from its offset, then the chunks, by range. Ranges closer than 512 KiB are merged, and a cut-short record is refetched at its length.
  - A stripe of n series is one record standing for n contiguous series, so byte sizes scale with n while request counts are per stripe.
  - The acceptance scenarios were rerun after the correction. Every v2 finding reproduced unchanged.

## What the diagram leaves out

It is drawn the way Mimir's documentation draws these components: the compactor and the store-gateway as boxes beside the bucket. It shows no store-gateway ring, no deletion marks, no bucket index and no timing. It also omits that the querier reads the bucket itself, to load the bucket index; Mimir's read-path figures draw only querier to store-gateway to object storage, and querier to ingester. The compactor's arrow points into storage, as Mimir's classic write-path figure draws it; Mimir's other figures draw it out of storage or both ways, so a reader cannot tell that the compactor reads, writes and deletes.

## Findings from the acceptance scenarios

These are measurements of the model. Each scenario's assertions pin a mechanism, and these numbers are what the runs showed. They are frozen in `expected/findings.json`: a run that measures a different value fails, and the numbers the series quotes are checked against the frozen file by `tests/test_quoted_findings.py`. Where the outcome depends on the phases of jittered timers, an ensemble of seeds is reported beside the directed run.

- **v2 removes the querier's bucket cost; v1's grows with every block.** With 10, 100 and 400 blocks, v1's querier made 21, 201 and 802 bucket requests to start, and as many requests per query as there were blocks, because it fetches each block's chunks itself. v2's querier made one request to start, one every 15 minutes to re-read the index, and none per query. Querier memory is not modeled in bytes; the claim that it grows with the bucket rests on the source.
- **A compactor that stays down fails every query that reaches the store.** Mimir #3708 reports the same consequence when an unhealthy compactor's tenants are not taken over by its peers. In the model the compactor was stopped 888 s after its last index write, and queries began to fail 2,761 s later, an hour after that write. All 77 queries in the next hour failed with "bucket index is too old", though the bucket and all three store-gateways were healthy and still held their blocks. Queries succeeded again within three minutes of the compactor's restart.
- **At the default delays the compaction handover loses and doubles nothing.** Three replica blocks were compacted into one, marked, hidden and deleted while a reader queried every minute: 841 queries, none failed, none returned a missing or extra sample. For a while store-gateways served the sources and the output in the same request, and the querier's merge removed the duplicates.
- **A deletion delay shorter than the store-gateway's keep window can fail queries, and nothing rejects it.** Mimir checks the querier's mark delay against the store-gateway's and the sync interval, but not against `-compactor.deletion-delay`. With the delay at 30 minutes, the querier still expected a source block that was already gone: one query failed the consistency check 2,088 s after the mark (seed 1). Across seeds 2 to 7 the failures were 0, 0, 0, 3, 0 and 0. The outage is possible at this setting, and its size depends on when the querier next re-reads the index.
- **A late bucket index makes a new block fail the consistency check, but only in a narrow phase.** Mimir #9924 reports this: the 45-minute grace runs from the block's upload, not from when the index first lists it. With the compactor down for 47 minutes after an upload, a query sent the moment the new index appeared failed until a store-gateway that owns the block synced, a window of about 30 s. With a querier serving all along (seeds 1 to 6), no query failed: its cached index, re-read every 15 minutes, seldom shows the block before an owning store-gateway has loaded it.
- **A lost store-gateway leaves its blocks one replica short for up to ten minutes plus one sync,** because the ring forgets an unhealthy instance only after ten heartbeat timeouts, and forgetting an instance that is already unhealthy does not change the healthy set that triggers a resync. Queries succeed throughout: the querier asks another owner.
- **A missing bucket index unloads every block from every store-gateway.** Mimir treats a missing index as an empty tenant, so an index object deleted by hand or by a bucket lifecycle rule empties the store path until the compactor next writes it, though every block is still in the bucket.
