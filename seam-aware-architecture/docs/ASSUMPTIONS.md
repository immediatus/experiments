# Assumptions of Part 1 (what an arrow carries)

Each row: what the model assumes, where the input comes from, and what changes if it is wrong.
Propositions 1 and 2, the regions of the arity plane, the movement of a medium under a coarser drawing and the
trap condition hold for any incidence and need no data; the rows below concern the measurements and the checks.

| Assumption | Source or status | If it is wrong |
|---|---|---|
| A component is a deployment: one target started with one set of flags, scaled and configured on its own (T1, T3) | Model choice; the count is repeated with each target as one component (T3, grain targets) | Counted by target, the split moves by one seam and keeps its shape |
| Media are counted at the grain components address them: each bucket, the Kafka topic with its consumer-group offsets, each ring, the gossip cluster, each memcached cluster, the runtime overrides, each scheduler queue, the high-availability key (T1) | Model choice, stated in the post | A finer grain (one medium per ring key or per partition) adds media and raises instance arities; a coarser one merges them |
| Mimir's incidence is release 3.2.7 in the deployment its test suite renders for the final step of the migration to ingest storage, with that deployment's copies (T1, T3, T4) | Measured: released source, module graph and rendered manifests, pinned in `data/` | A production cell has more copies, and the instance arities scale with them; the logical arities do not depend on them |
| An incidence counts only where the module that would touch a medium is loaded and the flag that enables the touch is present (T1) | Model choice; each dropped incidence is printed with its missing flag | A deployment that sets the missing flags adds the dropped incidences and closes the two findings of T1 |
| The orphaned querier limit and the frontends' empty partition ring hold for the measured deployment's flags (T1) | Measured from source, not from a run | A deployment that hands its schedulers the runtime file closes the first; one that joins its frontends to the gossip cluster closes the second; F7 tests the second on a run |
| The delays in the register excerpt are the release's defaults | Documented defaults of release 3.2.7 | A deployment can change each delay; the entries' fields stay the same |
| The middle coarser grain is the read-write grouping of release 2.17.0, applied as a drawing of the 3.2.7 deployment (T3) | Measured: the module graph of release 2.17.0 | Running that mode would merge processes and change the copies, which is not measured |
| Cairn's incidence is read from the calls of one run per version: a get or list is a read; a put, set, compare-and-swap or delete is a write; control is not visible in calls (T2) | Model choice; Cairn is an original system of the same family | A different workload exercises different touches; the scheduler's control of its own queue is missing from the run's count, as the post states |
| Cairn runs for 28 simulated hours with one of two dashboards shifted 13 hours into the past (T2) | Model choice: long enough for the compactor's first deletions | Without the shift the queriers and store-gateways read the bucket far less; the counts of 105 and 747 reads belong to this workload |
| The trap queue has one server, service times averaging one unit, first attempts at random moments, a client timeout of ten units, up to a fixed number of attempts, and abandoned attempts that are still served (T5, T8) | Model choice | A server that drops abandoned attempts does no wasted work and the trap needs more load; a refused request, as in Mimir's scheduler bound, is a different regime |
| The view window assumes copies that reread on timers of one period with independent phases (T6) | Model choice; Mimir's default reload period of 10 s | Coordinated timers shorten the window; delays beyond the timers lengthen it; F6 tests both |
| The stamped moment assumes copies that act when their clocks show it, receive the change within the lead, and have clock errors spread evenly over 10 ms (T6) | Model choice; wider than the few milliseconds chrony documents over the Internet | Wider clock errors widen the window in proportion; a copy that receives the change after the lead switches late |
| Shuffle shards are uniform draws of s of q instances (T7) | Model choice | Mimir picks shards through a ring and, with zones, from each zone in turn, which shifts the smallest probabilities a little |
| The bulkhead serves a queue per tenant in turn, with service counted in requests (T8) | Model choice | Service weighted by request cost changes each tenant's guaranteed share |
| The order seam has two copies and one clean-up, five steps in all (T9) | Model choice from AWS's public summary of the October 2025 DynamoDB disruption | More copies or more clean-ups add interleavings that T9 does not enumerate |
| The applied plan and the plans the clean-up deletes are one medium, and Route53 is its reader | Inference from AWS's public summary, stated in the post as the post's own reading | The reading of the incident changes; the enumeration of T9 does not |

# Assumptions of Part 2 (the third configuration)

Each row: what the model assumes, where the input comes from, and what changes if it is wrong.
Definitions 5 and 6 and Proposition 3 hold for any medium whose condition can be written over the values of its
parties, and Proposition 4 under the switching law its first row states; the rows below concern the census, the
migrations and the runs.

| Assumption | Source or status | If it is wrong |
|---|---|---|
| The census population is the top-level `[CHANGE]` entries of releases 2.0.0 to 3.2.7, in the sections for the binary and the jsonnet, whose text mentions a default (T10) | Model choice; tools, the mixin, the documentation and test programs are left out | Entries in other sections or without the word add changes of the same kinds; the share that states a condition is measured only over this population |
| Each entry's medium, effect and stated condition are read by hand, and a flag-prefix rule reads the media a second time (T10) | Model choice; the agreement of the two readings is printed | A different reader may place some entries differently; the prefix rule cannot read per-tenant limits, which the caller passes |
| A copy switches when its process restarts, and copies restart at different moments (Definition 6, Proposition 3) | Model choice; how rolling updates and staggered rereads behave | A system that switches every copy at one stamped moment shortens the mixed window to the clock spread, as Part 1's stamped moment showed |
| The three migrations are checked against Mimir's published procedures as written, without running them | Documented procedures of release 3.2.x | An operator who adds waits or steps the procedure lacks closes the window the post finds |
| The copied lookback runs v6 in the small topology at real time constants, one seed per arm, with a querier asking every hour for one audited hour (T11) | Model choice; the settings and their defaults come from release 3.2.7 | More seeds change which hour a sample is first missed by minutes at most, since the windows come from the settings |
| The heavy reads are extra readers asking for the last hour of one tenant whose series span every ingester, at 0, 32 and 64 readers, measured from 600 s to 900 s over five seeds (T12) | Model choice; v5's write load and CPU costs per sample are Estimates | Other costs per sample move the levels; the direction, writers slowed in v5 and strong reads in v6, follows from where the reads queue |
| Every copy of both parties switches at an independent moment, uniform over one period T, and data in the medium lives for a fixed time (Proposition 4, T18) | Model choice; the law of independent timers, as in Part 1's view skew | A rollout that restarts copies in a fixed order or batches narrows the spread; correlated restarts shorten the window, and a lifetime that varies needs its distribution in place of l |
| The census entries are independent draws of the builders' practice, so binomial and Poisson intervals apply (T20) | Model choice | Entries written together in one release are correlated; the intervals are then too narrow, and the variance over mean of 1.56 shows some bunching |

# Assumptions of Part 3 (a latent common cause)

Each row: what the model assumes, where the input comes from, and what changes if it is wrong.
Definition 7, Proposition 5, Definition 8, Proposition 6 and Definition 9 hold for any medium and any set of
observed symptoms; the rows below concern the instruments, the faults, the rankers and the worked probe.

| Assumption | Source or status | If it is wrong |
|---|---|---|
| The instruments read only what a production system exports: spans, the deployment configuration and the placement of processes on hosts (T13) | Model choice, ruling M9-b of the [M9 design note](m9-design-note.md); a test runs each instrument with the calls and the tap emptied | An instrument that also reads logs or metrics of a medium's client draws more of the register |
| Mimir's trace profile keeps client and server spans between components and Kafka producer and consumer spans, and drops bucket, Consul, memberlist, overrides and memcached spans (T13) | Read from Mimir 3.2.7's source, ruling M9-c | A release that adds spans for a medium adds it to the service graph; F15 tests the profile on a running deployment |
| The eBPF profile sees calls over HTTP/S, gRPC, Kafka and Memcached and not memberlist or file rereads (T13) | The protocol list of OpenTelemetry eBPF Instrumentation 1.x, ruling M9-d | A later version that parses memberlist adds the gossip cluster; F16 tests the list |
| Mimir's half of T13 applies the two profiles to T1's measured incidence, medium by medium, with no deployment running | Model choice, ruling M9-f | A running deployment with sampled traces draws at most what the computed profile draws |
| Every span is kept (T13, T14) | Model choice | Sampling removes edges and nodes; the coverage printed is an upper bound for a sampled system |
| One fault per medium kind of v6 and one inside a component, at hour 14 in steady state, five seeds each, each level an Estimate (T14) | Model choice, rulings M9-h and M9-l | Other levels change how many seeds detect a fault, and a fault before the store path is reached leaves the bucket unseen |
| A component's anomaly is the larger z-score of the 99th-percentile duration and the failed count of the spans it serves and sends, in 10-second windows, against the 10 minutes before the fault (T14) | Model choice, ruling M9-g: what a RED dashboard holds | Other anomaly measures can rank parties differently; the register's rule uses the same measure, so the comparison stands |
| The node rankers are a random walk on the trace graph toward the components the anomalous ones call (restart 0.15) and a ranking by magnitude (T14) | The MonitorRank and MicroRank family, ruling M9-i | Rankers that use logs or causal discovery can pick other parties; F18 asks for the implementations Fang and nine coauthors' re-evaluation releases |
| A cause's reach is read from the realised incidence: a medium reaches its parties and a component itself; calls between components add no reach (T17) | Model choice; Proposition 6 leaves the effect of calls open | Calls that carry a fault's effect to the callers change some reaches and can split a class; the count of classes is then a lower bound |
| The probed medium is an M/M/1 queue with service rate 1, its condition a cap of 10 on mean delay, and the probe a square wave of period 400 (T21) | Model choice; the steady-state bias formula holds for any probe long enough to settle | Other service laws change the noise and the levels; the bias formula and the turn before the knee need only a delay that rises without bound at saturation |
| Each anomaly is a linear sum of independent standard normal drivers: the medium's state with share s, the party's measured load with share 0.3 and its own noise; an episode draws the medium's state afresh (T23) | Model choice; the case the Fisher z test is built for, as Kalisch and Bühlmann state it | Nonlinear effects or heavy-tailed noise need another test, and the counts are not claimed for it; episodes that repeat one state of the medium add less than one episode each |

# Assumptions of Part 4 (every control is a party)

Each row: what the model assumes, where the input comes from, and what changes if it is wrong.
Definitions 10 to 12 and Propositions 7 to 9 hold for any medium with a service rate, any membership view and any
chain of retries; the rows below concern the query path, the split and the worked figures.

| Assumption | Source or status | If it is wrong |
|---|---|---|
| The adaptive limit is Envoy's, coded to the values of its source: buffer 25%, median round trip, jitter 15%, ceiling 1000, floor 3 (T15) | Envoy's source as read on 2026-12-25, ruling M10-b of the [M10 design note](m10-design-note.md) | Other gradient limits move the levels; Proposition 7's bound needs only a floor per copy and a target above the round trip alone |
| The query path is one scheduler with 16 workers at a mean of 0.2 s a job, offered 1.5 times its capacity, the same offered load at every k (T15) | Model choice, ruling M10-e | A lighter overload leaves the limits below their floors less often; at or below capacity no policy queues for long |
| The pooled limit needs no coordinator: each copy holds an exact share of the pool's limit (T15) | Model choice, ruling M10-c; the best case for pooling | A changing membership view, as Proposition 8 measures on the distributors, can only widen the pool's error |
| The owner's cap counts a tenant's queued and in-flight queries and refuses the rest with 429 and no retry (T15) | Model choice, ruling M10-d | Retries of refused queries add load that the cap must hold back |
| The split cuts one of three distributors from the gossip cluster for 20 minutes while clients and ingesters still reach it, with a tenant offering about twice its rate of 26 samples/s (T16) | Model choice, ruling M10-f; v6's distributors carry no zone | A zone cut that splits several distributors changes each side's count, and Proposition 8 gives the admitted rate for any split |
| A member evicted by a cut stays out until a restart or a rejoin when the rejoin interval is zero (T16) | Mimir issue #16254 and the dskit default | A release that turns rejoin on by default ends the over-admission at the heal; F23 tests it |
| The connection limit, the failover and the webhook throttle of GitHub's March 2022 outages are each a party of the shared database, with a sensing path through it and an action on it | Inference from GitHub's public report, stated in the post as the post's own reading | The reading of the incident changes; Definition 10, the propositions and T15 and T16 do not |
| Each cell is an M/M/n queue staffed to one target probability of waiting, the split even, arrivals independent across cells (T19) | Model choice; the square-root rule is Halfin and Whitt's heavy-traffic limit | Correlated peaks across cells lower the price of splitting; mixed work raises it, and the lognormal runs show the waits growing in small cells |
| Each attempt at the last hop fails independently with one probability, and every hop retries only on failure, with no backoff in the count (T22) | Model choice; the closed form of Proposition 9 needs only independence | Failures that rise with load make p depend on the attempts, which is the feedback the post describes; the budget bound holds for any failure law |
