# Falsification Criteria

Each part of the series ends with observations that would refute it, each with the condition, the prediction
and what would count as a refutation. They are predictions: the posts were written without running them, and
nothing here claims they have been confirmed. Mimir and Cairn, the two specimens the predictions were drawn
from, cannot test them. F1, F2 and F5 ask for another system, F8 for other projects' procedures, and F11
for later releases of Mimir. F3, F4, F6, F7, F9, F10, F12 to F16, F18, F19, F22 and F23 ask for a run or a
later release of Mimir, and F17, F20, F21 and F24 for a staged medium, a service behind proxies or a chain of
services. The full wording is in each post; anyone can test them and report the outcome, refutations
included, as [Reporting a run](#reporting-a-run) describes.

## Status

| Criterion | Post | What it tests | Predictions from | Status |
|---|---|---|---|---|
| F1 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/#falsification-criteria) | Few seams of two components, by deployment and by target | T1, T3 | predicted, not yet run |
| F2 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/#falsification-criteria) | Request-flow views leave coordination media off | T1, T2, T4 | predicted, not yet run |
| F3 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/#falsification-criteria) | The overrides stay the widest seam in later releases | T1 | predicted, not yet run |
| F4 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/#falsification-criteria) | The ruler's queriers are wired to the store-gateways and do not use them | T2 | predicted, not yet run |
| F5 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/#falsification-criteria) | A wide medium masks at least half of the media of three or more components | T3 | predicted, not yet run |
| F6 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/#falsification-criteria) | The overrides' view window lies between 8.9 and 9.9 seconds | T6 | predicted, not yet run |
| F7 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/#falsification-criteria) | Strong reads from the rule path reach the ingesters without offsets | T1 | predicted, not yet run |
| F8 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/#falsification-criteria) | Every procedure across two parties passes through a third configuration | Proposition 3, Mimir's three documented migrations (source read, Part 2) | predicted, not yet run |
| F9 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/#falsification-criteria) | An in-place migration switched before 12 hours loses older samples until they reach the store | source read (Part 2), Cairn v6 migration runs | predicted, not yet run |
| F10 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/#falsification-criteria) | The queriers' copy of the retention cuts a raised lookback at 13 hours | T11 | predicted, not yet run |
| F11 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/#falsification-criteria) | Fewer than one in five default changes to a shared medium state a condition across components | T10 | predicted, not yet run |
| F12 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/#falsification-criteria) | Decoupling moves the cost of heavy reads from the writers to strong reads | T12 | predicted, not yet run |
| F13 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/#falsification-criteria) | The compactor handover fails queries between 45 and 60 minutes after the stop | source read (Part 2), Cairn v6 handover runs | predicted, not yet run |
| F14 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/#falsification-criteria) | A smaller shard set in one step returns incomplete queries for 12 hours | source read (Part 2), Cairn v5 smaller-shard runs | predicted, not yet run |
| F15 | [A Latent Common Cause](https://e-mindset.space/blog/seam-aware-architecture-part3-a-latent-common-cause/#falsification-criteria) | The service graph of Mimir's spans draws only the queues as media | T13 | predicted, not yet run |
| F16 | [A Latent Common Cause](https://e-mindset.space/blog/seam-aware-architecture-part3-a-latent-common-cause/#falsification-criteria) | eBPF instrumentation adds the media behind network calls and not the gossip cluster or the overrides | T13 | predicted, not yet run |
| F17 | [A Latent Common Cause](https://e-mindset.space/blog/seam-aware-architecture-part3-a-latent-common-cause/#falsification-criteria) | FCI returns a medium as a group of its parties | Proposition 5, T23 | predicted, not yet run |
| F18 | [A Latent Common Cause](https://e-mindset.space/blog/seam-aware-architecture-part3-a-latent-common-cause/#falsification-criteria) | Node rankers blame the parties that touch the most media | T1 (tested on Cairn in T14: held for one fault of three) | predicted, not yet run |
| F19 | [A Latent Common Cause](https://e-mindset.space/blog/seam-aware-architecture-part3-a-latent-common-cause/#falsification-criteria) | A cause and its twin of one reach are named right at most half the time | Proposition 6, T17 | predicted, not yet run |
| F20 | [Every Control Is a Party](https://e-mindset.space/blog/seam-aware-architecture-part4-every-control-is-a-party/#falsification-criteria) | The delay grows with copies of an adaptive limit | T15 | predicted, not yet run |
| F21 | [Every Control Is a Party](https://e-mindset.space/blog/seam-aware-architecture-part4-every-control-is-a-party/#falsification-criteria) | Pooling the limit leaves the delay in place | T15 | predicted, not yet run |
| F22 | [Every Control Is a Party](https://e-mindset.space/blog/seam-aware-architecture-part4-every-control-is-a-party/#falsification-criteria) | A split divides the limit by what each side sees | T16 | predicted, not yet run |
| F23 | [Every Control Is a Party](https://e-mindset.space/blog/seam-aware-architecture-part4-every-control-is-a-party/#falsification-criteria) | The split outlasts the heal without a rejoin | T16 | predicted, not yet run |
| F24 | [Every Control Is a Party](https://e-mindset.space/blog/seam-aware-architecture-part4-every-control-is-a-party/#falsification-criteria) | Nested retries multiply the last hop's attempts, and a budget per hop bounds them | Proposition 9, T22 | predicted, not yet run |

## What each criterion needs

- **F1, F2, F5.** A second production system of ten or more components, with its media counted from source or
  configuration as the post's section on reading the seams in one's own diagram describes. For F1, both counts:
  each deployment as a component, and each target or binary as a component. For F2, the system's official
  architecture diagrams as published. Section T1 and section T3 show the same counts for Mimir, and T1 and T4 how
  its official diagrams draw its media.
- **F3.** The extraction of T1 rerun on a later Mimir release in the ingest-storage architecture, with the pins in
  `data/pins.py` moved to that release.
- **F4.** Mimir 3.2.7 at its default query settings with a ruler whose rules look back a few hours, and the
  store-gateways' request logs.
- **F6.** Mimir 3.2.7 with 31 readers of the overrides at the default reload period, at least 50 irregular edits,
  and each process's exported hash of the runtime configuration sampled every 100 milliseconds, measured from
  the edited file's arrival on that process's node. T6 gives the band and the share of phase arrangements that
  fall outside it, 48 of 10000.
- **F7.** Mimir 3.2.7 deployed from the release's configuration with ingest storage and DNS discovery of the
  query-schedulers, a ruler evaluating a group in which one rule reads another's output, and the ingesters'
  requests and the release's alert for strong reads without an offset.

- **F8.** The published procedures of other projects for changes across two components, each with the
  procedure's own statement that both mixed configurations break a condition, and the project's incident record
  for the window.
- **F9.** Mimir 3.2.7 migrated in place by the steps of its deployment configuration, with the queriers switched
  less than 12 hours after the dual write began, and queries for a tenant's history from the switch until the
  data passes the store cut-off.
- **F10.** Mimir 3.2.7 with the settings of T11's arm that raises the lookback and leaves the queriers'
  retention at its default, a partition scaled down with its ingesters kept, and hourly queries for its data.
  T11 gives the hours at which the data goes missing in the simulation.
- **F11.** The `[CHANGE]` entries of the releases after 3.2.7, classified by the rubric of T10, which states its
  two raters and their agreement.
- **F12.** One Mimir 3.2.7 cluster in each architecture at the same write load, with the extra queries of T12
  raising the busiest ingester above 90% of its cores, and the writers' push latency and the ingesters'
  strong-read wait recorded. In T12 the wait rose at each step in four seeds of five.
- **F13.** Mimir 3.2.7 at its default compactor, querier and bucket-index settings, in a cluster older than the
  12-hour store cut-off, every compactor stopped for 75 minutes under steady store queries, with each query's
  outcome and time.
- **F14.** Mimir 3.2.7 with shuffle sharding of ingesters in a cluster older than the queriers' 13-hour lookback,
  one tenant's shard lowered in one step, and complete queries for the tenant every ten minutes, compared with the
  samples acknowledged. Cairn v5's runs were short up to 12.0 hours after the change, when the hidden samples
  passed the 12-hour store cut-off.
- **F15, F16.** Mimir 3.2.7 with tracing on, its spans fed to the OpenTelemetry Collector's service graph
  connector or Tempo's metrics-generator at default settings, and for F16 OpenTelemetry eBPF Instrumentation 1.x
  on every node. T13 computes both graphs from the measured incidence of T1.
- **F17.** Repeated faults in one shared medium whose parties do not call each other, each party's offered load
  measured, and FCI run on the anomalies and loads with enough episodes for its independence tests: in the linear
  model of T23 with independent normal noise, 783 at a medium share of 0.1 and 30 at 0.5. One run at that count
  drops the pair about one time in five (T23 kept it in 0.785 to 0.809 of its draws), so the experiment is
  repeated and the criterion reads the share of runs.
- **F18.** Faults injected into Mimir 3.2.7's shared media in staging, ranked over the service graph by the implementations of the 11 methods that Fang and
  coauthors' re-evaluation releases. T1 gives the media each component touches. T14 ran two simpler node rankers on
  Cairn v6, a random walk on the trace graph and a magnitude ranking, and 14 of their 30 first picks went to the
  party with the most media: all ten for the cache, four for the bucket and none for the log.
- **F19.** Faults injected into Mimir 3.2.7's store-gateways and into the cache of index queries only they use,
  at levels that match the store-gateways' anomalies in mean and spread, ranked by any method on the components'
  request rates, errors and durations and the register. T17 gives the class the two causes share.
- **F20, F21.** A service whose k proxies run Envoy's adaptive concurrency filter at default settings in front
  of one pool of servers that serves fewer requests at once than eight floors, offered more than the pool serves,
  with k from 1 to 8, and for F21 the limit pooled. T15 gives the medians on Cairn's query path, where 16 workers
  sit below 8 times the floor of 3.
- **F22, F23.** Mimir 3.2.7 with the global ingestion rate strategy, one distributor cut off from the gossip
  cluster while clients and ingesters still reach it, a tenant offering twice its rate, and for F23 the rejoin
  interval at its default of zero. T16 gives the admitted rates on Cairn v6.
- **F24.** A chain of three services, each client making up to four attempts on failure with a timeout per
  attempt and no deadline that cuts retries short, the last service failing each attempt independently at a
  probability set by fault injection, and a second arm with a retry budget of a tenth at every hop. T22 gives the
  attempts per request at eight probabilities.

## Reporting a run

A report states its setup in full. It attaches:

- the system and release measured, and for Mimir the deployment's manifests and every flag that differs from the
  deployment of T1;
- for F1, F2 and F5, the incidence as a table of components, media and roles, the source of each entry (source,
  configuration or a run), and the diagrams compared, with their dates;
- for F8 and F11, the procedures or changelog entries read, with their links and the classification of each;
- for F17, F20, F21 and F24, the medium, service or chain staged, its parties, proxies or hops, and every setting
  changed;
- for F19, the faults injected with their levels, the anomalies of every component in each episode and each
  method's picks;
- for F4, F6 and F7, the trace the criterion names over the whole run: the store-gateways' request logs (F4), the
  per-process configuration hashes with timestamps and each node's file arrival times (F6), the ingesters' strong
  read requests with their offsets, the frontends' view of the partition ring, and the alert's history (F7);
- the section of `reproduce.py` whose prediction the run is compared with, and any input changed to match the
  system, so that the prediction can be recomputed.

A run that cannot meet a criterion's condition, for example because the system has fewer than ten components or
a flag cannot be set as the criterion requires, is reported as such and leaves the status unchanged.
