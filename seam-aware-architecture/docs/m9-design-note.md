# Milestone 9: instruments, scorer and media faults, design note

Milestone 9 adds no Cairn version. On Cairn v6 it measures what a running system's telemetry recovers of its media, and where root-cause ranking puts the blame for a fault inside a medium. It supplies the Estimates of Part 3 (*A Latent Common Cause*), sections T13 and T14.

## Requirement

Part 3 asks two questions of the register:

- How much of the register does each instrument a production system already runs draw, measured by the coverage of Part 1's Definition 4?
- When a fault sits inside a medium, which component do the usual rankings blame, and does the register's own rule on symptoms name the medium?

## Change

Every change leaves v6's runs byte-identical: the tap stays out of the run digest, and the faults are scheduled by the simulation, never by a component's code.

- **A ground-truth tap.** Every medium client records each touch (process, medium, role) beside the recorded calls. The truth of T13 and T14 is built from the calls and the tap.
- **Instruments** ([`model/incidence/instruments.py`](../model/incidence/instruments.py)) read only what a production system exports: spans, the deployment configuration and the placement of processes on hosts. Each returns a drawing in Part 1's transcription format, which Part 1's comparison scores against the truth.
- **A scorer** ([`model/incidence/score.py`](../model/incidence/score.py)) gives the coverage of Definition 4 and a row per medium (found, parties, copies, roles) for each instrument and for their union.
- **Media faults** ([`model/cairn/scenario/faults.py`](../model/cairn/scenario/faults.py)), one per medium kind of v6 and one inside a component, as listed under M9-h.
- **Rankers and anomalies** ([`model/incidence/rca.py`](../model/incidence/rca.py)): a random walk on the trace graph, a ranking by anomaly magnitude, and the register's rule.

## Rulings

- **M9-a. The tap stays out of the digest.** The touches are kept beside the recorded keys, so no run's hash changes and every expected section stays byte-identical.
- **M9-b. Instruments never read the recorded calls or the tap.** They read spans, metrics, the deployment configuration and the placement. A test runs each instrument on a recorder whose calls and touches are emptied.
- **M9-c. Mimir's trace profile follows its source.** Read from release 3.2.7 and the versions of dskit, objstore and franz-go's Kafka tracing plugin its module file names. Kept: client and server spans between components, paired into edges, and Kafka producer and consumer spans as an edge from each producing component to each consuming one, standing for the topic. Not drawn: the bucket (its spans are internal), the caches, memberlist and the runtime overrides file, which have no spans.
- **M9-d. The eBPF profile follows the protocol list of OpenTelemetry eBPF Instrumentation 1.x.** Calls over HTTP/S, gRPC, Kafka and Memcached are seen, with the server's address as the peer, so a bucket server, a cache cluster and the brokers become nodes joined to their callers. Memberlist's transport and file rereads are not on the list.
- **M9-e. Placement** reads the host map: two processes on one host share its CPU, and the instrument returns a node for each host that runs two or more processes, joined to their components.
- **M9-f. Mimir's half of T13 is computed.** Part 1's measured incidence of Mimir 3.2.7 (T1), with the two trace profiles' rules applied medium by medium, gives each profile's coverage of Mimir's 21 seams. No Mimir deployment runs here.
- **M9-g. Anomalies are what a RED dashboard holds.** Per component, in 10-second windows, the 99th-percentile duration and the count of failed spans among the spans its processes serve and send, each as a z-score against the 10 minutes before the fault, with the spread floored so that a quiet baseline does not turn noise into anomaly. A component's anomaly is the larger of the two after the fault, its loudest window as a dashboard shows it, 0 when neither rises or it had no span in the baseline. The known limit: a component seen only in periodic jobs, the compactor (a 15-minute cleaner, hourly compaction), may have no span in 10 minutes, and then scores 0 whatever its medium does.
  - *Tried 2026-12-26 after a review of T14, and withdrawn.* Three changes were built, tested and run on the full T14 (five seeds, every fault). (1) A baseline of the hour before the fault, to hold every periodic job: the quiet control crossed the threshold in 3 of 5 seeds (z 4.3, 4.2, 15.8), against 0 of 5 with 10 minutes. Hour 13 to 14 is not stationary: the store-gateways begin serving data older than `query_store_after` (12 h) around then, and the compaction that falls inside the fault window can be heavier than the one in the hour before. (2) A three-window persistence rule, to keep one slow window of a periodic job from counting: with the hour baseline it removed the detections of the slow bucket (5 seeds to 1), the cut-off cache (5 to 0) and the fault inside a component (5 to 0), because those faults show on a dashboard as a burst. (3) A fall in the request count as a third signal: scored by its loudest window, it would cross the threshold on counting noise about once a run across the 660 component windows scored (an Estimate, for Gaussian noise: 0.13% a window). The 10-minute method's quiet control, the measure every change was judged by, peaked at 2.5 against 3 in every seed.
- **M9-h. One fault per medium kind of v6, and one inside a component.** Bucket: every request takes 0.4 s, twenty times the production median first-byte latency. Cache: every node of the metadata cache unreachable. Overrides: the busiest tenant's ingestion rate and burst cut to a tenth. Gossip: memberlist traffic between zone c and every other process dropped. Log: two of three brokers unreachable. CPU: one ingester's host given one core, shared with nine busy loops. Each lasts 10 minutes, the log's 5. Every level is an Estimate.
- **M9-i. Rankers.** Random walk, as in the MonitorRank and MicroRank family: a walker on the trace graph moves from a component to the ones it calls in proportion to their anomaly, back to its callers at a tenth of theirs, stays in proportion to how far its own anomaly exceeds its callees', and restarts with probability 0.15 in proportion to anomaly; components rank by the stationary share. Magnitude: components by anomaly. Register rule: media by the mean anomaly of their parties, ties broken by the number of parties above a z-score of 3. A node ranker names the medium's party when its first pick is a party, and the register rule names the medium when its first pick is the faulty one.
- **M9-j. The prediction under test.** Blame from node rankers concentrates on the parties that touch the most media. The score is the share of first picks that go to the party of the faulty medium with the most media.
- **M9-k. A node for the process that hosts a queue counts as the queue's node,** as Part 1 counted the scheduler's box in Cairn's diagrams.
- **M9-l. Faults in steady state.** A fault at minute 20 left the bucket unseen, because no block was yet older than `query_store_after` (12 h) and no query reached a store-gateway. The faults move to hour 14, with T13's configuration so that queries reach the store-gateways. Each seed runs 14 hours once as a base, and each fault runs in a child forked from it.

## Not modelled

- A running Mimir deployment: Mimir's half of T13 is computed from its measured incidence (M9-f).
- Sampling of traces: every span is kept, so each trace profile draws at least as much as a sampled one would.
- Faults with more than one medium at once, and faults that grow slowly.
