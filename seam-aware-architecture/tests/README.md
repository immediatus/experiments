# tests/

Every test of the experiment. `python3 reproduce.py --tests` runs the proper tests, which check a function or a
mechanism on a constructed input, and `python3 reproduce.py --check` runs them before it compares every section with
`expected/results.txt`. The simulation tests that [`experiment.json`](../experiment.json) lists under
`simulation_tests` run whole deployments for a second or more, and `python3 reproduce.py --simulation` runs them.
They are the files whose names end in `_runs` or `_scenarios`, listed whole, and a few slow tests listed by name
among the fast tests of a mechanism; [`test_simulation_files.py`](test_simulation_files.py) keeps that split.
`python3 -m unittest discover -s tests` runs every test.

## Helpers

| File | What it holds |
|---|---|
| [`conformance.py`](conformance.py) | Behaviour both runtimes must share, written once against a small adapter. |
| [`findings.py`](findings.py) | The scenario tests' report: each measured value is checked against `expected/findings.json`, and `python3 tests/findings.py LOG` refreezes from a run's log. |
| [`fixed_limits.py`](fixed_limits.py) | Per-tenant limits held in memory, for tests of what a component does with a limit. How a change reaches a component through the ConfigMap, the kubelet and the reload is tests/test_media_overrides.py's subject. |
| [`hashseeds.py`](hashseeds.py) | Run a Python snippet once under each of the hash seeds 0 and 1, from the tests' folder, and return the words each run printed: a determinism test asserts the two lists are equal. |
| [`model_path.py`](model_path.py) | Put model/ on sys.path so tests import cairn the way reproduce.py does. |

## Tests

| File | What it checks |
|---|---|
| [`test_adaptive.py`](test_adaptive.py) | The adaptive concurrency limit (Envoy's gradient controller) in front of the query-frontend's downstream requests, per copy or pooled, and the scheduler's cap set from capacity, the owner's face (the M10 design note). |
| [`test_blockfmt.py`](test_blockfmt.py) | A block's index and chunks objects, laid out so that range reads return bytes that parse. |
| [`test_bucketcache.py`](test_bucketcache.py) | The caching bucket: Mimir 3.2.7's `pkg/storage/tsdb/bucketcache`, in front of the object store. |
| [`test_cairn_incidence.py`](test_cairn_incidence.py) | Cairn's realised incidence from a run's recorded calls: media by server and key, roles by method. |
| [`test_cells.py`](test_cells.py) | Part 4: the splitting frontier exactly, cells staffed by the Erlang C formula to a target probability of waiting, against Halfin and Whitt's square-root rule, and a seeded many-server queue that checks the staffing. |
| [`test_chart_layout.py`](test_chart_layout.py) | Every chart's text reads at a phone's width and at the post's column width. |
| [`test_changelog.py`](test_changelog.py) | The census of Mimir's default changes (Part 2): parsing the CHANGELOG and the flag-prefix rule. |
| [`test_code_map.py`](test_code_map.py) | Checks that the experiment links every file of its code: each code folder has a README that links every file in it, and the experiment's README links each of those indexes. |
| [`test_commons_runs.py`](test_commons_runs.py) | Part 4 on the query path's queue (the M10 design note): the copies' adaptive limits, a pooled limit and the queue owner's cap, at the same offered load and a varying number of frontend copies. Simulation tests. |
| [`test_compactor.py`](test_compactor.py) | The compactor (Mimir 3.2.7 pkg/compactor, merge-only: -compactor.split-and-merge-shards 0). |
| [`test_component_metrics.py`](test_component_metrics.py) | What the v1 components export, under the names Mimir 3.2.7 uses (Cortex 1.0 for the querier's own bucket sync, which Mimir no longer has). Counters are exported as increments, gauges whenever they change. |
| [`test_conformance_real.py`](test_conformance_real.py) | The conformance suite against the real runtime: asyncio, loopback TCP and files. |
| [`test_conformance_sim.py`](test_conformance_sim.py) | The conformance suite against the simulation runtime. |
| [`test_data.py`](test_data.py) | Checks that the stored data can be traced and refetched: every file in data/ is listed in the manifest with the hash it has, its source, its terms and the commands that rebuild and check it; the sections can be pointed at a refetched copy; the Mimir fetcher's pins are the ones the stored files record; the realised incidence of the stored files is the one the series reports; and both fetchers write through the repository's `tools/cli.py`, which creates the folder `--out` names. |
| [`test_diagram_layout.py`](test_diagram_layout.py) | Every diagram reads at a phone's width and at the post's column width. |
| [`test_diagrams.py`](test_diagrams.py) | Part 1's three diagrams: each draws a structure the model has, and the Mimir one draws the measured incidence. |
| [`test_diagrams_part2.py`](test_diagrams_part2.py) | Part 2's diagram: Mimir's three documented migrations drawn as one shape (Proposition 3). |
| [`test_diagrams_parts3_4.py`](test_diagrams_parts3_4.py) | Parts 3 and 4: the diagrams drawn for the service graph, the controls and the fixes that add a party. |
| [`test_discipline.py`](test_discipline.py) | The rules that keep the experiment honest. |
| [`test_distributor.py`](test_distributor.py) | The distributor's write path, Cortex 1.0's semantics (April 2020) at Mimir 3.2.7's defaults. |
| [`test_distributor_ingest.py`](test_distributor_ingest.py) | The distributor's write path to the log, as Mimir 3.2.7's distributor and writer run it. |
| [`test_divided.py`](test_divided.py) | The bounded count of v6-SA (the M10 design note): bounded below by a fraction of the configured replicas, a drop applied only after it has held, a rise at once, and the configured replicas while the view has stopped updating; and a distributor refuses a membership it does not know. |
| [`test_divided_runs.py`](test_divided_runs.py) | A limit divided over a membership view, run in the simulation: distributors and partitions dividing a global limit by what their view counts, with and without v6-SA's bounded count. Simulation tests. |
| [`test_drivers.py`](test_drivers.py) | Drivers and condition monitors (modes design, Sections 1 and 3). |
| [`test_drivers_contract.py`](test_drivers_contract.py) | The driver registry depends on its world only through a seed and a change callback: setting a level reports the driver's name, and each driver's stream is fixed by the seed alone. |
| [`test_episodes.py`](test_episodes.py) | Episodes an independence test needs before FCI keeps a medium's parties joined (Part 3, T23). |
| [`test_figspec.py`](test_figspec.py) | Part 1's arity plane, built from the frozen T1 and T2 results. |
| [`test_figspec_part2.py`](test_figspec_part2.py) | The Part 2 charts read from sections T11 and T12: the copied lookback and decoupling converts. |
| [`test_findings.py`](test_findings.py) | The scenario tests' report: a moved or unfrozen value fails, every class prints what it measured once, and the frozen file names exactly the findings the scenarios record. |
| [`test_frontend.py`](test_frontend.py) | The query-frontend (Mimir 3.2.7 `pkg/frontend`): split by day, results cache, retries, scheduler workers. |
| [`test_hashseeds.py`](test_hashseeds.py) | The helper that runs a snippet once under each hash seed: each run has its own seed, so a snippet that prints a string's hash prints two different values, and a run that fails raises. |
| [`test_history.py`](test_history.py) | Each version that has mechanisms has its diagram. |
| [`test_ingester.py`](test_ingester.py) | The ingester's write path: in-memory heads, the write-ahead log and the push checks. |
| [`test_ingester_ingest.py`](test_ingester_ingest.py) | The ingester as a consumer of its partition, as Mimir 3.2.7 runs it under ingest storage. |
| [`test_inside.py`](test_inside.py) | Part 1's closed forms for the inside of a medium and the register's coverage of a drawing. |
| [`test_instruments.py`](test_instruments.py) | The instruments of Milestone 9: what configuration, two trace profiles and placement draw of a run, as drawings in Part 1's transcription format, so that Part 1's comparison scores them. |
| [`test_intervals.py`](test_intervals.py) | Part 2: exact binomial intervals for the census counts and a seeded bootstrap interval for Cohen's kappa. |
| [`test_isolability.py`](test_isolability.py) | Part 3: causes a rule on component symptoms cannot tell apart. A cause is a medium, reaching its parties, or a fault inside a component, reaching that component alone; causes with one reach form a class. |
| [`test_lookback.py`](test_lookback.py) | The copied lookback (Part 2, T11) and the heavy-query arms (Part 2, T12): the fixed facts of their set-ups, which the long runs in test_v6_scenarios measure. |
| [`test_m9_faults.py`](test_m9_faults.py) | The media faults of Milestone 9 (ruling M9-h): every fault names the medium it changes. |
| [`test_m9_faults_runs.py`](test_m9_faults_runs.py) | The media faults of Milestone 9 on simulated runs of Cairn v6: each changes the medium it names, seen from the medium's parties. Simulation tests. |
| [`test_media_bucket.py`](test_media_bucket.py) | The object store medium: S3 semantics as documented, over rt. |
| [`test_media_cache.py`](test_media_cache.py) | The cache medium: a memcached-like server and the sharding client Mimir's dskit library provides. |
| [`test_media_drivers.py`](test_media_drivers.py) | The bucket's drivers and its condition (modes design, Section 2, blocks bucket). |
| [`test_media_gossip.py`](test_media_gossip.py) | The gossip medium: hashicorp/memberlist with dskit's memberlist KV, at Mimir's defaults. |
| [`test_media_kv.py`](test_media_kv.py) | The key-value medium on a consensus store: a Consul-like server and dskit's Consul client. |
| [`test_media_log.py`](test_media_log.py) | The log medium: a Kafka-like broker with its producer and consumer, as Mimir 3.2.7 runs them. |
| [`test_media_metrics.py`](test_media_metrics.py) | What each medium exports about its inside, under the names its real exporter uses. |
| [`test_media_multikv.py`](test_media_multikv.py) | The multi KV client: one ring key held in two stores while a deployment moves from one to the other. |
| [`test_media_overrides.py`](test_media_overrides.py) | The runtime overrides: one file every process rereads, and the path a change takes to each of them. |
| [`test_media_partition_lifecycle.py`](test_media_partition_lifecycle.py) | The partition lifecycler and the partition ring watcher. |
| [`test_media_partition_ring.py`](test_media_partition_ring.py) | The partition ring: tokens, key lookup, shuffle shards with lookback, and the gossip merge. |
| [`test_media_ring.py`](test_media_ring.py) | The hash ring: dskit's ring descriptor, lifecycler and ring client, as Mimir 3.2.7 vendors them. |
| [`test_media_sync.py`](test_media_sync.py) | The waiting helpers the media share: a deadline on an event, a FIFO gate, Go's ticker, a broadcast. |
| [`test_mermaid.py`](test_mermaid.py) | A frozen Mermaid flowchart read into the transcription form track 1 uses. |
| [`test_mimir_compare.py`](test_mimir_compare.py) | A drawing against the realised incidence, per medium: drawn as a node, as edges, or not at all; what it loses. |
| [`test_mimir_incidence.py`](test_mimir_incidence.py) | Typed incidence of components on media: module closure AND enabling flag, identity from flags, and the arity incidence.compare.by_medium reads off it. |
| [`test_mimir_modules.py`](test_mimir_modules.py) | The module graph of Mimir's single binary: names, the static dependency map, the ruler's conditional dependencies. |
| [`test_mimir_workloads.py`](test_mimir_workloads.py) | Workloads of a rendered Mimir manifest: kind, name, replicas, target and flags; zones folded into components. |
| [`test_pins.py`](test_pins.py) | The pin check: every cited source location holds its token at the pinned tag, and a changed file is reported. |
| [`test_probe.py`](test_probe.py) | Part 3: Definition 9 on a single-server medium. A square-wave probe of amplitude u on a medium at utilization rho0: the steady-state rise in delay, the bias of the slope it implies, and seeded runs that measure precision and risk. |
| [`test_querier.py`](test_querier.py) | The querier in v1: recent data from the ingesters, older data from the bucket, merged. |
| [`test_querier_caches.py`](test_querier_caches.py) | The querier's metadata cache (v4): Mimir 3.2.7's `newBlocksStoreQueryableFinder` wraps the querier's bucket client in a caching bucket with the metadata configs only, under the same empty bucket ID the store-gateways use, so both read and write the same bucket-index entry. |
| [`test_querier_v2.py`](test_querier_v2.py) | The querier's v2 store path (Mimir 3.2.7 `pkg/querier` and the bucket-index loader): blocks from the tenant's bucket index, the store-gateways asked for each block, the consistency check, and the delays start refuses. |
| [`test_querier_worker.py`](test_querier_worker.py) | The querier as a worker of query-schedulers (Mimir 3.2.7 `pkg/querier/worker`). |
| [`test_quoted_findings.py`](test_quoted_findings.py) | Every number the series quotes from a scenario run, computed from `expected/findings.json` and found as written in the post's passage, its claims row and the design note; the post check skips without a blog beside the checkout. |
| [`test_rca.py`](test_rca.py) | Anomalies and the three rankers of Milestone 9 (T14), on hand-built spans and graphs. |
| [`test_rca_runs.py`](test_rca_runs.py) | The anomalies and rankers of Milestone 9 (T14) on simulated fault runs of Cairn v6, and their forked runs. Simulation tests. |
| [`test_real_faults.py`](test_real_faults.py) | Real-mode failure semantics pinned after the Milestone 1 review: framing, crashed nodes, failures of tasks components spawn, and identifiers that stay unique across processes. |
| [`test_record.py`](test_record.py) | Ground truth, spans and metrics: every RPC recorded, trace context carried across calls, and one hash that changes when anything about a run changes. |
| [`test_recording.py`](test_recording.py) | The long v6 runs keep only what their sections read: T11's lookback reads answers and acknowledgements, so its world keeps no spans, metrics or keys, and T12's heavy queries read spans and metrics from 600 s on the nodes' wall clocks, so its world keeps exactly those. |
| [`test_retries.py`](test_retries.py) | Part 4: nested retries. A request passes k hops, hop j making up to a_j attempts on the hop below and retrying only on failure; each attempt at the last hop fails independently with probability p. |
| [`test_rng.py`](test_rng.py) | Seeded randomness: one stream per (seed, node, name), stable across processes and hash seeds. |
| [`test_role_names.py`](test_role_names.py) | One helper lists a configuration's nodes of a role, sorted, for every version and experiment. |
| [`test_ruler.py`](test_ruler.py) | The ruler (v4), read from Mimir 3.2.7 `pkg/ruler` and the vendored Prometheus `rules/group.go`: where rule groups live and how they are cached, which ruler owns a group, when a ruler syncs, and how a group is evaluated on its own grid. |
| [`test_ruler_remote.py`](test_ruler_remote.py) | Ruler remote evaluation, as Mimir 3.2.7 runs it with a ruler query-frontend. |
| [`test_scheduler.py`](test_scheduler.py) | The query-scheduler (Mimir 3.2.7 `pkg/scheduler`, `pkg/queue`): one queue, per-tenant sub-queues under a query-component level, workers that pull, and the forwarding of each request to a querier worker. |
| [`test_score.py`](test_score.py) | Scoring a drawing against the truth by Part 1's Definition 4, and Mimir 3.2.7's register under the two trace profiles (ruling M9-f). |
| [`test_score_runs.py`](test_score_runs.py) | Scoring the drawings of a simulated Cairn v6 run against its truth. Simulation tests. |
| [`test_sim_clock.py`](test_sim_clock.py) | Two clocks per host (audit C1): the clock medium as production has it. |
| [`test_sim_cpu.py`](test_sim_cpu.py) | The CPU (audit B1): work costs processor time, so service slows as load rises. |
| [`test_sim_disk.py`](test_sim_disk.py) | The simulated disk and node crashes: POSIX-like durability, and a crash that runs no cleanup code. |
| [`test_sim_faults.py`](test_sim_faults.py) | Failure semantics of the simulation kernel, pinned after the Milestone 1 review. |
| [`test_sim_kernel.py`](test_sim_kernel.py) | The simulation kernel: virtual time, tasks in a deterministic order, cancellation and errors. |
| [`test_sim_memory.py`](test_sim_memory.py) | Memory, garbage collection and the OOM kill (audit B2), after the Go runtime's collector. |
| [`test_sim_net.py`](test_sim_net.py) | The simulated network: RPC with latency, timeouts, remote errors, JSON payloads, drops and partitions. |
| [`test_sim_schedule.py`](test_sim_schedule.py) | The simulator's public scheduling API: an action after a delay or at an absolute moment, each optionally cancelled by a liveness check, so model code outside the simulator never reaches its private members. |
| [`test_sim_storage.py`](test_sim_storage.py) | The disk device (audit D1): writes land in the page cache; fsync pays for the dirty bytes. |
| [`test_sim_transport.py`](test_sim_transport.py) | Two transports and the network interfaces (audit A1, A2, A4). |
| [`test_simulation_files.py`](test_simulation_files.py) | The split between proper and simulation tests, kept by file names: a file ending in _runs or _scenarios is listed whole in experiment.json, and any other file only by its named slow tests. |
| [`test_store_gateway.py`](test_store_gateway.py) | The store-gateway (Mimir 3.2.7 pkg/storegateway, dskit ring). |
| [`test_store_gateway_caches.py`](test_store_gateway_caches.py) | The store-gateway's three caches (v4), as Mimir 3.2.7 wires them (`bucket_stores.go:101-123`). |
| [`test_strong_reads.py`](test_strong_reads.py) | Strong reads through the query-frontend, and partitions in the querier, as Mimir 3.2.7 runs them. |
| [`test_supervisor.py`](test_supervisor.py) | Real mode's process manager: the library in model/cairn/supervisor.py starts every version whose nodes run on the real runtime and refuses the others by name, and its command line lives in realmode/supervise.py, outside model/, whose files are libraries. |
| [`test_truth_runs.py`](test_truth_runs.py) | The ground truth of v6's media: who touches which medium, from the calls the world records and from the tap the media modules write for what no call shows (ring keys held in memberlist, the runtime-config file). Simulation tests. |
| [`test_v1_config.py`](test_v1_config.py) | Cairn v1's configuration: every node with its role and parameters, and the workload; an unknown role or parameter is refused. |
| [`test_v1_runs.py`](test_v1_runs.py) | Cairn v1 deployed from its one configuration file, into simulation or as real processes. Simulation tests. |
| [`test_v1_scenarios.py`](test_v1_scenarios.py) | Cairn v1's acceptance scenarios: each states what its source says and what the model adds. |
| [`test_v2_config.py`](test_v2_config.py) | Cairn v2's configuration: v1's deployment plus one compactor and three store-gateways. Simulation only: real mode is built for v1 and v6. |
| [`test_v2_runs.py`](test_v2_runs.py) | Cairn v2 run in the simulation: the queriers answer old ranges through the store-gateways and the bucket index. Simulation tests. |
| [`test_v2_scenarios.py`](test_v2_scenarios.py) | Cairn v2's acceptance scenarios: each states what its source says and what the model adds. |
| [`test_v3_config.py`](test_v3_config.py) | Cairn v3's configuration: v2's deployment plus two query-frontends, two query-schedulers and three results-cache memcacheds, with readers querying the frontends. |
| [`test_v3_runs.py`](test_v3_runs.py) | Cairn v3 run in the simulation: queriers pull work from the schedulers and the frontends answer through the results cache. Simulation tests. |
| [`test_v3_metrics_runs.py`](test_v3_metrics_runs.py) | v3's metrics under Mimir 3.2.7's names, during a run of the v3 deployment. Simulation tests. |
| [`test_v3_scenarios.py`](test_v3_scenarios.py) | Cairn v3's acceptance scenarios: each states what its source says and what the model adds. |
| [`test_v4_config.py`](test_v4_config.py) | Cairn v4's configuration: v3's deployment plus Mimir's three block caches (chunks, index, metadata), two rulers with their own rules bucket, and each tenant's rule groups. |
| [`test_v4_runs.py`](test_v4_runs.py) | Cairn v4 run in the simulation: the deployment answers queries and the rulers record each tenant's rules. Simulation tests. |
| [`test_v4_scenarios.py`](test_v4_scenarios.py) | Cairn v4's acceptance scenarios: each states what its source says and what the model adds. |
| [`test_v5_config.py`](test_v5_config.py) | Cairn v5's configuration: v4's components on gossip, with one overrides file, global limits and shuffle sharding, at v5's topology. |
| [`test_v5_runs.py`](test_v5_runs.py) | Cairn v5 run in the simulation: assembly on gossip, the rollout, and Mimir's documented move of the rings from Consul to memberlist on a running deployment. Simulation tests. |
| [`test_v5_scenarios.py`](test_v5_scenarios.py) | Cairn v5's acceptance scenarios: each states what its source says and what the model adds. |
| [`test_v6_config.py`](test_v6_config.py) | Cairn v6's configuration: v5 with ingest storage, and the part of it real mode deploys. |
| [`test_v6_runs.py`](test_v6_runs.py) | Cairn v6 run: writes through the log, ingesters in three zones, strong reads and rules, in the simulation and in one start in real mode. Simulation tests. |
| [`test_v6_migration_runs.py`](test_v6_migration_runs.py) | Mimir's in-cluster migration to ingest storage, step by step on a running cluster, in simulation. Simulation tests. |
| [`test_v6_scenarios.py`](test_v6_scenarios.py) | Cairn v6's acceptance scenarios: each states its source and what the model adds. |
| [`test_v6_sections.py`](test_v6_sections.py) | Two of v6's acceptance scenarios, checked on the sections reproduce.py freezes. |
| [`test_window.py`](test_window.py) | Part 2: how long a simultaneous change of two parties keeps a failing configuration live, when every copy switches at an independent uniform moment of a period T (independent timers, as in Part 1's view skew). |
| [`test_workload.py`](test_workload.py) | The tenants' side: series identity and the writers that push them. |
| [`test_zoom.py`](test_zoom.py) | What a drawing of arrows can and cannot tell apart, and what a coarser drawing does to a medium. |
