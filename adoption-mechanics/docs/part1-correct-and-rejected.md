# Part 1: Correct, and Rejected

Companion to [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/).
The post states the argument; this page shows where each number comes from and how to change the inputs.
Layer tags follow the blog: **Bound** (proof or source), **Fit** (reading or approximation), **Estimate**
(simulation or measurement).

## The question

A research group brings a successor design that is better than the incumbent, and the organization reviewing
it is competent and acts in good faith. Which mechanisms reject it anyway, how much does each one cost on
better and worse designs, and in what order should they be switched off?

## The belief

A correct design that is argued well enough will be adopted, and when it is not, someone behaved badly:
politics, ego, inertia. The belief makes rejection a failure of character, so the remedy it offers is a better
argument or better people.

## The mechanism, as the code runs it

The running case is one review: 15 members in 3 reporting layers and 4 approvers with a veto (architecture board,
engineering manager, security, product); site reliability's release check comes after the decision and is not
modeled. [`model/pipeline.py`](../model/pipeline.py) composes four stages, and every run is made on a
better design and on a worse one, whose champion still argues for it.

- **Sensors.** Each member's signal about the design is right with probability 0.7, and members' errors
  correlate at 0.25 through one shared factor ([`model/sensors.py`](../model/sensors.py)).
- **Aggregation.** Members vote in order, each following the lead once it outweighs their own signal
  ([`model/cascades.py`](../model/cascades.py)). The champion speaks first or stays silent; a blind poll
  replaces the sequence when that lever is applied. Who speaks at all is the career plane of
  [`model/career.py`](../model/career.py), whose endorsement term is signed by the direction of the dissent.
- **Hand-off.** The verdict's margin crosses 3 layers, each keeping 0.85 of its amplitude.
- **Actuator.** The spatial test: every gate must prefer the design to the status quo in a plane of concerns
  ([`model/actuator.py`](../model/actuator.py)). Then the evidence test: the relayed evidence plus each gate's
  noise must clear the adopt threshold of a hysteresis band set by a switching cost of 0.2 and loss aversion of
  2.25, which can weight trailing periods or the cost of leaving the status quo.

- **Groups that decide apart.** `group_review` holds the review in groups with their own share of the
  evidence (a pilot team at precision 0.8, two groups at 0.65) and a frame local to each room; a design any group
  does not favor stops there. With `carry`, each group hears the earlier groups' conclusions first.
- **Where designs die.** `stage_fates` records where each review ends: the team review, the hand-off (the
  unweakened verdict would have convinced every approver, the relayed one does not), the approvals, or adopted.
  `review_traces` keeps every draw of those same reviews, vote by vote, so any single review can be inspected (T28); the figure shows where all of them end (T26).
- **The agenda setter.** `setter_proposal` gives the change a gate proposes when it sets the agenda: the point of
  the win-set closest to its priorities, which lies in the approvers' hull, so one compromise ends change (T5).
- **Too many conversations.** `window_survival` (pairwise disagreements settled one at a time within a 13-week
  window), carried conclusions in `group_review`, `veto_crowding` (extra groups holding a veto) and `bikeshed`
  (the law of triviality: a design split into simple pieces draws opinions from everyone) give the four deaths
  without a no (T27).

Each adoption probability comes from 20,000 simulated reviews, so its standard error is at most 0.0035 (T9).

## The laws

- **Bound. Definition 1.** The member: a bounded binary signal, an action in order, and a payoff of accuracy,
  immediate conformity, reputation over a horizon, loss aversion at the status quo and a career position, with
  instability and the faithfulness of stated reasons. People and agents differ only in the values.
- **Bound. Definition 2.** Adoption is the spatial test, 0 or 1, times the probability that the relayed
  evidence clears every threshold; only the spatial test multiplies the rest.
- **Bound. Definition 3.** A review's operating point: its probabilities of adopting a better and a worse
  design; the achievable region and its frontier (T18).
- **Bound. Proposition 1.** The majority floor of a correlated panel (T2), Vasicek's limit, stated for a panel
  by Li and Hai.
- **Bound. Proposition 2.** The share of runs that end in a wrong cascade with binary signals of precision q,
  (1 - q)^2 / (1 - 2q(1 - q)) (T3), from the model of Bikhchandani, Hirshleifer and Welch; and (ii), with logit
  choice of any finite precision, read by later members, the public belief converges to the truth: no cascade is
  permanent (T46; stochastic.logit_runs), as Goeree and coauthors found in the laboratory.
- **Bound. Proposition 3.** The veto cliff and absorption with Euclidean preferences (T5), Tsebelis's win-set;
  with other strictly convex preferences the cliff is the gates' Pareto set. Part (ii), vote trading: issues decided
  together pass as a package whenever the joint status quo is outside the joint hull, which with no more gates than
  twice the issues happens almost surely; the best package moves it to the nearest hull point (T50;
  actuator.package_gain).
- **Fit.** The hysteresis band's growth with the switching cost (T6), quoted as a trend between two cadences.

## The results

| What | Value | Section |
|---|---|---|
| Widest gap at its own bar: sequence, blind poll | 0.5590, 0.6008 | T56 |
| Widest gap at its own bar, candor 0.75, 0.85, 0.95 | 0.5600, 0.5590, 0.5616 | T61 |
| Joint sweep, 100 cases: silence costs more in sequence; six levers widen the gap; decorrelation best single lever | 1.00, 1.00, 0.64 | T53 |
| Package passes with every issue trapped: 4 gates and 2 issues, 5 and 2, 6 and 2; median shared gain, running case | 1.0000, 0.7840, 0.5690; 0.0061 | T50 |
| Independent opinions in 15 members at correlation 0.25: scores; votes | 3.333; 4.842 | T1 |
| Majority floor at error 0.30, correlation 0.25 | 0.1471 | T2 |
| Wrong cascades at precision 0.7: myopic, probing 1.0 | 0.1560, 0.0703 | T3 |
| Endorsed senior: dissent for the successor; in the incumbent's defence | -0.530; +2.170 | T4 |
| Adoption threshold at cost 0.2: loss on trailing periods; loss on the switch | 0.1771; 0.2681 | T6 |
| Reviews of a better design ending in the team review: groups apart, one room | 0.5378, 0.2217 | T26 |
| Decides within a quarter at a week per pair: 5, 6, 7 groups | 0.8342, 0.3249, 0.0250 | T27 |
| Wrong public belief after 30, 100, 400 noisy members (error 0.1) | 0.1417, 0.0955, 0.0540 | T46 |
| Fifteen members wrong in order and blind, no noise and error 0.1 | 0.2371, 0.0496; 0.1922, 0.0982 | T46 |
| Three and six unanimous gates adopt a worse design: sincere, strategic, logit (0.1) | 0.0270, 0.0007; 0.1406, 0.1863; 0.1813, 0.1286 | T48 |
| Design passes every approver with 1, 2, 4, 6 extra vetoes | 0.5613, 0.3115, 0.0950, 0.0270 | T27 |
| Law of triviality, design passes whole, in 2, 4, 8 pieces | 0.7387, 0.3527, 0.0003, 0.0000 | T27 |
| Adoption threshold at cost 0.2 against the Marshallian trigger, at steps 1.0, 0.1 and 0.03 | 17.4, 9.0, 5.1 times | T6 |
| Two and five partitioned groups diverge, 0.12 of the correlation local to each | 0.2997, 0.6629 | T10 |
| Mean net endorsement share the gates read: sequence, blind poll | 0.5308, 0.4006 | T10 |
| Interaction of an early silence with cascades | +0.0303 to +0.1521 | T8 |
| Gap alone: poll, champion; together | 0.3962, 0.4619; 0.4186 | T16 |
| All six levers: better and worse design | 0.7085 and 0.0698 | T18 |
| Region under six alternative settings: widest gap always includes decorrelation | see rows | T20 |
| The energy bill of the meeting, settlements whole and in 2, 4, 8 pieces | 4.20, 23.76, 134.40, 758.10 | T39 |

![The four gates' ideal points, their hull, the changes all four prefer from a status quo outside it, and the status quo inside it](../figures/cliff.svg)

*The veto cliff (Proposition 3, T5). From a status quo outside the gates' hull, the changes all four prefer form the blue lens, and the design lies in it. Move the status quo inside the hull and the lens is empty: every direction moves it away from some gate, and no evidence about the design changes that.*

![How often a review adopts a better and a worse design, today, with each lever alone, with all six, and with the status quo inside the hull](../figures/frontier.svg)

*What each choice buys (T18). Blue is how often a review adopts a better design, red how often it adopts a worse one, and the dotted lines mark today's 72% and 20%. Five levers move both dots the same way. Only the decorrelated panel moves them apart, which is why every widest gap includes it. All six together keep a better design near 71% and cut a worse one to 7%. With the status quo inside the approvers' hull, nothing passes.*

![Where reviews of a better and a worse design end, in four settings: the team review, the hand-off, the approvals, or adoption](../figures/lifecycle.svg)

*Where designs die (T26). Each bar is all the reviews of one design: gray is where the team review stopped it, orange the managers' hand-off, purple the approvals, and the end of the bar is adoption. Most failures end in the team review. With groups deciding apart, 54% of reviews of a better design stop there. The approvals stop a design only when the status quo sits among their priorities, and then they stop every one, better or worse.*

The post's step-through of the gates draws the ideal points, status quo positions and gate removal printed by
T5.

## Calibration

The sensors and the aggregation stage are calibrated against scientific peer review, the closest public analogue
(T22, [`model/calibration.py`](../model/calibration.py)). Journal peer review's mean reliability, 0.34, implies a
reviewer right 70% of the time. The NeurIPS consistency experiments, in which two committees reviewed the same
papers, imply a shared within-committee error that gives a latent error correlation of 0.23 to 0.32. The model
reproduces the observation of Pier and six coauthors that discussion raises agreement within panels and lowers it
between them. T23 reruns the running case with the field corrections (sharper rejection, negativity bias); the
conclusions hold.

The hand-off and the gates remain illustrative.

## The bill, and when the advice reverses

- **Sensors.** The widest gap needs the decorrelated panel in every setting tried, and all but one frontier point includes it.
- **Aggregation.** A champion speaking first into a sequence raises adoption of a worse design from 20% to 38%.
- **Hand-off.** From a candor of 0.95 to 0.75, adoption of a better design falls from 76% to 54%.
- **Conversations.** Seven groups decide within a quarter under 3% of the time, and a design split into four simple pieces almost never passes.
- **Actuator.** Zero adoptions inside the hull, under every combination of the other levers.

**When the advice reverses.** The advice of this post is to read a review as a pipeline, check the gates first, and choose levers on both kinds of design. It reverses for a review with a single decider and no gates, where the actuator is the verdict itself and the stages that read evidence are all that remain.

## What you can vary

Every constant of the running case is a field of `Committee` in [`model/pipeline.py`](../model/pipeline.py),
and T10 sweeps six of them one at a time, on a better and a worse design. The career plane's two constants are
swept in T4. The levers of the region are listed in `FRONTIER_LEVERS` in `sections/post2.py`. Change a value,
run `python3 reproduce.py T18`, and compare with the frozen output.
