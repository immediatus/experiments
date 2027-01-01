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

Two tracks, both on Cairn v6 in a small deployment, with the design and its rulings in the
[M9 design note](m9-design-note.md). The instruments ([`model/incidence/instruments.py`](../model/incidence/instruments.py))
read only what a production system exports, spans, the deployment configuration and the placement of processes,
and each returns a drawing that [`model/incidence/score.py`](../model/incidence/score.py) scores against the
register built from the recorded calls and a tap on every medium client. Mimir's half applies the same profiles
to the measured incidence of T1 (T13). The faults ([`model/cairn/scenario/faults.py`](../model/cairn/scenario/faults.py))
are injected one per medium kind at hour 14, forked from one base run per seed, and
[`model/incidence/rca.py`](../model/incidence/rca.py) ranks the components and the media by the anomalies a
RED dashboard holds (T14). Mimir's causes are grouped by reach from the same incidence
([`model/incidence/isolability.py`](../model/incidence/isolability.py), T17), and a probe of a single-server
medium is run at 14 amplitudes ([`model/incidence/probe.py`](../model/incidence/probe.py), T21). The episodes an
independence test needs before FCI keeps two parties of a medium joined are computed in closed form and checked
against seeded samples ([`model/incidence/episodes.py`](../model/incidence/episodes.py), T23).

## The laws

- **Fit. Definition 7.** A component's anomaly has three kinds of cause: its own measured load, the state of
  every medium it touches and the anomalies of the components it calls. No medium's state is measured.
- **Bound. Proposition 5.** Two parties of an unmeasured medium that do not call each other stay joined in what
  causal discovery returns, marked as sharing a cause outside the data, so the medium comes back as a group of its
  parties and never by its name.
- **Bound. Definition 8.** The reach of a cause: a medium reaches its parties, a fault inside a component reaches
  that component, and causes with equal reach form a class.
- **Bound. Proposition 6.** Two causes with equal reach leave every measured variable with the same distribution in
  some pair of models, so a rule on the anomalies and the parties names at most one cause of each class in every
  model, at most |U/~| of |U| causes.
- **Fit. Definition 9.** The probe region: what a probe of each size can teach about a medium against the chance
  that it pushes the medium past its knee, and the sizes that no other size beats on both. For reading a
  medium's slope, a long probe of amplitude u at utilization rho0 overstates the local slope by
  u/((1-rho0)^2 (1-rho0-u)).

## The instruments

- **Measured. Mimir's spans.** Read from release 3.2.7 and the libraries its module file names, Mimir's trace
  profile draws the query-schedulers' queues and the topic as an edge from writers to readers, and no node for a
  bucket, a cache, a ring, the gossip cluster or the runtime overrides (T13, F15).
- **Estimate. Cairn's register.** v6's register holds 17 media, 16 of them seams with 50 parties. The span profile
  joins 4 of the 50 to a node, the eBPF profile 18, the run-time instruments together the same 18, and the
  configuration all 50 (T13).
- **Estimate. The ceiling.** The 32 parties no run-time instrument joins belong to the overrides, the gossip
  cluster and the rings it carries, which no network call reaches (T13).

## The faults

- **Estimate. Detection.** The quiet run stayed under the threshold in every seed. The slow bucket, the cut-off
  cache, the lost brokers and the CPU hog crossed it in all five seeds; the limit cut and the zone cut in none
  (T14).
- **Estimate. Node rankers.** For the three media faults that showed, both rankers put a party of the faulty
  medium first in every seed, 30 picks of 30, the best a ranking of components can return under Proposition 5;
  14 of the 30 went to the party with the most media (T14, F18).
- **Estimate. The control.** The CPU hog, the one fault whose answer is a component, went to the wrong component
  in every seed (T14).
- **Estimate. The register's rule.** Ranking media by their parties' anomalies never put the faulty medium first
  in the fifteen detected media faults; in 13 of them it picked a medium with a single component, whose score is
  that component's anomaly (T14).
- **Estimate. The corollary as a prediction.** In 15 of the 20 detected runs the most anomalous component was the
  only party of a registered medium, and in all 15 the rule's first pick was such a medium. Cairn's quiet-run
  register holds 27 causes in 20 classes of one reach, the same in every seed (T14).
- **Measured. Causes by reach.** Mimir's 22 media and 12 components give 34 causes in 22 classes; 20 causes share
  a class, so a rule on symptoms names at most 22 of 34 in every model (T17).

## The probe

- **Estimate. Precision and risk.** On a medium at utilization 0.6 with its knee at 0.9, the error of the implied
  slope is least, about 4.3, at amplitudes 0.14 to 0.16; larger probes have more error and more risk, and the
  share detected rises from 3.5% to 98% (T21).

## The episodes

- **Estimate. Proposition 5's correct test.** In the linear Gaussian form of Definition 7, with the measured load a
  share 0.3 of each anomaly, the Fisher z test given nothing reaches power 0.8 at 783 episodes when the medium
  drives a share 0.1 of its parties' anomalies, 194 at 0.2, 85 at 0.3 and 30 at 0.5. FCI kept the pair in 78% to 81%
  of 2,000 seeded samples at those counts and in 11% to 20% at a quarter of them (T23).

## The results

Every claim, with its section, is in [CLAIMS.md](CLAIMS.md). The falsification criteria F15 to F19 are in
[FALSIFICATION.md](FALSIFICATION.md), the assumptions in [ASSUMPTIONS.md](ASSUMPTIONS.md), and the post's
references with the passages it quotes in [SOURCES.md](SOURCES.md).

## The bill

A gauge on each medium the register lists, reading its stock and its view directly, since no ranking of the
components that touch it can name it; and a test matrix with a cell for each condition of each medium.

## What you can vary

- The instruments: the drawings scored and their profiles (`T13_DRAWINGS` in `sections/part3.py`, and
  `model/incidence/instruments.py`), the run length and the shifted reader (`T13_HOURS`, `T13_END_OFFSET_S`).
- The faults: which faults, the seeds, the hour of injection and the shifted reader (`T14_FAULTS`, `T14_SEEDS`,
  `T14_AT`, `T14_OFFSET`), and each fault's level in `model/cairn/scenario/faults.py`.
- The rankers: the anomaly threshold and the restart probability in `model/incidence/rca.py`.
- The probe: the medium, cap, period, cycles, probes and amplitudes (`T21_RHO0`, `T21_LIMIT`, `T21_PERIOD`,
  `T21_CYCLES`, `T21_RUNS`, `T21_AMPLITUDES`).
- The episodes: the medium's shares, the load's share, the level, the power, the multiples of each count and the
  samples (`T23_SHARES`, `T23_LOAD`, `T23_ALPHA`, `T23_POWER`, `T23_FACTORS`, `T23_RUNS`).

Run `python3 reproduce.py --check` after any change; a changed input changes `expected/results.txt`, which is
the point.
