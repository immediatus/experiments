# Cairn v3: design note

## Requirement

One heavy tenant starves the others' queries. In v2 a reader's query goes straight to a querier, which runs it at once. A tenant that sends long-range queries fast enough keeps every querier busy, and every other tenant's queries wait behind its work. Dashboards also repeat the same queries every refresh, and each repetition costs a full execution against ingesters and store-gateways.

## Change

- **A query-frontend** takes every query. It splits a query into one piece per UTC day, with at most 14 pieces of one query in flight. It answers each piece from a results cache in memcached when it can, and caches what it computes, except for the most recent 10 minutes. It retries a piece that fails with a server error up to five times.
- **A query-scheduler** holds the queue that the frontends write to. Each tenant has its own sub-queue of at most 100 outstanding requests; beyond that the frontend gets HTTP 429. Queriers take the tenants in rotation, so a tenant with a long backlog gets one turn in each round, like every other tenant.
- **Queriers become workers.** Each runs 8 worker loops, which pull requests from the schedulers and send results back to the frontend that asked.

## Genesis moves

- **Indirection:** the queue between frontends and queriers.
- **Accretion:** every tenant's queries arrive on one queue, and every new tenant and dashboard adds to it.

## Precedent

- The query-frontend, with splitting by day and a results cache: Cortex, from a July 2018 design ("Cortex Query Optimisations", cited by the family's history but not read). Thanos embedded the same frontend in 2020.
- The queue inside the frontend: Cortex's "Scalable Query Frontend" proposal (April 2020) records that operators ran very few frontends to keep tenant fairness, because each frontend held its own queue.
- The query-scheduler: Cortex #3374, released in Cortex 1.6.0 (29 December 2020): "simply a queue of requests, moved outside of Query-Frontend".
- Mimir 3.2.7 keeps all three, and Cairn copies its defaults.

## Rulings

- **Mimir 3.2.7 supplies the semantics and the defaults of everything v3 adds.** Query sharding stays out: Mimir shards only aggregations, and a Cairn query is a plain selector. Remote execution, subquery spin-off, error caching and the cardinality and labels caches also stay out.
- **The results cache is on.** Mimir's flag defaults to off, but Mimir's own deployments turn it on with memcached.
- **A Cairn query returns raw samples,** so a cached piece holds series rather than evaluated points, and cached entries are larger than Mimir's.
- **Two frontends, two schedulers and three results-cache memcacheds,** as Mimir's jsonnet deploys them (`memcached-frontend`: 3 replicas, 1 GiB each, 25 MiB items; a 500 ms client timeout). Frontends and queriers find the schedulers from a fixed list, which stands in for the DNS name they re-resolve every 10 seconds.
- **The per-query parallelism stays 14 and the per-tenant outstanding limit 100.** The jsonnet raises them to 240 and 800 only together with query sharding, which is out.

## What the diagram leaves out

It is drawn the way Mimir's documentation draws the read path: requests go from the frontend to the scheduler and on to the querier, and results come back from the querier to the frontend. It shows no queue, no tenants and no limit. The arrow into the querier points the way the request travels, though the querier is the one that asks: it pulls, and a scheduler with no querier waiting holds the request. The results cache is a box beside the frontend; the diagram does not say that a cached piece is trusted for seven days, or that what it trusts is that no sample arrives more than ten minutes late.

## Findings from the acceptance scenarios

These are measurements of the model. Each scenario's assertions pin a mechanism, and these numbers are what the runs showed. They are frozen in `expected/findings.json`: a run that measures a different value fails, and the numbers the series quotes are checked against the frozen file by `tests/test_quoted_findings.py`. Where the outcome depends on phases or draws, an ensemble of seeds is reported.

- **The frontend's day splits admit queries that the chunk limit refuses whole, and the dashboards wait behind them.** A heavy tenant sent ad-hoc 7-day queries, arriving every 6 s on average, each over a new selector whose series count is heavy-tailed with a mean of 20,000. Two tenants' hourly dashboards were refreshed every 30 s. Every caller gave up at 30 s, the default timeout of Grafana's data-source client. The querier refuses with HTTP 422 a request that would fetch more than 2,000,000 chunks (`-querier.max-fetched-chunks-per-query`, on by default); the sample limit is left out because Mimir's default engine does not enforce it. 30 seeds, 30 minutes each:
  - **v2:** the chunk limit refused every one of the heavy tenant's queries, 277 to 315 a seed. A whole 7-day query over the smallest selector the draw gives, about 6,700 series, fetches some 2.5 million chunks. Dashboard p99 was 0.12 s in every seed.
  - **v3:** the frontend sends one request per day, and the querier checks each request against the limit on its own. Of the heavy tenant's queries, 211 to 262 a seed were answered, 31 to 61 were refused because one day of their selector passed the limit, and 0 to 54 timed out at 30 s. Dashboard p50 fell to 0.04 s, since the results cache answers the older part of each refresh. Dashboard p99 rose to 4.5 to 15.7 s (median 9.2 s), and no dashboard query failed. In every seed the heavy tenant waited longest in the queue: p99 14.5 to 26.5 s, against 4.5 to 17.8 s for the dashboards.
  - **What this shows:** the limit is written per query and enforced per request. The split turns a query the limit refuses into day-sized requests it admits, so the same setting bounds less behind a frontend than in front of a querier. The dashboards' p99 in v3 is the cost of work v2 never admitted, and the fair queue orders the turns of that work without removing it.
  - **What the model leaves out:** it charges CPU only, so a querier's 24 GiB memory limit plays no part.
  - **What changed from the first version:** it had no chunk limit and a 300 s caller, so v2 ran every heavy query and v3 refused some with HTTP 429. That version's figures are withdrawn.
  - A first version of the scenario gave every heavy split the same cost. Equal jobs under shared CPU finish together, so slots freed in bursts every 18 s. The heavy queries now match a heavy-tailed number of series, as ad-hoc queries over metrics of different cardinality do.
- **Repeated dashboards cost the store path nothing in v3.** Eight panels over the last 24 h, refreshed every 30 s, measured over the hour after 14 h of running.
  - **v2,** per refresh: 8 store queries, 12.5 store-gateway requests and 49.1 bucket requests beyond the bucket's background load of 0.8. A store-gateway reads each block it serves in at least three range requests: the postings, the series and the chunks.
  - **v3,** per refresh: no store query, no store-gateway request, no bucket request beyond that background. Every panel's old part came from the results cache.
  - Both still asked the ingesters 8 times per refresh, for the part newer than the 10-minute freshness window.
  - HTTP 500s: 2 in v2 and 1 in v3, all in the first two minutes while the ingester ring formed. None in the measured hour.
- **A sample that arrives more than 10 minutes late is missing from cached results for as long as the entry lives.** One writer's remote-write was cut off for 15 minutes while a dashboard looked at the last hour every minute. When the cut healed, the writer's retries delivered every sample.
  - In v2, a query from 5 minutes before the cut to 3 minutes after it returned all of them, at every check from 30 minutes to 4 hours after the cut.
  - In v3 the same query lacked 480 acknowledged samples (the 3 minutes after the cut) at every check, because the dashboard had cached that range while it was empty. A merged extent keeps the time of the oldest query that filled it, so the gap stays until 7 days after that query, however often the entry is rewritten. The flag's text says it prevents "caching very recent results that might still be in flux"; the model shows what "recent" assumes.
- **A dashboard of 9 panels over 14 days is the first to draw HTTP 429.** Each panel holds up to 14 splits in flight, so 9 panels put 126 requests into one scheduler, against 16 querier slots and 100 queued.
  - At 9 panels only 2 panels failed, not the 10 the arithmetic suggests. A refused split fails its panel, which withdraws the panel's other splits and makes room for the rest. At 14 panels, 7 failed.
  - The configuration reference says requests "in flight" above the limit fail with 429. The code counts only queued requests, so the documented limit and the enforced one differ.
- **A scheduler crash strands the requests it holds until their callers give up, at 30 s.** Nothing in Mimir's frontend fails an enqueued request when its scheduler dies: the request waits for a result that will not come, the mechanism Mimir #16990 reports. Each seed ran twice in the heavy-tenant setting above, without and with a crash of one of the two schedulers at 600 s. The two runs are identical until the crash, so each query sent before it is compared with itself. 30 seeds:
  - In 11 seeds the crashed scheduler held queued requests, all of them the heavy tenant's (1 to 17 requests). In the other 19 it held none, and no query sent before the crash changed its outcome.
  - 12 queries that the run without the crash answered timed out in the crash run, spread over 8 seeds. Each was sent in the 10 s before the crash, and none waited longer than its caller's 30 s.
  - 3 queries in 2 seeds went the other way: they timed out without the crash and were answered with it, because the requests lost with the crashed scheduler no longer waited ahead of them.
  - No dashboard query failed in either run.
  - Requests already handed to a querier are not stranded: the querier finishes them and answers the frontend directly (the querier-worker tests show this; this scenario did not count them).
  - **What changed from the first version:** its caller waited 300 s, a figure with no source, and seeds 1 to 3 showed up to 17 stranded queries a seed. With Grafana's 30 s a stranded query costs its caller at most those 30 s, and the frontend's 2-minute write deadline plays no part, because the caller has left by then.
