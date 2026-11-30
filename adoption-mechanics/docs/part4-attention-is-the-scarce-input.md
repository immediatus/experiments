# Part 4: Listen Less, Hear More

Companion to [Listen Less, Hear More](https://e-mindset.space/blog/adoption-mechanics-part4-attention-is-the-scarce-input/).
The post states the argument; this page shows where each number comes from and how to change the inputs.
Layer tags follow the blog: **Bound** (proof or source), **Fit** (reading or approximation), **Estimate**
(simulation or measurement).

## The question

A review spends people's attention against a clock. How much attention can it afford, what does each unit buy, and
what happens when the clock runs out?

## The belief

More eyes make a safer decision: a longer review, a larger panel and one more meeting add scrutiny at the price of
hours.

## The mechanism, as the code runs it

[`model/pipeline.py`](../model/pipeline.py) runs a review against either clock: `settle_in_time` for a hard
deadline and `patience_survival` for memoryless patience, with any settlement law given by its Laplace transform.
[`model/energy.py`](../model/energy.py) counts the settlements each kind of review needs, the meeting's mesh against
the protocol's star, under either clock (`law`). [`model/attention.py`](../model/attention.py) prices attention per
nat: precision from information, the attention threshold, the rationally inattentive member and room
(`ri_choice`, `inattentive_runs`), and social loafing (`loafing_panel`). The IESG's ballots and the Rust project's
proposals are read from [`data/`](../data/README.md) (T44, T49).

## The laws

- **Bound. Proposition 8.** Two clocks: under memoryless patience of mean W-bar, K disagreements settled in turn
  all settle in time with probability psi(1/W-bar)^K, psi the Laplace transform of one settlement, so each keeps the
  same share, at least exp(-m/w); under a hard deadline with exponential settlements the chance is at most
  (x/m)^K / K!, below any geometric (T45; pipeline.patience_survival).
- **Bound. Proposition 9.** Mesh and star: settling every pair of a piece's opinion holders costs C(n,2) s^2
  settlements in expectation, settling only departures from a reference n s d; the star is cheaper exactly when
  d < (n - 1) s / 2, and deciding in time has probability at least 1 - expected owner-weeks / window against a
  deadline and exp(-expected owner-weeks / window) against memoryless patience (Proposition 8).
- **Bound. Proposition 10.** Attention and precision: under a cost per nat, precision is sigma(1/cost) with
  ln 2 - h(q) nats learned; attending stops once the public log-odds reach ln(q/(1-q)), one voice earlier than the
  classic cascade; precision is concave in information, so attention spread thin buys less; and (iv) a room whose
  members pay for judgment and hear each other repeats its first speaker, which is why the probe step records answers
  before anything is heard (T47; model/attention.py).

## The results

| What | Value | Section |
|---|---|---|
| Joint sweep, 2,000 draws: protocol's gap wider whole, 2, 4, 8 pieces | 0.9160, 0.9980, 1.0000, 1.0000 | T54 |
| Decides before patience of mean 13 weeks runs out: 4, 5, 6, 7 groups | 0.6410, 0.4766, 0.3290, 0.2109 | T45 |
| The same under patience: whole, in 2, 4, 8 pieces | 0.6928, 0.2496, 0.0035, 0.0000 | T45 |
| Energy, reviewed whole: meeting and unrouted protocol (A+/A-, settlements) | 0.7386/0.2351, 4.20; 0.9739/0.3116, 0.30 | T39 |
| Energy, four pieces: meeting and unrouted protocol (A+/A-, settlements) | 0.0001/0.0000, 134.40; 0.7866/0.0917, 3.39 | T39 |
| The same against patience of mean 13 weeks: meeting and unrouted protocol gap | 0.0033; 0.6580 | T39 |
| Two pieces at a week per settlement: meeting and unrouted protocol adopt a better design | 0.1099; 0.9213 | T39 |
| A reviewer of precision 0.7 spread over 2, 4, 8 pieces | 0.6424, 0.6011, 0.5716 | T47 |
| Best panel size with loafing exponents 0.1, 0.25, 0.5 | 39, 13, 1 | T47 |
| Unweakened verdict, quieter gates, both with precision 0.80 (A+/A-) | 0.7808/0.0811, 0.8256/0.0934, 0.9611/0.0260 | T40 |
| Rust proposals routed to a team, 2017 to 2024: decided, accepted, failures with no recorded decision | 663, 319, 0.5843 | T49 |

## The evidence

The decision window is checked against the IESG's public ballots, a real board of engineering design review
(T44, [`data/ietf_iesg_ballots.json`](../data/ietf_iesg_ballots.json)). From 2008 to 2024 a blocking DISCUSS
cleared in a median of 19 days and a mean of 52, far wider than an exponential. Approval fell from 0.980 with no
objection to 0.873 with seven or more, and most ballots that died did so with an objection still open. The board
sets no deadline, and its ballots lose a constant share per objection, as Proposition 8 predicts without one: fitted
by maximum likelihood, each objection keeps 0.9910 of the ballots, and the deviance test, checked by redrawing
the ballots from the fitted law (T52), accepts the law in every period. A hard deadline with exponential settlements is rejected for the whole period and from 2016 on, but drawn with the
measured clearing times a deadline of about 620 days fits as well in every period (T60), so the record cannot tell
the clocks apart. A constant
share fits memoryless patience and objections fatal one by one alike; only the timing could separate them, and its
bootstrap intervals all hold one half (T52), and counting the ballots that died with an
objection open as slowest lifts the share to 0.8170 (T58), so censoring brackets it between the two. Ballots never approved cleared their objections more slowly than approved ones with as many
objections in 0.4165 of pairs (53 such ballots), 0.3905 with one to three objections (28) and 0.5538 with four or
more (25); fatal objections predict one half and patience more. 142 cleared objections ended in an abstention. The
clearing time of one objection grows in proportion to the objections on the ballot, exponent 1.011, as one owner settling them would
make it grow; harder documents drawing more and slower objections would do the same.

![How often each kind of review adopts a better and a worse design, and the disagreements it must settle against what a quarter holds](../figures/energy.svg)

*What the review costs (Proposition 9, T41). Each dot is a disagreement someone must settle, and each box holds one quarter. Split a design, and the meeting must settle every pair of opinions until it overflows the quarter and stalls, adopting nothing. The Residual Protocol asks only the people who hold the facts: a dot or two, and it still tells better from worse.*

![Precision on each piece as the same attention is spread over 1 to 16 pieces, for three precisions on the whole design](../figures/spread.svg)

*Attention spread thin buys less judgment, and most of the loss comes early (Proposition 10 (iii), T65). Take a reviewer right 70% of the time on a whole design. The same attention makes them right 60% on each of four pieces and 55% on each of sixteen.*

![The majority error of a panel against its size, for four loafing exponents, with each best size marked](../figures/loafing.svg)

*A panel has a best size once its members slack off (Proposition 10 (iii), T65); dots mark it. Without loafing the majority keeps improving, to 16% wrong at 61 reviewers. When attention falls as the panel to the power of minus 0.1, the best panel has 39 reviewers, and at 0.25 it has 13. At 0.5 one reviewer alone, wrong 30% of the time, beats every panel.*

![Approval and time to approval against blocking objections on the IESG's ballots, 2008 to 2024](../figures/iesg.svg)

*Each objection costs time first and the design later (T44, T60). On 4,276 IESG ballots from 2008 to 2024, approval falls from 98% with no blocking DISCUSS to 87% with seven or more. The median wait for approval rises from 26 to 253 days. The same small share lost at every objection (solid), the law of memoryless patience and of objections fatal one by one, fits. A hard deadline with exponential settlements (dashed) spares the first few objections and then collapses, and the ballots reject it; drawn with the board's own wide settlement times, a deadline fits as well. The approval axis starts at 75%.*

![The chance a review decides in time against the groups consulted, under a hard deadline and memoryless patience](../figures/clocks.svg)

*Patience kills sooner and the deadline kills harder. Against a hard quarter, a review with four groups nearly always decides and one with seven almost never does. Patience of the same mean takes a share at every pair, so fewer than half of the reviews decide from 5 groups, against 6 under the deadline.*

The Rust project's design proposals give a second record (T49, [`data/rust_rfcs.json`](../data/rust_rfcs.json)).
Of the routed proposals decided from 2017 to 2024, 0.5843 of the failures closed with no recorded decision.
Acceptance does not fall with the number of teams a proposal reached, which measures importance as much as
conversation; the record counts no disagreements and cannot test the clock.

## The evidence so far, across the series

The psychology the model carries, mapped mechanism by mechanism, is in [COVERAGE.md](COVERAGE.md).

The post gathers every measurement behind the series, by the stage it tests:

- **Judgments** (Part 1, T22, T23): journal peer review's reliability of 0.34 implies a reviewer right 70% of
  the time; the NeurIPS committees imply a latent error correlation of 0.23 to 0.32; the calibrated review adopts
  0.61 and 0.12, and every conclusion holds.
- **The clock** (Part 4, T44, T45, T49, T60): the IESG's ballots show deaths holding an open objection (the board
  cannot record a no), waits that grow as one owner settling objections in turn would make them grow, a constant
  share lost per objection, and settlements that take weeks; a deadline drawn with those wide settlement times fits
  as well, and the timing does not tell patience from objections fatal one by one. The Rust record, whose process
  can record a no, shows 58% of failed proposals closing with no decision.
- **Machines** (Part 2, T12, T13, T19): the odds of a shared mistake rise with capability to 13, 9 and 19 times
  independence on MMLU, GPQA and MMLU-Pro, much of it shared hard questions, with a residual among the strongest.
- **Reading** (Part 3, T29): Definition 7 follows the published recall curves, its constants swept.

No measurement reversed a conclusion. Three corrected its mechanics: the form of the clock, the speed of a
settlement and the source of the machines' shared errors. Two could not test what they were checked against: the
IESG's ballots cannot tell the clocks apart, and the Rust record's team counts measure importance as much as
conversation. Under patience, and at a
week per settlement, the protocol keeps its lead (T39). The protocol itself has not been run on real reviews.

## The bill, and when the advice reverses

- **The clock.** On the IESG's ballots each blocking objection keeps 0.9910 of drafts, and a settlement takes a
  median of 19 days; a deadline drawn with the board's own settlement times fits as well.
- **Human attention, routed.** In four pieces the meeting needs 134 settlements and almost never decides; routed to two
  holders of each fact, the protocol needs 0.8 and adopts 93% of better designs against 10% of worse ones.
- **Attention.** A reviewer right 70% of the time on the whole design is right about 60% of the time on each of
  four pieces, and a room that hears each other repeats its first speaker.

The advice reverses where a hard deadline binds, where pieces are much simpler than the whole, and where a larger
room raises the attention each reviewer gives.

## What you can vary

The clock is `law` in `bikeshed` and `review_energy`, and the patience mean is `window`. The settlement law is any
Laplace transform passed to `patience_survival`, `laplace_empirical` takes measured times. The price of attention
is the argument of `ri_choice`, and the loafing exponent of `loafing_panel`. The IESG periods are `PERIODS` in
`sections/post4.py`; the Rust periods are in `t49`.
