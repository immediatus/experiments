# Part 3: A Latent Common Cause

Companion to [A Latent Common Cause](https://e-mindset.space/blog/seam-aware-architecture-part3-a-latent-common-cause/).
The post states the argument; this page shows where each number comes from and how to change the inputs.
Layer tags follow the series: **Bound** (proof or source), **Fit** (reading or approximation), **Estimate**
(simulation), **Measured** (read from real data or released source).

## The question

How much of the seam register do the instruments a running system already has recover, and when a fault sits
inside a medium, where do rankings built on those instruments put the blame?

## The belief

Telemetry shows the system as it runs. Traces join every call to its caller, so a fault inside a shared medium
shows up in the components that touch it, and a ranking of anomalous components leads to the cause.

## The mechanism, as the code runs it

Two tracks, both on Tally v6 in a small deployment, with the design and its rulings in the
[M9 design note](m9-design-note.md). The instruments ([`model/incidence/instruments.py`](../model/incidence/instruments.py))
read only what a production system exports, spans, the deployment configuration and the placement of processes,
and each returns a drawing that [`model/incidence/score.py`](../model/incidence/score.py) scores against the
register built from the recorded calls and a tap on every medium client. Mimir's half applies the same profiles
to the measured incidence of T1 (T13). The faults ([`model/tally/scenario/faults.py`](../model/tally/scenario/faults.py))
are injected one per medium kind at hour 14, forked from one base run per seed, and
[`model/incidence/rca.py`](../model/incidence/rca.py) ranks the components and the media by the anomalies a
RED dashboard holds (T14).

## The laws

- **Fit. Definition 7.** A component's anomaly has three kinds of cause: its own measured load, the state of
  every medium it touches and the anomalies of the components it calls. No medium's state is measured.
- **Bound. Proposition 4.** Two parties of an unmeasured medium that do not call each other stay joined in what
  causal discovery returns, marked as sharing a cause outside the data, so the medium comes back as a group of its
  parties and never by its name.
- **Fit. Definition 8.** The probe region: what a probe of each size can teach about a medium against the chance
  that it pushes the medium past its knee, and the sizes that no other size beats on both.

## The instruments

- **Measured. Mimir's spans.** Read from release 3.2.7 and the libraries its module file names, Mimir's trace
  profile draws the query-schedulers' queues and the topic as an edge from writers to readers, and no node for a
  bucket, a cache, a ring, the gossip cluster or the runtime overrides (T13, F15).
- **Estimate. Tally's register.** v6's register holds 17 media, 16 of them seams with 50 parties. The span profile
  joins 4 of the 50 to a node, the eBPF profile 18, the run-time instruments together the same 18, and the
  configuration all 50 (T13).
- **Estimate. The ceiling.** The 32 parties no run-time instrument joins belong to the overrides, the gossip
  cluster and the rings it carries, which no network call reaches (T13).

## The faults

- **Estimate. Detection.** The quiet run stayed under the threshold in every seed. The slow bucket, the cut-off
  cache, the lost brokers and the CPU hog crossed it in all five seeds; the limit cut and the zone cut in none
  (T14).
- **Estimate. Node rankers.** For the three media faults that showed, both rankers put a party of the faulty
  medium first in every seed, 30 picks of 30, the best a ranking of components can return under Proposition 4;
  14 of the 30 went to the party with the most media (T14, F18).
- **Estimate. The control.** The CPU hog, the one fault whose answer is a component, went to the wrong component
  in every seed (T14).
- **Estimate. The register's rule.** Ranking media by their parties' anomalies never put the faulty medium first
  in the fifteen detected media faults; in 13 of them it picked a medium with a single component, whose score is
  that component's anomaly (T14).

## The results

Every claim, with its section, is in [CLAIMS.md](CLAIMS.md). The falsification criteria F15 to F18 are in
[FALSIFICATION.md](FALSIFICATION.md), the assumptions in [ASSUMPTIONS.md](ASSUMPTIONS.md), and the post's
references with the passages it quotes in [SOURCES.md](SOURCES.md).

## The bill

A gauge on each medium the register lists, reading its stock and its view directly, since no ranking of the
components that touch it can name it; and a test matrix with a cell for each condition of each medium.

## What you can vary

- The instruments: the drawings scored and their profiles (`T13_DRAWINGS` in `reproduce.py`, and
  `model/incidence/instruments.py`), the run length and the shifted reader (`T13_HOURS`, `T13_END_OFFSET_S`).
- The faults: which faults, the seeds, the hour of injection and the shifted reader (`T14_FAULTS`, `T14_SEEDS`,
  `T14_AT`, `T14_OFFSET`), and each fault's level in `model/tally/scenario/faults.py`.
- The rankers: the anomaly threshold and the restart probability in `model/incidence/rca.py`.

Run `python3 reproduce.py --check` after any change; a changed input changes `expected/results.txt`, which is
the point.
