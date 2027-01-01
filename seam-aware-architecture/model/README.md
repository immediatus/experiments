# model/

The libraries every section and test uses, standard library only. No module runs on its own:
[`../reproduce.py`](../reproduce.py), [`../tests/`](../tests/README.md) and [`../realmode/`](../realmode/README.md) call them.
`cairn/` is the specimen. Every component is written against one runtime interface, the `Runtime` protocol of
[`cairn/rt/api.py`](cairn/rt/api.py), and runs unchanged on the deterministic simulation of
[`cairn/rt/sim.py`](cairn/rt/sim.py) (with its host models in `clock.py`, `cpu.py`, `disk.py` and `net.py`) or on the
real runtime of [`cairn/rt/real.py`](cairn/rt/real.py). `incidence/` holds what the parts measure, of Mimir 3.2.7 from
the stored facts in [`../data/`](../data/README.md) and of Cairn from the calls a run records.

## Top level

| File | What it holds |
|---|---|
| [`datafiles.py`](datafiles.py) | Where the sections find the measured inputs: data/ beside the experiment, or the folder the environment variable SEAM_AWARE_ARCHITECTURE_DATA names, so that every section can be rerun on a freshly fetched copy without editing code. |

## `cairn/`: the specimen

| File | What it holds |
|---|---|
| [`cairn/__init__.py`](cairn/__init__.py) | Cairn: an original multi-tenant metrics backend, the specimen of the seam-aware architecture series. |
| [`cairn/blockfmt.py`](cairn/blockfmt.py) | A block's index and chunks objects, laid out so that range reads return bytes that parse. |
| [`cairn/series.py`](cairn/series.py) | Series identity and the write protocol shared by writers, distributors and ingesters. |
| [`cairn/supervisor.py`](cairn/supervisor.py) | Real mode: one OS process per node of a version's configuration, on loopback ports. |
| [`cairn/workload.py`](cairn/workload.py) | The tenants and their writers. |

## `cairn/rt/`: the runtime interface and its two runtimes

| File | What it holds |
|---|---|
| [`cairn/rt/__init__.py`](cairn/rt/__init__.py) | The runtime interface and its two implementations. |
| [`cairn/rt/api.py`](cairn/rt/api.py) | The interface every Cairn component is written against, shared by both runtimes. |
| [`cairn/rt/clock.py`](cairn/rt/clock.py) | A host's clocks in the simulation: the oscillator and the time daemon that disciplines its wall clock. |
| [`cairn/rt/cpu.py`](cairn/rt/cpu.py) | A host's CPU in the simulation: processor time shared by every job on the host, and the garbage collector's work. |
| [`cairn/rt/disk.py`](cairn/rt/disk.py) | A node's simulated local disk, durable across restarts: what fsync promises under POSIX, or with a clock what Linux's writeback on ext4 does, and what a crash keeps of each. |
| [`cairn/rt/drivers.py`](cairn/rt/drivers.py) | Drivers: the stochastic processes that move a medium's inside in production (modes design, Section 1). |
| [`cairn/rt/net.py`](cairn/rt/net.py) | The simulated network's conditions: propagation, packet loss, reachability, interface bandwidth, the transports' constants, and the JSON encoding every message crosses. World carries the messages (World._stream, World._datagram). |
| [`cairn/rt/real.py`](cairn/rt/real.py) | The real runtime: asyncio, TCP and files. |
| [`cairn/rt/record.py`](cairn/rt/record.py) | What a run did, kept by the world and never by a node. |
| [`cairn/rt/sim.py`](cairn/rt/sim.py) | The deterministic simulation runtime. |

## `cairn/media/`: the shared media

| File | What it holds |
|---|---|
| [`cairn/media/__init__.py`](cairn/media/__init__.py) | The shared media every Cairn version uses, each a component over rt. |
| [`cairn/media/adaptive.py`](cairn/media/adaptive.py) | Envoy's adaptive concurrency limit (the gradient controller), as a client-side limit on one copy's requests. |
| [`cairn/media/bucket.py`](cairn/media/bucket.py) | The object store: one bucket, S3 semantics as Amazon documents them, as a component over rt. |
| [`cairn/media/bucketcache.py`](cairn/media/bucketcache.py) | The caching bucket: Mimir 3.2.7's `pkg/storage/tsdb/bucketcache`, an object-store client that looks operations up in memcached first. |
| [`cairn/media/cache.py`](cairn/media/cache.py) | The cache medium: memcached servers and the sharding client Mimir uses, as components over rt. |
| [`cairn/media/gossip.py`](cairn/media/gossip.py) | The key-value medium on gossip: hashicorp/memberlist with dskit's memberlist KV, as Mimir runs it. |
| [`cairn/media/kv.py`](cairn/media/kv.py) | The key-value medium on a consensus store: a Consul-like server and dskit's Consul client, over rt. |
| [`cairn/media/log.py`](cairn/media/log.py) | The log medium: a Kafka-like broker, and the producer and consumer as Mimir 3.2.7 configures franz-go. |
| [`cairn/media/multikv.py`](cairn/media/multikv.py) | dskit's `multi` KV client: one ring key held in two stores while a deployment moves from one to the other. |
| [`cairn/media/overrides.py`](cairn/media/overrides.py) | The runtime overrides: one document every process of the deployment rereads while it runs. |
| [`cairn/media/partition_ring.py`](cairn/media/partition_ring.py) | The partition ring: dskit's partition ring descriptor, its reads and its gossip merge, as Mimir 3.2.7 vendors them. |
| [`cairn/media/ring.py`](cairn/media/ring.py) | The hash ring: dskit's ring descriptor, basic lifecycler and ring client, as Mimir 3.2.7 vendors them. |
| [`cairn/media/sync.py`](cairn/media/sync.py) | Waiting helpers the media share, built on rt.event and rt.sleep only. |

## `cairn/components/`: the parties

| File | What it holds |
|---|---|
| [`cairn/components/__init__.py`](cairn/components/__init__.py) | Cairn's components: the parties the version history adds, each written over `rt`. |
| [`cairn/components/compactor.py`](cairn/components/compactor.py) | The compactor: Mimir 3.2.7's multitenant compactor with merge-only jobs (-compactor.split-and-merge-shards 0) and one instance, so it owns every tenant (Cortex 1.x without -compactor.sharding-enabled). |
| [`cairn/components/distributor.py`](cairn/components/distributor.py) | Cairn's distributor: validate, rate limit, and replicate each series to its ring owners. |
| [`cairn/components/frontend.py`](cairn/components/frontend.py) | The query-frontend, as Mimir 3.2.7 builds it (`pkg/frontend/querymiddleware`, `pkg/frontend/v2`). |
| [`cairn/components/indexcache.py`](cairn/components/indexcache.py) | The store-gateway's index cache: Mimir 3.2.7's `pkg/storage/tsdb/indexcache` on its memcached backend. |
| [`cairn/components/ingester.py`](cairn/components/ingester.py) | The ingester: one TSDB per tenant, an in-memory head behind a write-ahead log. |
| [`cairn/components/querier.py`](cairn/components/querier.py) | Cairn's querier in v1, and the Reader that sends it queries. |
| [`cairn/components/ruler.py`](cairn/components/ruler.py) | The ruler (v4): Mimir 3.2.7's `pkg/ruler` with internal evaluation, and the vendored Prometheus `rules` group loop. |
| [`cairn/components/scheduler.py`](cairn/components/scheduler.py) | The query-scheduler: one in-memory queue that query-frontends write and querier workers pull from. |
| [`cairn/components/store_gateway.py`](cairn/components/store_gateway.py) | The store-gateway: Mimir 3.2.7's pkg/storegateway, with its ring on the consensus store and no dynamic replication. |

## `cairn/versions/`: one assembly per version

| File | What it holds |
|---|---|
| [`cairn/versions/__init__.py`](cairn/versions/__init__.py) | Cairn's versions: one configuration file and one assembly per version. |
| [`cairn/versions/v1.py`](cairn/versions/v1.py) | Cairn v1: the assembly of one configuration file, in either runtime. |
| [`cairn/versions/v2.py`](cairn/versions/v2.py) | Cairn v2: v1 plus a compactor and store-gateways (spec Section 4, row v2), in simulation. |
| [`cairn/versions/v3.py`](cairn/versions/v3.py) | Cairn v3: v2 plus a query-frontend, a query-scheduler and a results cache (spec Section 4, row v3), in simulation. |
| [`cairn/versions/v4.py`](cairn/versions/v4.py) | Cairn v4: v3 plus Mimir 3.2.7's three block caches and the ruler (spec Section 4, row v4), in simulation. |
| [`cairn/versions/v5.py`](cairn/versions/v5.py) | Cairn v5: v4 at Mimir's shipped shape for shared control (spec Section 4, row v5), in simulation. |
| [`cairn/versions/v6.py`](cairn/versions/v6.py) | Cairn v6: v5 with ingest storage (spec Section 4, row v6), in simulation; and Mimir's in-cluster migration to it. |
| [`cairn/versions/v1.json`](cairn/versions/v1.json) | Cairn v1's configuration file: its seed, its media, its tenants and its nodes by name and role, which `v1.py` assembles. |
| [`cairn/versions/v2.json`](cairn/versions/v2.json) | Cairn v2's configuration file: its seed, its media, its tenants and its nodes by name and role, which `v2.py` assembles. |
| [`cairn/versions/v3.json`](cairn/versions/v3.json) | Cairn v3's configuration file: its seed, its media, its tenants and its nodes by name and role, which `v3.py` assembles. |
| [`cairn/versions/v4.json`](cairn/versions/v4.json) | Cairn v4's configuration file: its seed, its media, its tenants and its nodes by name and role, which `v4.py` assembles. |
| [`cairn/versions/v5.json`](cairn/versions/v5.json) | Cairn v5's configuration file: its seed, its media, its tenants and its nodes by name and role, which `v5.py` assembles. |
| [`cairn/versions/v6.json`](cairn/versions/v6.json) | Cairn v6's configuration file: its seed, its media, its tenants and its nodes by name and role, which `v6.py` assembles. |

## `cairn/scenario/`: what the simulation drives and watches

| File | What it holds |
|---|---|
| [`cairn/scenario/__init__.py`](cairn/scenario/__init__.py) | The scenario side: what the simulation drives and watches. Never imported by components or instruments. |
| [`cairn/scenario/faults.py`](cairn/scenario/faults.py) | Faults inside v6's shared media (ruling M9-h of the M9 design note), one per medium kind, and one inside a component. |
| [`cairn/scenario/media.py`](cairn/scenario/media.py) | Drivers and conditions of the shared media (modes design, Section 2). |

## `incidence/`: the measurements

| File | What it holds |
|---|---|
| [`incidence/__init__.py`](incidence/__init__.py) | The measurements every part makes: the typed incidence of components on media, the drawings set against it, and the closed forms and scenarios of Parts 1 to 4. |
| [`incidence/cairn.py`](incidence/cairn.py) | Cairn's realised incidence, measured from a run. |
| [`incidence/cells.py`](incidence/cells.py) | Part 4: Definition 12's splitting frontier, exactly. |
| [`incidence/changelog.py`](incidence/changelog.py) | Mimir's CHANGELOG as data for the census of default changes (Part 2). |
| [`incidence/commons.py`](incidence/commons.py) | Part 4: who sets the load on a shared queue, the copies one by one, the component as a pool, or the queue's owner. |
| [`incidence/compare.py`](incidence/compare.py) | Set a drawing against the realised incidence, medium by medium. |
| [`incidence/decoupling.py`](incidence/decoupling.py) | The heavy-query arms of Part 2 (T12): v5 and v6 in the shape of v5's write load, 32 tenants writing while extra readers ask one tenant spanning every ingester for its last hour every second. |
| [`incidence/divided.py`](incidence/divided.py) | Proposition 8's scenario: a limit divided over a membership view, when the view splits (the M10 design note). |
| [`incidence/episodes.py`](incidence/episodes.py) | How many episodes an independence test needs before FCI keeps two parties of a medium joined (Part 3, T23). |
| [`incidence/incidence.py`](incidence/incidence.py) | Typed incidence of logical components on media, from three stored inputs. |
| [`incidence/inside.py`](incidence/inside.py) | Closed forms for the inside of one medium, and the share of a seam's parties a drawing shows (Part 1). |
| [`incidence/instruments.py`](incidence/instruments.py) | What each instrument draws of a run (Milestone 9), as a drawing in Part 1's transcription format: nodes that are a component or a medium, and edges between node ids, an edge that stands for a medium saying so. |
| [`incidence/intervals.py`](incidence/intervals.py) | Part 2: how sure the census is. |
| [`incidence/isolability.py`](incidence/isolability.py) | Part 3: which causes a rule on component symptoms can tell apart. |
| [`incidence/lookback.py`](incidence/lookback.py) | The copied lookback of Part 2 (T11): one partition of v6 set INACTIVE an hour into a run, and a querier asked every hour from 10 to 26 hours later for the hour before, one arm per group of the settings the condition spans. |
| [`incidence/mermaid.py`](incidence/mermaid.py) | Read a frozen Mermaid flowchart into the transcription form of track 1 (incidence.compare). |
| [`incidence/mimir.py`](incidence/mimir.py) | Mimir 3.2.7's realised incidence and its drawings, from the four stored files. |
| [`incidence/modules.py`](incidence/modules.py) | The module graph of Mimir's single binary, read from the source of `pkg/mimir/modules.go`. |
| [`incidence/probe.py`](incidence/probe.py) | Part 3: Definition 9 on a single-server medium. |
| [`incidence/rca.py`](incidence/rca.py) | Blame under media faults (Milestone 9, T14): the anomaly a dashboard shows of each component, and three rankers. |
| [`incidence/retries.py`](incidence/retries.py) | Part 4: nested retries. |
| [`incidence/score.py`](incidence/score.py) | Scoring instruments against the truth (Milestone 9, T13). |
| [`incidence/truth.py`](incidence/truth.py) | The ground truth of a run's media, for scoring the instruments (Milestone 9). |
| [`incidence/window.py`](incidence/window.py) | Part 2: the window of a simultaneous change of two parties a and b of one medium. |
| [`incidence/workloads.py`](incidence/workloads.py) | Workloads of a Mimir manifest as rendered by its jsonnet, and the components they run. |
| [`incidence/zoom.py`](incidence/zoom.py) | What a drawing of arrows can and cannot tell apart, and what a coarser drawing does to a medium. |
