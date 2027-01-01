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

Two runs on Cairn v6, with the design and its rulings in the [M10 design note](m10-design-note.md). The query
path's queue ([`model/incidence/commons.py`](../model/incidence/commons.py)) is a pool of querier workers behind
the query-scheduler, offered more than it can serve over k frontend copies, under four policies: Mimir's default,
Envoy's adaptive limit in each copy, one limit pooled over the copies
([`model/cairn/media/adaptive.py`](../model/cairn/media/adaptive.py)), and a cap held by the queue's owner, swept
to trace the frontier (T15). The split ([`model/incidence/divided.py`](../model/incidence/divided.py)) cuts one
distributor off from the gossip cluster while a tenant offers twice its rate, under Mimir's count of the healthy
distributors and the bounded count of v6-SA, each with and without a rejoin (T16). The splitting frontier is
computed exactly with Erlang C and checked with seeded queues ([`model/incidence/cells.py`](../model/incidence/cells.py),
T19), and nested retries are computed exactly and drawn ([`model/incidence/retries.py`](../model/incidence/retries.py),
T22).

## The laws

- **Bound. Definition 10.** The achievable region of a shared queue: the pairs of answered requests and median
  round trip that admission policies reach on one queue, and its frontier, the pairs no policy improves on both.
- **Bound. Proposition 7.** Copies of an adaptive limit keep the round trip at or above the delay of all their
  floors together, and above that by the buffer once any limit rises over its floor, while an owner's cap at the
  servers keeps it at one service time.
- **Bound. Definition 11.** A divided limit: each copy enforces the limit over a count of members it computes from
  its own view; a count rule is local when that view and the configured count are all it uses.
- **Bound. Proposition 8.** A copy cut off from its peers sees what a scale-down shows, so every share of the
  limit a local count admits after a scale-down is paid for in over-admission during a split. The count with a
  floor fraction phi admits at most N/ceil(phi N) times the limit in any split and no local count beats it on
  both errors: it lies on the frontier of divided limits. Raghavan et al. (SIGCOMM 2007) already stated the
  impossibility, the N-fold over-admission and the 1/N remedy, the two ends of that frontier.
- **Fit. Definition 12.** The splitting frontier: a split into cells trades the share of the load one cell's
  failure reaches against the spare capacity the cells need together.
- **Bound. Proposition 9.** Hops that each make up to a_j attempts and retry on failure send the last hop
  (1 - p^G)/(1 - p) attempts per request, G the product of the a_j: one hop allowed G attempts. A budget share psi
  at every one of h hops bounds it by (1 + psi)^h.

## The shared queue

- **Estimate. One controller and many.** One copy with Envoy's controller answers 53.9 queries per second at a
  median of 0.305 seconds, against 78.4 at 1.418 for Mimir's default. Eight copies answer 78.5 at 0.682 seconds,
  and eight pooled copies reach 0.636 (T15, F20, F21).
- **Estimate. The owner's cap.** A cap of 16 answers 72.2 per second at a median of 0.144 seconds at every number
  of copies; caps of 20, 24 and 32 trace the frontier to 78.4 per second at 0.331 seconds, and every client point
  sits away from it (T15).
- **Fit. The check.** The fluid delay at Mimir's 116 outstanding requests, 1.45 seconds, against a measured mean of 1.456 (median 1.418);
  the median service time, 0.139 seconds, against 0.144 at the owner's cap (T15).

## The split

- **Estimate. During the cut.** Mimir's count admitted 1.52 times the tenant's level before the cut, against 1.69
  predicted from the counts on each side (T16, F22).
- **Estimate. After the heal.** The cut distributor stayed apart and the over-admission continued in all five
  seeds, 1.53 times the level for Mimir's count and 1.23 for the bounded one; with a 60-second rejoin the views
  merged and the rate returned to 1.01 and 1.00 (T16, F23).
- **Measured. The report.** Mimir issue #16254 records the same eviction without a rejoin on release 3.1.2, and
  the fix that set a 60-second rejoin.

## Cells and retries

- **Estimate. Exact staffing.** A load of 100 servers needs 11, 24, 40 and 75 spare in one, four, ten and
  twenty-five cells, where the square-root rule gives 10, 20, 32 and 50; 9 of 25 even splits are dominated (T19).
- **Estimate. Heavier-tailed service.** With lognormal service of coefficient of variation 2, over 20 seeds a
  cell, the mean wait rose by a factor between 1.44 and 1.66 in every split, the single pool included; one seed
  alone ranged from 0.83 to 2.26 (T19).
- **Estimate. Nested retries.** Three hops of four send the last hop 2.0 attempts per request when half its
  attempts fail and 47.4 when one in a hundred succeeds; a budget of a tenth holds 1.331 and serves a share of 0.662 at one half
  (T22).
- **Fit. Repeated inspections.** One inspection detects an opening seam with probability $\gamma q$: the coverage
  $\gamma$ is the chance the check can see the seam at all, and every repetition of the same check shares it, and the
  catch $q$ is the chance it detects the opening given coverage. $\nu$ inspections within the gauge's time to the
  break detect it with probability $\gamma(1-(1-q)^\nu)$, which rises toward the coverage and never past it. At a
  coverage of 0.8 and two inspections, catches of 0.9, 0.6 and 0.3 give 0.79, 0.67 and 0.41
  ([inspection](../figures/inspection.svg)).
- **Fit. Deadline nesting.** A caller's timeout must cover every attempt of the call below it, backoff included.
  Three attempts of one timeout each, with a quarter timeout of backoff between them, need 3.5 timeouts. A caller
  that waits 4 covers them, and one that waits 2.6 gives up during the third attempt, whose remaining work serves an
  answer nobody reads ([nesting](../figures/nesting.svg)).

## The results

Every claim, with its section, is in [CLAIMS.md](CLAIMS.md). The falsification criteria F20 to F24 are in
[FALSIFICATION.md](FALSIFICATION.md), the assumptions in [ASSUMPTIONS.md](ASSUMPTIONS.md), and the post's
references with the passages it quotes in [SOURCES.md](SOURCES.md).

## The bill

Each control listed in the register as a party of the medium it reads and acts on, with its sensing path, its
action and its gain; a check of each pair of controls on one medium; and an owner for the medium's admission,
since copies of a client's control set the delay by their number.

## What you can vary

- The shared queue: the policies, copies, seeds and caps (`T15_POLICIES`, `T15_COPIES`, `T15_SEEDS`, `T15_CAPS`
  in `sections/part4.py`), and the workers, floor, buffer, service time, load and deadline in
  `model/incidence/commons.py`.
- The split: the arms and seeds (`T16_ARMS`, `T16_SEEDS`), and the tenant's rate, burst and the distributor cut
  off in `model/incidence/divided.py`.
- The cells: the load, the multiplier and the splits (`T19_LOAD`, `T19_BETA`, `T19_CELLS`, `T19_CUSTOMERS`).
- The retries: the chain, budget, requests and failure levels (`T22_CHAIN`, `T22_BUDGET`, `T22_REQUESTS`,
  `T22_FAILURE`).

Run `python3 reproduce.py --check` after any change; a changed input changes `expected/results.txt`, which is
the point.
