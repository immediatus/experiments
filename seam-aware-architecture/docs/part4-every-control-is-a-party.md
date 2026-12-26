# Part 4: Every Control Is a Party

Companion to [Every Control Is a Party](https://e-mindset.space/blog/seam-aware-architecture-part4-every-control-is-a-party/).
The post states the argument; this page shows where each number comes from and how to change the inputs.
Layer tags follow the series: **Bound** (proof or source), **Fit** (reading or approximation), **Estimate**
(simulation), **Measured** (read from real data or released source).

## The question

When a control reads a shared medium and acts on it, what does adding it change about the medium, and what do
copies of one control, each correct alone, do to the medium together?

## The belief

A control protects what it is put in front of. An adaptive limit keeps a queue short, a rate limit keeps a
tenant inside its share, and adding a control after an outage removes the cause of that outage.

## The mechanism, as the code runs it

Two runs on Tally v6, with the design and its rulings in the [M10 design note](m10-design-note.md). The query
path's queue ([`model/incidence/commons.py`](../model/incidence/commons.py)) is a pool of querier workers behind
the query-scheduler, offered more than it can serve over k frontend copies, under four policies: Mimir's default,
Envoy's adaptive limit in each copy, one limit pooled over the copies
([`model/tally/media/adaptive.py`](../model/tally/media/adaptive.py)), and a cap held by the queue's owner, swept
to trace the frontier (T15). The split ([`model/incidence/divided.py`](../model/incidence/divided.py)) cuts one
distributor off from the gossip cluster while a tenant offers twice its rate, under Mimir's count of the healthy
distributors and the bounded count of v6-SA, each with and without a rejoin (T16).

## The laws

- **Bound. Definition 9.** The achievable region of a shared queue: the pairs of answered requests and median
  round trip that admission policies reach on one queue, and its frontier, the pairs no policy improves on both.
- **Bound. Proposition 5.** Copies of an adaptive limit keep the round trip at or above the delay of all their
  floors together, and above that by the buffer once any limit rises over its floor, while an owner's cap at the
  servers keeps it at one service time.
- **Bound. Definition 10.** A divided limit: each copy enforces the limit over a count of members it computes from
  its own view; a count rule is local when that view and the configured count are all it uses.
- **Bound. Proposition 6.** No count a copy computes from its own view admits exactly the limit after a
  scale-down and at most the limit during a split, so every rule chooses where its error falls: a copy cut off
  from its peers sees what a scale-down shows.
- **Fit. Definition 11.** The splitting frontier: a split into cells trades the share of the load one cell's
  failure reaches against the spare capacity the cells need together.

## The shared queue

- **Estimate. One controller and many.** One copy with Envoy's controller answers 53.9 queries per second at a
  median of 0.305 seconds, against 78.4 at 1.418 for Mimir's default. Eight copies answer 78.5 at 0.682 seconds,
  and eight pooled copies reach 0.645 (T15, F19, F20).
- **Estimate. The owner's cap.** A cap of 16 answers 72.2 per second at a median of 0.144 seconds at every number
  of copies; caps of 20, 24 and 32 trace the frontier to 78.4 per second at 0.331 seconds, and every client point
  sits away from it (T15).
- **Fit. The check.** The fluid delay at Mimir's 116 outstanding requests, 1.45 seconds, against 1.418 measured;
  the median service time, 0.139 seconds, against 0.144 at the owner's cap (T15).

## The split

- **Estimate. During the cut.** Mimir's count admitted 1.52 times the tenant's level before the cut, against 1.69
  predicted from the counts on each side (T16, F21).
- **Estimate. After the heal.** The cut distributor stayed apart and the over-admission continued in all five
  seeds, 1.53 times the level for Mimir's count and 1.23 for the bounded one; with a 60-second rejoin the views
  merged and the rate returned to 1.01 and 1.00 (T16, F22).
- **Measured. The report.** Mimir issue #16254 records the same eviction without a rejoin on release 3.1.2, and
  the fix that set a 60-second rejoin.

## The results

Every claim, with its section, is in [CLAIMS.md](CLAIMS.md). The falsification criteria F19 to F22 are in
[FALSIFICATION.md](FALSIFICATION.md), the assumptions in [ASSUMPTIONS.md](ASSUMPTIONS.md), and the post's
references with the passages it quotes in [SOURCES.md](SOURCES.md).

## The bill

Each control listed in the register as a party of the medium it reads and acts on, with its sensing path, its
action and its gain; a check of each pair of controls on one medium; and an owner for the medium's admission,
since copies of a client's control set the delay by their number.

## What you can vary

- The shared queue: the policies, copies, seeds and caps (`T15_POLICIES`, `T15_COPIES`, `T15_SEEDS`, `T15_CAPS`
  in `reproduce.py`), and the workers, floor, buffer, service time, load and deadline in
  `model/incidence/commons.py`.
- The split: the arms and seeds (`T16_ARMS`, `T16_SEEDS`), and the tenant's rate, burst and the distributor cut
  off in `model/incidence/divided.py`.

Run `python3 reproduce.py --check` after any change; a changed input changes `expected/results.txt`, which is
the point.
