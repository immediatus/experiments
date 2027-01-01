# Cairn v5: design note

The sections down to "What the diagram leaves out" were written before any v5 mechanism existed. The findings were added after the acceptance scenarios ran.

## Requirement

Two pressures meet. Every ring of v1 to v4 lives in one consensus store, so every heartbeat of every ring is a write that store must order, and the number of heartbeats grows with the cluster. And every tenant uses every ingester, querier, store-gateway and ruler, so one tenant that overloads its replicas overloads them for all.

## Change

- **Gossip replaces the consensus store for every ring,** by the documented migration and on a running cluster. Every ring client moves to a `multi` store with the consensus store primary and gossip secondary; writes are mirrored; the primary is switched; mirroring stops; the old store is removed.
- **Shuffle sharding** gives each tenant a subset of the ingesters (writes and reads), the queriers, the store-gateways and the rulers.
- **Global limits** replace per-replica ones. A tenant's ingestion rate is divided by the number of healthy distributors, and its series limit by the number of ingesters in its shard.
- **Per-tenant limits by class** move into the runtime overrides, one file that every component rereads every 10 seconds.

## Genesis moves

- **Substrate:** one gossip cluster now carries every ring. Components that shared nothing but a store address now share delivery, timing and membership.
- **Control:** each global limit is computed from a ring's member count, so the ring becomes an input of admission control.
- **Coexistence:** for the length of the migration every ring lives in two stores, and the processes disagree about which one is primary.

## Precedent

- Gossip: experimental in Cortex 0.4.0 (2019-12-02), the default for the distributor and ingester rings in Mimir 2.0.0 (2022-03), and for `memberlist_ring_enabled` in Mimir's jsonnet 2.2.0 (2022-07-21).
- Shuffle sharding: Cortex 1.4.0 and 1.5.0 (2020-10 and 2020-11), marked stable in 1.9.0 (2021-05-14).
- The multi-store migration and the `multi_kv_config` section of the runtime overrides are documented procedures of Mimir.

## Rulings

- **Mimir 3.2.7 supplies the semantics, its jsonnet the shard sizes and the tenant classes.** In Mimir's code and jsonnet shuffle sharding is off by default; v5 turns on all five of the jsonnet's switches.
- **The topology stays at 12 ingesters,** with 3 distributors, 24 queriers, 6 store-gateways and 3 rulers. A shard larger than its ring is the whole ring, so on the ingesters only the two smallest tenant classes (shards of 3 and 6) get a strict subset. Every figure about tenant isolation on the ingesters names the class it was measured on, and none is extended to the larger classes.
- **The compactor joins a ring,** as Mimir's always does. It stays a single replica, so its ring has one member and divides no work.
- **No zones.** They enter in v6, since the jsonnet refuses ingest storage with fewer than two ingester zones.
- **Count-valued limits are scaled by 1/1,000,** with the ingester target in the shard-size formula, so shard sizes and the rate-to-series ratio of each class are the jsonnet's. Scenarios that test a limit are repeated at 1/100.
- **Scenarios that test a series limit write stripes of one series,** because a stripe hashes as one token and would land whole on one replica set.
- **Ingester read-only mode is left out.** It belongs to downscaling in Mimir 3.x.
- **A query of death is an exogenous bug:** a request that crashes the querier processing it, as Mimir's shuffle-sharding page describes. What happens after the crash is the model's own outcome.

## What the diagram leaves out

Everything v5 changes. The diagram is v4's, box for box and arrow for arrow, because the family's architecture page draws neither the gossip cluster nor the runtime overrides. A reader comparing the two drawings sees two identical systems. Between them every ring has moved to another store, every component has gained a shared configuration file, and two limits have come to depend on a ring's member count.

## Findings from the acceptance scenarios

These are measurements of the model. Each scenario's assertions pin a mechanism, and these numbers are what the runs showed. They are frozen in `expected/findings.json`: a run that measures a different value fails, and the numbers the series quotes are checked against the frozen file by `tests/test_quoted_findings.py`. Counts are Mimir's divided by 1,000 unless a line says otherwise. Three figures stand for the least, the median and the most over the seeds.

- **A growing ring cuts a tenant's series limit at once, and the series already held leave only at compaction.** Each ingester allows the global limit times 3 over the ring size. Six ingesters became twelve while a tenant on the whole ring used part of its limit; a minute later a fifth of its series were replaced, as a rollout of its pods does. Ten seeds an arm.
  - **The share fell from 500 series an ingester to 250.** At 70% of the global limit the first ingesters held up to 360 / 383 / 406 and went on accepting samples for them. Nothing was refused until the rollout.
  - **After the rollout the first ingesters refused every series new to them.** 14 / 20 / 39 of the tenant's 700 current series could not be queried, 2% to 6%. The tenant had never passed 70% of its limit on distinct active series.
  - At 45% of the limit some ingesters refused, but two replicas of three nearly always accepted: 0 / 0 / 2 series were missing. At 30%, and in every run without the new ingesters, nothing was refused.
  - At 1/100 scale, three seeds at 70%: 127 / 227 / 308 of 7,000 series, 2% to 4%.
- **The divided rate limit follows the ring's count, and the count is late in both directions.** A tenant offered twice its rate to three distributors. A fourth joined, and later the machine of one was lost. Thirty seeds. Five more at 1/100 gave the same median admitted shares within 0.01, and a full rate back after 60 / 65 / 75 s.
  - **On joining,** the tenant was admitted 1.20 / 1.25 / 1.28 times its rate over the next 40 s. The burst is not divided, so a new distributor brings a full one: 10 s of the tenant's rate.
  - **On the loss,** the tenant was admitted 0.75 / 0.76 / 0.78 of its rate from 5 to 60 s after it, though every remaining distributor was healthy. The lost one is counted until its last heartbeat is a minute old. The full rate was back after 55 / 67.5 / 75 s.
- **A writer that keeps one connection gets one distributor's share of its tenant's rate.** With three distributors, a tenant offering half its rate lost 33% of its samples, and one offering three quarters lost 56%, the same in all ten seeds. At a quarter it lost none. With a connection per request none of the arms lost a sample. Mimir's documentation asks for writes to be spread evenly over the distributors; the limit is right only if that holds.
- **An outage of the ingesters becomes data loss at the rate limiter after it ends.** Two of a tenant's three ingesters lost their machines for two minutes. The writer offered half the tenant's rate and retried, as Prometheus does for a 5xx. Ten seeds an arm.
  - With requests of a tenth of the burst, nothing was lost during the outage. When it ended the writer sent its backlog as fast as it was acknowledged, the limiter answered 429, and Prometheus drops a 429. 13,499 / 14,348.5 / 15,854 samples were lost, 64% to 75% of what the two minutes produced.
  - With requests of three quarters of the burst, the retries alone spent the rate, because the limiter is charged before the push is replicated. The loss then began during the outage.
  - With the same limits raised a hundredfold nothing was lost, and the retries were as many. The retry policy and the limiter are each correct alone.
- **A shard of queriers does not contain a query of death unless dead queriers are remembered.** One tenant sends a query that crashes the querier running it. There are 24 queriers, and five other tenants query. Ten seeds an arm.
  - One such query every 10 s: 23 / 24 / 24 queriers crashed in the first minute with a shard of 10 and with no shard alike. Of the other tenants' queries 3.6% / 5.1% / 16.9% failed with the shard and 3.3% / 6.1% / 16.7% without it. Each crashed querier is replaced in the shard at once, so the shard moves across the fleet.
  - With a 60 s forget delay the crashes in the first minute stopped at the shard's 10. Failures of others fell to 0 / 2.1% / 7.5%, and all 24 queriers still crashed before the run ended.
  - One every 30 s crashed all 24 queriers in every arm and failed no query of another tenant.
- **Writes share less when the shard is smaller, and only overload shows it.** Fifteen tenants write 4 samples a second each to twelve ingesters, and a sixteenth writes more; one sample costs the CPU of 1,000. Counted are the tenants of the fifteen whose 99th-percentile write takes over 1 s or fails. Five seeds an arm.
  - At 10 samples a second, none in any arm. At 80, 0 / 2 / 4 with a shard of three ingesters, 5 / 9 / 12 with six and 11 / 14 / 14 with all twelve. At 160, 0 / 2 / 4, 8 / 9 / 12 and 14 / 14 / 15.
  - With a shard of three, the tenants hit are as many as those that share two or more ingesters with the heavy one.
- **Gossip and one store both deliver ring updates in about a second at these sizes; their tails differ.** A heartbeat counts as delivered when every reader has it.
  - On Consul the median was 0.01, 0.99 and 1.00 s for 12, 48 and 192 members, and the slowest took 1.88 s. Every heartbeat is one compare-and-swap: 1,545 for 1,536 heartbeats at 192 members. The store showed no strain.
  - On gossip the median was 0.34, 0.58 and 0.77 s. At 48 members 14 of 1,920 heartbeats took over 2 s, the slowest 14.9 s, and six were overtaken by the next before some reader had them.
  - Gossip sends more: about 35,600 messages against 3,456 over four heartbeats of 48 members, and about 177,500 against 13,800 at 192, as means over the runs.
- **The documented migration loses nothing, and for over a minute the processes disagree on the primary store.** Ten runs through six steps dropped no sample, failed no read and reported no mirroring error. At step 3, the switch of the primary, the processes differed for 64.5 / 77 / 89 s, because each rereads the overrides file on its own timer. Mirroring covers that interval. The two rollouts took 246 s and about 222 s.
- **A distributor takes traffic for 0.02 to 0.03 s before it has counted its ring.** It was ready at 14.97 s and divided the tenant's rate from 14.99 s; in between it granted the whole rate. An ingester was never ready without a limit.
- **Making an ingester shard smaller hides acknowledged samples for twelve hours.** A tenant's shard went from six ingesters to three in a cluster older than the 13 h lookback. Every ten minutes a query asked for everything written so far. Three seeds.
  - 71 of 90 queries came back short, from 0.2 to 12.0 h after the change, and the worst lacked 19% / 21% / 22% of the acknowledged samples. Nothing was dropped and no query failed. The samples sat in ingesters the querier no longer asks, until the store answered for them.
  - With the querier's ingester sharding switched off first and back on 13.2 h later, as the documentation says, no query was short. Making the shard larger, from three to six, hid nothing.
  - The last process read the change 72.5 / 83 / 96 s after it was published.
