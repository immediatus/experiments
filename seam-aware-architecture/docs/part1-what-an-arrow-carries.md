# Part 1: What an Arrow Carries

Companion to [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/).
The post states the argument; this page shows where each number comes from and how to change the inputs.
Layer tags follow the series: **Bound** (proof or source), **Fit** (reading or approximation), **Estimate**
(simulation), **Measured** (read from real data or released source).

## The question

When a diagram of boxes and arrows is complete by the standards of its notation, how much of the way its
components are coupled does it show, and what does it lose about the media that several components, or several
copies of one component, share?

## The belief

A complete diagram shows how the system is coupled. Every component is drawn and every dependency is an arrow,
so a reviewer who reads every arrow has read every coupling.

## The mechanism, as the code runs it

Two tracks share one comparison. The structural track reads Grafana Mimir 3.2.7 from its released source: the
module graph says which modules each target loads, the Kubernetes manifest its test suite renders for the final
step of the migration to ingest storage says which targets run with which flags and how many copies, and the
three official ingest-storage diagrams say what is drawn. The facts are stored in [`data/`](../data/README.md)
with pinned fetchers, and [`model/incidence/`](../model/incidence/) builds the typed incidence from them (T1).
The dynamic track runs Cairn v1 to v4, an original metrics backend of the same family, in the deterministic
simulation for 28 simulated hours, records every call between processes, and builds each version's incidence
from the calls; each version's diagram is frozen in [`diagrams/`](../diagrams/) (T2). The projection, the
coarser grains and the coverage are computed from the incidence (T3, T4). The inside of a medium is checked by
closed forms against seeded simulations: the trap of a shared queue (T5), the view window of copies on reload
timers and of a stamped moment (T6), the overlap of shuffle shards (T7), the bulkhead (T8), and an exhaustive
enumeration of the order seam (T9).

## The laws

- **Bound. Definition 1.** The typed incidence of components on media, in three roles (read, write, control),
  with the logical arity of a medium and its instance arity, the number of running copies that touch it.
- **Bound. Definition 2.** A medium carries a seam when two or more copies touch it; a seam exceeds an interface
  by more ends, an inside that can change an outcome, or more copies.
- **Bound. Proposition 1.** A drawing of arrows determines the incidence only when every medium has two parties
  and no two media share a pair; a medium of three or more parties can be replaced by its pairs, and a medium of two
  parties already joined by another can be removed, with the same projection. The only point at which an arrow
  keeps a medium's ends and copies is two components that each run one copy (the private point), and even there it
  needs facts from outside the drawing ([arity-mimir](../figures/arity-mimir.svg), [arity-cairn](../figures/arity-cairn.svg)).
- **Bound. Proposition 2.** The number of systems of groups behind a drawing lies between two to the number of
  its non-maximal cliques and two to the number of its cliques; for Mimir's projection, between 2^1016 and 2^1019 (T3).
- **Fit. Definition 3.** A medium's dynamics: a stock shared by the copies that touch it, seen through a view
  after a delay, changed through a policy, with service and overflow. The fluid form tracks the stock only; which
  request is refused and in what order requests leave are outcomes per request it does not carry.
- **Fit. Definition 4.** The seam register: one entry per seam with its parties, roles, copies, the sources of
  each incidence (wired, exercised, latent), the write discipline, the views and an owner; and the coverage of a
  drawing, the share of the register's parties it joins to a node for their medium.

## The measurements

- **Measured. Mimir's census.** 12 components and 22 media; 21 seams, of which 10 have one component, 10 have
  three or more, and one, the frontends' results cache, has exactly two and is masked by the runtime overrides.
  The official diagrams draw 2 seams as nodes, 1 as arrows, and leave out 18 (T1, [arity-mimir](../figures/arity-mimir.svg)).
- **Measured. The widest media.** The runtime overrides: 10 components, 31 processes, no writer inside the
  system. The gossip cluster: 8 components, 27 processes. Twenty of the 21 seams have two or more writing
  processes (T1).
- **Measured. Two findings from the source.** A per-tenant querier limit that no running copy takes from the
  overrides, and a ring read by a module none of whose copies can see it, the frontends' partition ring (T1).
- **Measured. The projection.** 49 of 66 pairs joined, 11 media of two or more components, 10 distinct groups,
  8 masked media whose removal leaves the arrows unchanged; read back by maximal cliques, 3 groups (T3).
- **Measured. Coarser grains.** At the grain of targets, of the read-write mode of release 2.17.0, and of one
  box, lost ends turn into lost copies and then into seams inside one box (T3).
- **Measured. Coverage.** The official diagrams join 5 of the 63 parties of Mimir's register to a node, 8% (T4).
- **Estimate. Cairn.** 2, 3, 5 and 10 seams in v1 to v4; coverage of 2 of 5, 3 of 9, 6 of 12 and 12 of 21
  parties; every ring left off; the v4 ruler wired to the blocks bucket and never reading it in 28 hours
  ([arity-cairn](../figures/arity-cairn.svg), T2).

## The inside of a medium

- **Bound. The trap condition.** A medium whose overflow returns as retries stays full after a trigger if and only
  if the amplified first attempts reach what it serves; the trap's seam size is the fewest copies that get there:
  9 of ten copies at 4% with three attempts, 7 with four, none with two (T5, [trap](../figures/trap.svg)).
- **Estimate. The queue.** One server, a client timeout of ten service times, 100 stale attempts after the trigger,
  20 seeds: the simulated threshold equals the closed form at each number of attempts (T5).
- **Bound and Estimate. The view window.** Copies that reread on independent timers of period $T$ disagree for a
  mean of $T(n-1)/(n+1)$ seconds; 9.375 s for Mimir's 31 readers of the overrides, with 20,000 seeded draws per
  point agreeing (T6, [skew](../figures/skew.svg)).
- **Bound and Estimate. The stamped moment.** Switching at a stamped time by clocks within 10 ms turns the window
  into the range of the clock errors, at most 10 ms, at the price of a 12 s lead (T6, [activation](../figures/activation.svg)).
- **Bound and Estimate. Shuffle sharding.** At 4 of 50 instances, two tenants share none with probability 70.9%
  and all four with 0.0004% (T7).
- **Estimate. The bulkhead.** Three tenants at 40%, 5% and 5%: one queue traps all three in every seed; a queue
  per tenant served in turn frees both quiet tenants in every seed (T8).
- **Bound. The order seam.** Of the ten interleavings of two check-then-write copies and a clean-up, two end empty
  when the check is made on a view, and none when each write tests the record (T9).

## The results

Every claim, with its section, is in [CLAIMS.md](CLAIMS.md). The falsification criteria F1 to F7 are in
[FALSIFICATION.md](FALSIFICATION.md), the assumptions in [ASSUMPTIONS.md](ASSUMPTIONS.md), and the post's
references with the passages it quotes in [SOURCES.md](SOURCES.md).

## The bill

A register of 21 entries for Mimir, each with seven fields, kept current with each release and each deployment's
flags. Its incidence comes from two sources, configuration and runs, and the two disagree: a register built from
one alone misses touches the other records (T1, T2).

## What you can vary

- The Mimir release and deployment: the pins in [`data/pins.py`](../data/pins.py) and the fetchers
  `fetch_mimir.py` and `fetch_readwrite.py` (run with `--check` to compare against the stored facts).
- The Cairn versions, the run length and the workload: `model/cairn/` and `T2_HOURS` and `T2_END_OFFSET_S` in `sections/part1.py`.
- The trap: copies, rate per copy, attempts, timeout, backlog and seeds (`T5_*` in `sections/part1.py`).
- The view window: period, copies, lead, clock spread, edits and arrangements (`T6_*`).
- Shuffle sharding: instances and shard size (`T7_SHARDS`).
- The bulkhead: tenant rates and seeds (`T8_RATES`, `T8_SEEDS`).

Run `python3 reproduce.py --check` after any change; a changed input changes `expected/results.txt`, which is
the point.
