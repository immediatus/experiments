# Part 2: The Third Configuration

Companion to [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/).
The post states the argument; this page shows where each number comes from and how to change the inputs.
Layer tags follow the series: **Bound** (proof or source), **Fit** (reading or approximation), **Estimate**
(simulation), **Measured** (read from real data or released source).

## The question

When a change touches two parties of one medium, and the copies of each switch at different moments, which
configurations does the medium run on the way, and what does a procedure written as a list of switches leave out?

## The belief

A change is safe when each component's new version works with the other's old and new versions, so rolling the
components out one at a time, in the right order, carries the system from the old configuration to the new.

## The mechanism, as the code runs it

Three tracks. The genesis of Cairn runs version by version: each version's acceptance scenarios pin a mechanism,
and each version's design note records what the runs showed ([v1](v1-design-note.md) to
[v6](v6-design-note.md)). The census reads Mimir's changelog from release 2.0.0 to 3.2.7, stored with the other
facts in [`data/`](../data/README.md), and classifies each `[CHANGE]` entry that mentions a default by hand, with
a flag-prefix rule as a second reading ([`model/incidence/changelog.py`](../model/incidence/changelog.py), T10).
The runs measure the conditions the migrations and the log carry: the copied lookback, with one arm per group of
the seven settings it spans ([`model/incidence/lookback.py`](../model/incidence/lookback.py), T11), and the cost
of heavy reads in v5 and v6 ([`model/incidence/decoupling.py`](../model/incidence/decoupling.py), T12). The
window of a simultaneous change is computed exactly and checked against seeded draws
([`model/incidence/window.py`](../model/incidence/window.py), T18), and the census's shares carry exact intervals
([`model/incidence/intervals.py`](../model/incidence/intervals.py), T20).

## The laws

- **Bound. Definition 5.** A medium's configuration is the tuple of values its parties run; its condition is a
  predicate over that tuple; its live set is every configuration some pair of copies runs at once.
- **Bound. Definition 6.** The step graph of a change joins configurations where one component switches; a
  schedule is a path through it, and with copies switching at different moments each edge is live for a window.
- **Bound. Proposition 3.** When both mixed configurations of a change across two parties break the medium's
  condition, every schedule over the old and new values fails, the simultaneous change included, and a value
  outside both is necessary: a dual write, a mirror, a joint configuration or a reader that accepts both. Where a
  party writes data the other reads, the second switch waits at least the data's lifetime. When one mixed
  configuration holds, the post adds, an order suffices and that order is forced.
- **Bound. Proposition 4.** With every copy switching at an independent uniform moment of one period T, a
  simultaneous change keeps a failing configuration live for the span of all n = n_a + n_b moments, mean
  T(n-1)/(n+1), and keeps both mixed configurations live together for
  T[1 - 2/(n_a+1) - 2/(n_b+1) + 2/(n+1) + 2 n_a! n_b!/(n+1)!]; with data of lifetime l >= T the exposure is
  l + T[n_a/(n_a+1) - 1/(n+1)] (T18).

## The genesis

- **Estimate. Version 1, pooling.** A rollout of every writer pod doubled live memory on all six ingesters at
  once, and all six were killed within 30 minutes; two unhealthy ingesters of six failed all 44 reads in ten
  minutes ([v1 design note](v1-design-note.md)).
- **Estimate. Version 2, a bucket.** With the compactor down, all 77 queries that needed the store failed in the
  hour after the index passed its age limit; a deletion delay of 30 minutes failed queries in two of seven seeds
  ([v2 design note](v2-design-note.md)).
- **Estimate. Version 3, caches and a queue.** The dashboards' 99th percentile rose from 0.12 seconds to a median
  of 9.4 over 30 seeds behind the frontend's day splits ([v3 design note](v3-design-note.md)).
- **Estimate. Version 4, accretion.** A new tenant's first rule group set through the API stopped in 7 of 30 seeds
  for 600 to 720 seconds ([v4 design note](v4-design-note.md)).
- **Estimate. Version 5, substrate and control.** A ring grown from six to twelve ingesters halved each one's
  share of a tenant's series limit at once; a divided rate limit admitted 1.20 to 1.28 times the tenant's rate
  after a distributor joined ([v5 design note](v5-design-note.md)).

## The migrations

- **Measured and Estimate. Rings, to gossip.** Both mixed configurations fail, and Mimir's procedure passes
  through a third value, the multi store with mirroring. Ten runs of its six steps on v5 dropped no sample; the
  processes disagreed about the primary store for 64.5 to 89 seconds ([v5 design note](v5-design-note.md)).
- **Measured and Estimate. Shuffle sharding.** One mixed configuration holds, so an order suffices, writers
  first, and the wait is the queriers' 13-hour lookback. Without the procedure, 71 of 90 queries came back short
  on v5; with it, none ([v5 design note](v5-design-note.md)).
- **Measured and Estimate. Ingest storage, in place.** Both mixed configurations fail, the dual write is the
  third value, and the procedure states no wait. On v6, every sample acknowledged before the dual write began
  was missing after the switch until it aged past 12 hours ([v6 design note](v6-design-note.md)).
- **Measured and Estimate. The compactor handover.** The published procedure states 15 minutes; the limit,
  45 minutes in the worst case and 60 at best, comes from three settings on two components, which v6 measures:
  the first failed probe came 2,720 to 2,740 seconds after the compactor left ([v6 design note](v6-design-note.md)).
- **Measured and Estimate. The copied lookback.** Raising the queriers' lookback is safe only with seven
  settings in three places raised together. Mimir's deployment configuration copies two of them; T11 raises the
  others group by group and finds the hours at which a partition's samples go missing.

## The census

- **Measured.** 165 `[CHANGE]` entries between 2.0.0 and 3.2.7 mention a default. 75 set the inside of a shared
  medium, 62 of them with the incidence unchanged; of those 62, one states the condition the change touches, and
  2 of all 165 state a rollout order (T10).
- **Measured. The second reading.** The flag-prefix rule and the hand reading agree on whether an entry sets a
  shared medium in 79% of the 104 entries that name a flag, a Cohen's kappa of 0.57 (T10).
- **Measured. How sure.** Exact 95% intervals: 0.38 to 0.53 for the share that sets a medium's inside, 0.72 to
  0.90 for the share of those with the incidence unchanged, up to 0.087 for inherited defaults that state a
  condition; 1.99 to 3.47 medium changes a minor release; kappa 0.40 to 0.72 by bootstrap (T20).

## Decoupling

- **Estimate.** Heavy reads slow the writers in v5, where the ingesters serve both, and slow the strong reads in
  v6, where the log acknowledges every push; v6's reads cost its ingesters about a third of v5's series scans
  (T12).

## The results

Every claim, with its section or design note, is in [CLAIMS.md](CLAIMS.md). The falsification criteria F8 to F14
are in [FALSIFICATION.md](FALSIFICATION.md), the assumptions in [ASSUMPTIONS.md](ASSUMPTIONS.md), and the post's
references with the passages it quotes in [SOURCES.md](SOURCES.md).

## The bill

For each change to a shared medium's inside, an entry with its parties, its condition, its third value if both
mixed configurations fail, its order if one holds, and its wait with the setting that sets it. The census finds
62 such changes inherited by every upgrade across the releases read, and one entry that states its condition.

## What you can vary

- The census: the release pin in [`data/pins.py`](../data/pins.py), the fetcher `fetch_mimir.py`, which writes
  [`mimir_changelog.json`](../data/mimir_changelog.json) (run with `--check`), and the hand classification and
  its rubric in [`mimir_defaults_review.json`](../data/mimir_defaults_review.json).
- The copied lookback: the arms and settings in `model/incidence/lookback.py`, and the seed (`T11_SEED` in
  `sections/part2.py`).
- Decoupling: the seeds and reader counts (`T12_SEEDS`, `T12_READERS`), and the cores and costs per sample in
  `model/incidence/decoupling.py`.
- The window: the copy counts, lifetimes and draws (`T18_EQUAL`, `T18_UNEQUAL`, `T18_LIFETIMES`, `T18_TRIALS`).
- The census intervals: the bootstrap draws and seed (`T20_DRAWS`, `T20_SEED`).

Run `python3 reproduce.py --check` after any change; a changed input changes `expected/results.txt`, which is
the point.
