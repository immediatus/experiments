# Cairn v4: design note

## Requirement

Object storage charges per request, and every request adds latency. In v3 each store-gateway reads postings, series and chunks from the bucket for every query that reaches it. Every querier, store-gateway and ruler also lists tenants and blocks and reads the same deletion marks and bucket indexes, each on its own schedule. The request count grows with the queries and with the number of replicas.

## Change

- **Three memcached clusters,** as Mimir deploys them:
  - a chunks cache (3 × 6 GiB) and an index cache (3 × 1 GiB), used by the store-gateways;
  - a metadata cache (3 × 512 MiB), shared by the store-gateways, the queriers and the ruler. It holds tenant and block listings, `meta.json` and deletion marks, and the bucket index.
- **A caching bucket** wraps each component's bucket client. It answers each kind of read from its cache for that kind's lifetime: from 5 minutes for block listings and the bucket index up to 7 days for object attributes. A write through it clears the entries for the object written.
- **The ruler** enters. Two rulers share the tenants' rule groups by a ring. Each evaluates its groups every minute through an embedded querier and writes the results through an embedded distributor. Rule groups live in their own bucket, cached in the metadata cluster.

## Genesis moves

- **Pooling:** one metadata cluster for three kinds of party, and the index and chunks caches for every store-gateway and every tenant.

## Precedent

- The querier and store-gateway documentation: "You should use the same Memcached backend cluster for both the store-gateways and queriers."
- The bucket-index documentation: the index "is cached for a short time in a shared cache ... in case multiple queriers and rulers fetch the same tenant's bucket index within a short time."
- Mimir 3.2.7's jsonnet points the store-gateway's, the querier's and the ruler's metadata caches, and the ruler's rule-storage cache, at the same `memcached-metadata` service.

## Rulings

- **Mimir 3.2.7 supplies the semantics and the defaults of everything v4 adds.** Left out:
  - the index-header cache, which the jsonnet does not configure;
  - the in-memory cache layers, which are off by default;
  - the label-names and label-values caches;
  - alerting rules.
- **The store-gateway first reads the way Mimir's does.** Earlier versions loaded each block's whole index into memory and read one whole chunks object per query. Mimir keeps only the index-header in memory and reads postings, series and chunks by range for every query. v2's and v3's findings are remeasured with this read path.
- **A block's index and chunks objects have a byte layout,** so a range read returns real bytes. Each record is padded to an estimate of its encoded size.
- **The ruler evaluates internally,** Mimir's default. Cairn has no query language, so a recording rule counts the series that match one selector, at the evaluation time minus the 1-minute evaluation delay.
- **The compactor has no cache.** Mimir's jsonnet configures none for it, so its writes clear nothing that others have cached. Mimir 3.2.7 has an experimental mode where compactors take jobs from a compactor scheduler (`compactor_scheduler_enabled`, off by default). With metadata caching on, the jsonnet then points the workers at the store-gateways' metadata memcached, and they read `meta.json` through it under the store-gateways' keys. Their writes still go straight to the bucket. The model leaves that mode out.
- **Rule changes reach the rulers through the ruler's API and through the bucket.** A change made through the API is stored, then queued and sent to every ruler on a 10 s ticker; each ruler syncs that tenant on its own 10 s ticker and lists it past the cache (`-ruler.sync-rules-on-changes-enabled`, true by default). A change written straight to the bucket, as a tool that bypasses the API would write it, is found by polling only. (Added by A6, 2026-12-11.)
- **Stale markers are not written.** When a recording rule stops returning a series, Prometheus writes a staleness marker for it. The model writes nothing, so a query of the recorded series returns its last sample for up to 5 minutes after it, where Prometheus returns nothing from the marker on.

## What the diagram leaves out

It draws each cache as a box beside the components that use it, the way Mimir's documentation does. One metadata box has three arrows in, but nothing says that their entries share keys, so one party's read fills the cache for the others. The diagram shows no lifetimes. It does not show that the compactor, which writes the bucket index, deletion marks and block deletions, writes around every cache, so readers keep acting on what they cached until it expires.

## Findings from the source

Mimir 3.2.7's ruler does three things its documentation does not mention. Each was read in the code and is pinned by a test of the model.

- **A lost ruler's groups run nowhere until a periodic sync after the ring forgets it.** Each group has one owner. The ring lookup for evaluation passes over an owner that is not ACTIVE, but not over one that is ACTIVE and has stopped heartbeating. The ruler then drops that owner as unhealthy and is left with nobody.
  1. A minute after its last heartbeat, the lost ruler counts as unhealthy. The healthy set shrinks, so the surviving rulers sync, and none of them claims the lost ruler's groups.
  2. Two minutes after its last heartbeat, a survivor removes it from the ring. The healthy set does not change again, so no sync follows.
  3. The groups move at the next periodic sync. They go unevaluated for up to about 13 minutes: 2 until the ruler is forgotten, and up to 11 until the next poll.
- **The tenants listing is cached, against the comment above the code.** The rule store caches every bucket listing "except tenants listing", by testing that the listed directory is not empty. The store adds its `rules` prefix before the cache sees the name, so the tenants listing arrives as `rules/` and is cached for a poll interval like the rest. A tenant's first rule group can wait one more poll interval to be found. Mimir's tests give the cache a test that matches everything, so they pin neither reading. Mimir #17592 (December 2026, observed on 3.2.1) reports the same cause in production, with a worse effect in its title: the "periodic sync drops a tenant's first rule group". Its reporter's poll tick was "~567 s against a 600 s TTL, so roughly every other periodic hit it". With the ruler's API in the model, the acceptance scenarios reproduce that drop.
- **A late evaluation runs at once and keeps its grid.** Prometheus's group loop runs on a Go ticker, which holds one tick while the loop is busy. An evaluation that outlasts its interval is followed at once by the next, stamped with the latest slot that has passed, and the evaluations after it fall back on the group's grid. The slots in between are skipped and counted as missed.

## Findings from the acceptance scenarios

These are measurements of the model. Each scenario's assertions pin a mechanism, and these numbers are what the runs showed. They are frozen in `expected/findings.json`: a run that measures a different value fails, and the numbers the series quotes are checked against the frozen file by `tests/test_quoted_findings.py`. Where the outcome depends on phases or draws, an ensemble of seeds is reported.

- **With the three block caches, a repeated store-path query reads nothing from the bucket, and what still reaches the bucket comes mostly from the compactor, which has no cache.** Dashboards (8 panels over 24 hours, every 30 s) and an ad-hoc 7-day query every 5 minutes ran throughout. The results cache answered nearly all of them, so a dashboard-only deployment sends v3 and v4 almost no store-path traffic. The figures below are for the queries the results cache misses: a client sent one store-path query every 30 s straight to the queriers, cycling through the eight panel selectors. Each query's range ended before the ingesters' 13-hour window, so only the store-gateways could answer. The hour from 20 h to 21 h, seeds 1 to 3, 120 queries each, none failed.
  - **Bucket reads in the hour:** v3 474, 458 and 505; v4 88, 72 and 120, a fall of 76% to 84%.
  - **The store-gateways' share:** 396 reads in every v3 seed, 3 range reads per query (2 index ranges and 1 chunks range) plus 36 gets, heads and lists. In v4 they made 16 to 19 reads, all gets, heads and lists, and no range read after warm-up.
  - **What remains in v4:** the compactor's 40 to 88 reads (56% to 73% of the total), the ingesters' 12 and the queriers' 1 to 4. At the defaults the compactor has no cache, so after the caches its traffic dominates the bucket's.
  - **Latency:** 22 ms at p50 and p99 in v3, 10 ms in v4. The workload is 40 series a tenant and the queries repeat, so the two percentiles coincide. The figures show the order of the saving, not a production latency.
  - **The mechanism, v4 seed 1:** a selector no panel asks for read 2 objects by range the first time (30 ms) and none of them the second (10 ms), with the same answer.
- **The compactor's index writes clear nothing cached, so a reader can pick up a superseded bucket index from another party's read. The 5-minute lifetime bounds how old the copy is, not how long the reader keeps it.** Seed 1, 15 hours, the compactor rewriting tenant-0001's bucket index 47 times, store-path queries sent straight to the queriers from 2 h. Each reader re-reads the index on its own schedule: a querier once its copy is 15 minutes old (checked every minute ± 20%), a store-gateway at each sync (15 minutes ± 20%, drawn once).
  - **Reads behind the bucket:** none in v3. In v4, 3 of the queriers' 93 reads and 8 of the store-gateways' 141 returned an index the compactor had already replaced, at most 146.8 s and 247.6 s behind, both under the 300-s lifetime.
  - **Time from each write until a reader holds it or a newer one,** at the median and at most:
    - queriers: 491 s and 904 s in v3, 520 s and 1,076 s in v4;
    - store-gateways: 453 s and 1,055 s in v3, 504 s and 1,318 s in v4.

    Without a cache the wait is the reader's own schedule. With it, a stale read adds a whole re-read interval, since the reader keeps that copy until its next re-read.
- **The caches move the failures of a short deletion delay in both directions, and the phase of the querier's re-read decides which.** v2's read path with the deletion delay at 30 minutes, one query a minute, seeds 1 to 6. Without the caches, 4 queries failed the consistency check: 1 in seed 1 (2,088 s after the mark) and 3 in seed 5 (2,350 to 2,470 s). With v4's three caches, 7 failed, all in seed 1 (2,628 to 2,988 s), and none in seed 5. Every query that succeeded returned every sample. Both mechanisms were traced, not inferred.
  - **The caches hide a deleted block.** A store-gateway that still has a deleted block loaded answers for it from the index and chunks caches. The traced window ran from the deletion to 11 minutes after it in seed 1, and to 6 minutes after it in seed 5. In it, no store-gateway read any of the deleted blocks' objects from the bucket, so the queries succeeded with the right data: the compacted block holds the same series. Without the caches the same reads returned 404 and the query failed. Seed 5's three failures, and seed 1's one, went this way.
  - **The metadata cache keeps the querier on a deleted block.** In seed 1, times from the mark:
    1. A store-gateway read index v5 from the bucket at 1,836 s, which stored it for 5 minutes.
    2. The compactor deleted the source blocks and wrote v6 at 2,041 s.
    3. The querier's re-read at 2,113 s found v5 in the cache, so it kept an index that still listed the deleted blocks until its next re-read at 3,031 s. Without the cache that re-read fetched v6, and the window closed at 2,113 s.
    4. The store-gateways dropped the blocks at their syncs, the last at 2,597 s. From then on no store-gateway could answer for blocks the querier still expected, and every query failed until 3,031 s.
  - Whether a deployment sees fewer failures or more depends on where the querier's re-read falls against another party's read, the same phase dependence v2 found. The caches change which phases fail, and nothing in the configuration says which phase a deployment is in.
- **At this workload, a restarted metadata memcached costs the bucket nothing: what it held was either not asked for, or asked for once earlier than it would have been.** One of the three metadata servers was restarted at 14 h, with store-path queries running since 13 h. Seeds 1 to 3 were each compared with the same run without the restart, over the next 15 minutes.
  - The server came back empty: it had held 4, 3 and 4 live items.
  - Bucket reads by party were identical in both arms in every seed (seed 1: compactor 7, querier 1, ruler 5, store-gateways 21), and the bucket answered no SlowDown.
  - Seed 1's server held three object-attribute entries and the rulers' cached listing of rule tenants, which had 536 s left. Attribute entries live 7 days; a store-gateway reads them when it first loads a block, or reads a chunks object past its in-memory copy. Nobody asked for these three in the 15 minutes. After the restart, ruler2's listing at 240 s missed and read the bucket; it stored a fresh copy, so ruler1's listing at 559 s, which in the control run missed because the old copy had expired, now hit. One bucket read moved 319 s earlier; none was added. In seeds 2 and 3 every ruler and store-gateway bucket read fell at the same moment in both arms.
  - **Scale limits this finding.** With one tenant of 40 series, the three metadata servers held 18 live items between them. The burst a restart sends to the bucket grows with what the lost server held and how soon its parties ask again; a production metadata tier holds listings, marks and indexes for thousands of tenants. The model shows the mechanism (the server returns empty, its keys miss, the next read goes to the bucket) and no figure for that size.
- **A rule group changed in the bucket reaches its ruler within one poll interval without the rule cache, and within two with it. Through the ruler's API it arrives within about a minute either way.** A recording rule was added to tenant-0001's group at a moment drawn uniformly within the 10 minutes after 1 h, by a bucket write or through ruler1's API. The figure is the time to the added rule's first evaluation, over 30 seeds; each seed changes the group at the same moment in every arm.
  - **Bucket, without the rule-storage cache:** 69.1 to 618.6 s, median 231.45 s.
  - **Bucket, with it:** 69.1 to 1,063.8 s, median 484 s. The cache made the change later in 12 seeds, in 7 of them by more than one poll interval and an evaluation. In the other 18 both arms took the same time.
  - **API, with or without the cache:** 15.6 to 69.1 s, median 42.65 s, the same in both arms: up to two 10 s ticks until the owner syncs the tenant, then the group's next slot. It beat the uncached bucket path in 29 seeds and tied it in the other.
  - Each ruler draws its poll interval once, uniformly within 10 minutes ± 10%. A group's cached copy is read only by the ruler that owns it, and lives 10 minutes from the miss that stored it. An owner that drew less than 10 minutes reads the cached copy at every other poll, and when the first poll after the change is one of those, the change waits a second interval. An owner that drew more misses at every poll, and the cache changes nothing.
  - Mimir's comment beside the setting accepts stale rules "for about a polling interval (2 intervals in the worst case scenario due to the jitter applied)". The model shows that the jitter settles it once per ruler, and half the draws fall under 10 minutes. The API path is the default and skips the cache; the polling figures describe a change written to the bucket directly.
  - **What changed from the first version:** the change came at exactly 1 h in seeds 1 to 6, and the API was not modelled.
- **A new tenant's first rule group, set through the API, stops for a poll interval when the next periodic sync of its ruler reads a tenants listing cached before the change.** This is the drop Mimir #17592 reports. A group for a tenant with no rules was set through ruler1's API at a moment drawn as above. 30 seeds:
  - The API sync started the group in every seed: the ruler that owns it synced the tenant 10.2 to 19.6 s after the change. Where nothing stopped it, the first evaluation came 17.9 to 76.7 s after the change (median 48.9 s).
  - In 7 seeds the owner's next periodic sync read the cached listing, which did not yet hold the tenant, and dropped the group. It stopped for 600 to 720 s (median 620.3 s), until the following periodic sync read a fresh listing. In 2 of the 7 the drop came before the group's first slot, so its first evaluation waited for that later sync.
  - In the other 23 seeds the group ran without a gap: the owner's next periodic sync came after the cached listing had expired.
  - #17592's reporter saw "roughly every other periodic" hit it. The model's 7 in 30 is for two rulers that each draw their jitter once; it shows the mechanism and a frequency for this deployment only.
- **Samples later than the evaluation delay are missing from a recorded series for good. A cut shorter than about 6 minutes loses none.** One writer's remote-write to the distributors was cut, starting at a moment drawn uniformly within the 10 minutes after 2 h, while the rulers evaluated every minute. Each slot counts the series with a sample in the 5 minutes ending 1 minute before it: the lookback, then the evaluation delay. 30 seeds, the 40 slots from 10 minutes before the cut to 30 minutes after it.
  - **3-minute cut:** no slot was short in any seed.
  - **8-minute cut:** 2 or 3 of the 40 slots recorded nothing in every seed (3 in 16 seeds, 2 in 14). The same count taken afterwards over each of those slots' windows finds all 40 series, so the gap in the recorded series stays: nothing evaluates a slot twice.
  - The short slots fell 345 to 500 s after the cut began. A slot comes up empty only if no sample in its window has arrived when it is evaluated. Its window starts 6 minutes before it, and the samples from before the cut arrived on time, so only a slot about 6 minutes into the cut can lose its count. The last one that can is evaluated before the writer's backlog lands.
  - The writer reaches the distributors through an HTTP/1.1 pool that closes a connection whose request timed out, as Prometheus's remote-write client does, so its first delivery after the heal comes within 20 s.
  - **What changed from the first version:** the cut came at exactly 2 h in seed 1 only, and the writer kept one long-lived connection to each distributor, whose retransmission timer had backed off to 2 minutes during the cut. Its first delivery came 89 s after the heal, and that run lost 4 slots.
