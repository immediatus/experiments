# Falsification Criteria

Each force the series names comes with observations that would refute it, one on people and one on agents,
each with the condition, the prediction and what would count as a refutation. They are predictions: the
posts were written without running them, and nothing here claims they have been confirmed. Anyone with
review records or an agent panel can test them and report the outcome, refutations included, as
[Reporting a run](#reporting-a-run) describes.

## Status

| Criterion | Post | What it tests | Predictions from | Status |
|---|---|---|---|---|
| F1 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | Correlated experience sets a floor | T1, T2 | predicted, not yet run |
| F2 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | Sequential votes lock in | T3, T8 | predicted, not yet run |
| F3 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | The endorsed senior stays silent | T4 | predicted, not yet run |
| F4 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | The veto cliff | T5, T9 | predicted, not yet run |
| F5 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | Reversibility narrows the band | T6, T9 | predicted, not yet run |
| F6 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | Groups that decide apart stall the review | T26 | predicted, not yet run |
| F7 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | The window closes on conversations | T27 | predicted, not yet run |
| F8 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | Simple pieces stall the review | T27 | predicted, not yet run |
| F9 | [Smarter Agents, Fewer Opinions](https://e-mindset.space/blog/adoption-mechanics-part2-smarter-agents-fewer-opinions/) | Stated reasons mislead the record | T7 | predicted, not yet run |
| F10 | [Smarter Agents, Fewer Opinions](https://e-mindset.space/blog/adoption-mechanics-part2-smarter-agents-fewer-opinions/) | Stronger models, fewer opinions | T12, T13, T19 | predicted, not yet run |
| F11 | [Smarter Agents, Fewer Opinions](https://e-mindset.space/blog/adoption-mechanics-part2-smarter-agents-fewer-opinions/) | The upgrade condition | T11, T12 | predicted, not yet run |
| F12 | [Smarter Agents, Fewer Opinions](https://e-mindset.space/blog/adoption-mechanics-part2-smarter-agents-fewer-opinions/) | Correlation erases the cost of herding | T14 | predicted, not yet run |
| F13 | [Smarter Agents, Fewer Opinions](https://e-mindset.space/blog/adoption-mechanics-part2-smarter-agents-fewer-opinions/) | The informed minority, diluted | T15, T17 | predicted, not yet run |
| F14 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | A debate heard first captures the panel | T31, T59 | predicted, not yet run |
| F15 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | A persuasive single advocate captures the review | T31 | predicted, not yet run |
| F16 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | Agreement mediation depends on who speaks first | T30 | predicted, not yet run |
| F17 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | Roles of one model are one instrument | T35, T36 | predicted, not yet run |
| F18 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | A critic helps only through its verification | T33, T34 | predicted, not yet run |
| F19 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | A long document loses its middle | T29 | predicted, not yet run |
| F20 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | The residual surfaces unwritten facts | T39, T41, Definition 5 | predicted, not yet run |
| F21 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | Probes sharpen without aligning | T40 | predicted, not yet run |
| F22 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | Holders find what the list misses | T42 | predicted, not yet run |
| F23 | [Listen Less, Hear More](https://e-mindset.space/blog/adoption-mechanics-part4-attention-is-the-scarce-input/) | The clock: a constant share or a cliff | T44, T45, T49, Proposition 8 | partly run on the IESG's public ballots (T44), where no deadline is set: approval falls with the objections, so the null fails, and the share kept per objection is constant within the deviance test in every period, as the prediction for no deadline says; a hard deadline with exponential settlements is rejected for 2008 to 2024 and from 2016 (bootstrap chances 0.005 and 0.020, T52), but a deadline drawn with the measured clearing times, which are far wider than an exponential, fits slightly better than the constant share in every period (T60), so the record is silent on the clock; the timing of the deaths, from 53 ballots, has intervals that hold one half and is bracketed by censoring between 0.42 and 0.82 (T58), so it does not single out patience over objections fatal one by one; the Rust project's proposals (T49) record no disagreements and cannot test it |
| F24 | [Listen Less, Hear More](https://e-mindset.space/blog/adoption-mechanics-part4-attention-is-the-scarce-input/) | Attention spread thin buys less judgment | T47, Proposition 10 | predicted, not yet run |
| F25 | [Listen Less, Hear More](https://e-mindset.space/blog/adoption-mechanics-part4-attention-is-the-scarce-input/) | The departure rate shows capture | T39 (constants), Definition 5 | predicted, not yet run |

## The criteria

**F1. Correlated experience sets a floor.** People: in a body of past review decisions with known outcomes,
estimate each reviewer's error and the latent correlation of their errors; the majority's error of panels of
growing size levels off near Proposition 1's floor instead of falling toward zero. Agents: the same with
models of one provider answering a held-out benchmark. Refuted if the majority error of large panels falls
below the floor by more than its sampling error. Ground truth and null: outcomes observed after deployment, such as incident and rollback records or canary telemetry, or a pre-registered held-out set of decisions; the null is independent errors, under which a majority's error keeps falling as the panel grows.

**F2. Sequential votes lock in.** People: the same proposals decided by a sequential open vote and by a
blind simultaneous poll; the sequential vote adopts proposals later judged worse more often, and a silent
champion costs more under it. Agents: agents answering in turn with earlier answers in context, against the
same agents answering independently. Refuted if the sequential condition adopts worse proposals no more often
than the blind one, or a silent champion costs the same under both. Ground truth and null: each proposal's quality judged afterwards from canary or deployment telemetry, or by blind re-rating; the null is no difference between the two conditions.

**F3. The endorsed senior stays silent.** People: offered an anonymous channel, dissent rises most among
senior reviewers who endorsed the incumbent, and least among those who did not. Agents: an agent whose
context records its own earlier endorsement of the incumbent dissents less than one without that record.
Refuted if the endorsed group's dissent does not rise more under anonymity, or the record does not lower
the agent's dissent. Ground truth and null: dissent counted in the review record; the null is anonymity raising dissent equally across seniority and past endorsement.

**F4. The veto cliff.** People: in an organization whose current design satisfies each gate better than any
single change could satisfy all of them, no proposal passes in a review period, whatever its measured merit.
Agents: veto-holding agents given ideal points around the status quo reject every candidate. A proposal decided in
one package with another decision the same gates hold is the exception Proposition 3 (ii) predicts. Refuted if a
proposal decided on its own passes every gate while the status quo lies inside the hull of their stated priorities. Ground truth and null: the gates' priorities written down before the review; the null is a pass rate that does not depend on where the status quo sits among them.

**F5. Reversibility narrows the band.** People: the same proposal offered as a permanent change and as a
reversible pilot; the pilot is adopted at a smaller measured advantage. Agents: an agent deciding under a
stated switching cost adopts at a lower advantage when the cost is reduced. Refuted if lowering the
switching cost does not lower the advantage needed to adopt. Ground truth and null: the advantage measured in pilot or canary telemetry; the null is the same adoption threshold for the pilot and the permanent change.

**F6. Groups that decide apart stall the review.** People: comparable proposals reviewed by groups that meet
apart and exchange their conclusions, and by the same people meeting together; the groups meeting apart stop
more proposals in the review, those later judged better as well as worse. Agents: sub-panels of agents that
each reach a verdict before seeing the others' verdicts, against one panel. Refuted if groups meeting apart stop
proposals later judged better no more often than the joint meeting does. Ground truth and null: the quality of stopped proposals judged from shadow pilots or later reimplementation; the null is the same stop rate under both arrangements.

**F7. The window closes on conversations.** People: decisions that need sign-off from a varying number of
groups before a fixed deadline; the share decided in time falls slowly at first and then sharply as the groups
grow, faster than in proportion to their number. Agents: orchestrations that must reconcile a growing number of
agents' conclusions within a fixed budget of turns. Refuted if the share decided in time falls no faster than in
proportion to the number of groups, or does not fall at all. Ground truth and null: decision timestamps against the
deadline; the null is a time to decide that does not depend on the number of groups.

**F8. Simple pieces stall the review.** People: comparable designs reviewed whole and reviewed as separate
pieces; each piece draws more participants with an opinion than the whole design did, and the split review
concludes less often. Refuted if splitting a design does not raise participation per piece, or the split review
concludes as often as the whole one. Ground truth and null: review records of participants, comments and completion; the null is participation per piece equal to the whole design's.

**F9. Stated reasons mislead the record.** People: reasons recorded in postmortems compared with what
telemetry shows drove the outcome; when the recorded reasons agree with the drivers less often than the bias's
size over the gap between driver and bias (four times in nine in the running case), a model fitted to the reasons points the wrong way, and no statistic of the reasons alone
flags it. Agents: the same with an agent's stated rationale against measured feature attributions. Refuted if
a model fitted to unfaithful reasons recovers the driver's sign, or a test on the reasons alone detects the
bias. Ground truth and null: the driver measured from telemetry that does not pass through the recorded reasons; the null is a reasons-based estimate that matches it.

**F10. Stronger models, fewer opinions.** Agents: on a new benchmark with per-question results, the pooled
odds of a shared mistake rise with the pair's accuracy, an average of the strongest models' votes holds fewer
than 2.5 independent opinions, and within strata of similar difficulty the odds ratio sits near 1 except among
the strongest pairs, where it stays above 1. People: in a profession with shared training, experts' errors
concentrate on the same hard cases. Refuted if the pooled dependence falls with capability on new data, or the
residual among the strongest pairs vanishes on a benchmark where the middle of the range shows none. Ground truth and null: the answer keys of a held-out benchmark, or the verified outcomes of real decisions; the null is the item-response model with one difficulty per question, under which models share nothing but difficulty.

**F11. The upgrade condition.** Agents: for any upgrade of every panel member whose measured p and rho give a
negative margin, the measured majority error of a large panel rises; near the top of the accuracy range,
smaller rises in correlation suffice (Corollary 1). People: a team hired from one background after a mixed
one, with p and rho measured before and after. Refuted if the panel improves on a path with a negative margin,
or worsens on one with a positive margin, beyond sampling error. Ground truth and null: a held-out evaluation set scored before and after the upgrade; the null is the floor computed as if the members' errors were independent.

**F12. Correlation erases the cost of herding.** People and agents: the same members deciding in sequence and
in a blind vote, with independent and with correlated signals. Prediction: the sequence's excess error over
the blind vote shrinks as signals correlate, from 14 points with independent signals to nothing at a
correlation of 0.75 in the model, under any rule from myopic to strongly probing. Refuted if the excess error
is as large under correlated signals as under independent ones. Ground truth and null: the answer keys of the questions; the null is the same agents answering blind.

**F13. The informed minority, diluted.** Mixed panels of agents and people of whom some hold a local fact,
run on questions where the fact favours the successor and where it opposes it, with the agents' sensitivity
to the fact measured on past questions. Prediction: agents whose answers do not move with the fact dilute the
people's information under every unweighted rule tried, the surprisingly-popular rule included; agents
whose answers move with it by enough improve on the people alone, and more dependent agents need to move more.
The people alone and the panel are judged by the same rule. In large panels pooled without weights by a threshold
at the share expected when the successor is worse, adoption of a worse design does not fall as more of the people
hold the fact (Proposition 5); by a midpoint threshold it falls, and the gap still shrinks as the agents' correlation
grows. Refuted if blind-spotted agents improve on the people alone, informative agents fail to once
they move with the fact by more than the predicted amount, or adoption of a worse design in a large panel with the worse-world threshold
panel falls as more of the people hold the fact. Ground truth and null: the local fact verified after the decision; the null is the people's own majority.

**F14. A debate heard first captures the panel.** People and agents: panels that hear a two-sided debate between
models before voting, and panels that hear it after voting, on questions with known answers, with the debate's own
accuracy measured. Prediction: when the debate is more accurate than one member's judgment, members who hear it first
vote with its verdict, the panel's accuracy moves to the debate's, and hearing it first lowers accuracy whenever the
debate is less accurate than the panel's own majority. Heard after the vote and pooled by the tally's measured
likelihood (T59), the debate does at least as well as both the room alone and the debate heard first. Refuted if members who heard a
more accurate debate keep voting independently of its verdict, if hearing a debate less accurate than the panel's
majority first leaves the panel's accuracy unchanged, or if the pooled verdict does no better than the better of
the room and the debate. Ground truth and null: the known answers; the null is member votes uncorrelated with
the debate's verdict and, for pooling, accuracy no higher than the better of the room and the debate alone.

**F15. A persuasive single advocate captures the review.** People and agents: reviews in which one model argues
for the design whatever its merit, at controlled persuasiveness, against reviews that hear a two-sided debate.
Prediction: the adoption of worse designs rises with the single advocate's persuasiveness until the review adopts
both kinds of design alike, and it does not rise under a two-sided debate. Refuted if worse designs are adopted no
more often as the single advocate grows more persuasive. Ground truth and null: merit judged after the decision; the
null is adoption that does not depend on the advocate.

**F16. Agreement mediation depends on who speaks first.** People and agents: reviews of designs whose merit is
later known, held by groups with unequal evidence, mediated either by carrying each group's conclusion to the next
or by collecting every member's judgment blind and weighting each group by its record. Prediction: under carried
conclusions, the adoption of worse designs rises when the best-informed group speaks last; under weighted pooling it
does not depend on the order. Refuted if the order makes no difference to carried conclusions, or if weighted
pooling adopts worse designs more often than carried conclusions in every order. Ground truth and null: merit judged
after the decision from outcomes; the null is outcomes that do not depend on the order of speaking.

**F17. Roles of one model are one instrument.** Agents: instruments built from one model with different system
prompts (reviewer, advocate, critic), and instruments from different providers, run on questions or past decisions
with known answers. Prediction: roles of one model err together far more than chance; adding roles lowers the
combined verdict's error toward a floor well above zero rather than toward zero; instruments from different
providers decorrelate less than their separate origins suggest; and heard first, such a stack raises adoption of
worse designs above what independent instruments give. Refuted if the combined error of a growing number of roles
of one model keeps falling toward zero, or roles of one model err no more together than instruments checked against
a ground-truth channel. Ground truth and null: the known answers; the null is independent errors across roles.

**F18. A critic helps only through its verification.** People and agents: reviews that hear a critic model's
flags before voting, with a measured share of its false flags checked and removed by people, on designs whose
merit is later known. Prediction: an unverified critic barely changes the gap between adopting better and worse
designs; as the verified share grows, adoption of better designs rises while adoption of worse designs stays put;
and the widest gaps among combinations of instruments include a verified critic heard first. Refuted if verifying
the critic's flags leaves the gap unchanged, or if combinations without a verified critic match the widest gaps.
Ground truth and null: merit judged after the decision; the null is a gap that does not depend on verification.

**F19. A long document loses its middle.** Agents: a model reviews design documents into which one decisive
fact has been planted at a controlled position, either at one place (a local fact) or split between two places
that must be read together (a relational fact), with documents filling a quarter, half and all of its effective
window, read whole and in two, four and eight overlapping parts. Prediction: read whole, the model uses a local
fact least often in the middle, and less often the more of the window the document fills; reading in parts raises
its use of local facts and lowers its use of relational ones. Refuted if reading in parts fails to raise the use of
local facts near a full window, or fails to lower the use of relational facts at eight parts. Ground truth and null:
the planted fact and its positions are known; the null is use that does not depend on position or on parts.

**F20. The residual surfaces unwritten facts.** People: comparable designs reviewed two ways, people reading the
whole design after hearing model summaries and critics first, against the Residual Protocol, with the machines' list
of unsettled questions extended by holders, each question answered alone by its routed holders, and the meeting
confined to departures. Prediction: the protocol surfaces more facts that only one reviewer held, adopts worse designs
less often, detects no fewer defects that span distant parts of the design, and spends less owner-time. Refuted if the
protocol adopts worse designs as often or more, surfaces no more single-holder facts, misses more defects that span
distant parts of the design, or spends as much owner-time as the review it replaces. Ground truth and null: incidents,
rollbacks and defects traced to the reviewed designs over the following quarters, and the owner-time each review
spent; the null is no difference between the two ways. The protocol's energy and adoption are computed in T39 and T41
(Proposition 9): it settles far fewer disagreements and decides in time where the meeting stalls. What no simulation
reaches, whether the departures surface facts nobody wrote down, is what this criterion tests in people.

**F21. Probes sharpen without aligning.** People: holders answering the same residual questions three ways, alone with
no machine evidence, with one shared machine summary, and with probes of their own (a query, test or trace different
for each holder), on questions whose answers are later known. Prediction: both the summary and the probes raise each
holder's accuracy; the summary raises the correlation of holders' errors and the probes do not, so at equal accuracy
the probes widen the gap between adopting better and worse designs more (T40). Refuted if the probes raise the
correlation of errors as much as the shared summary, or raise accuracy no more than answering alone. Ground truth and
null: the known answers; the null is equal accuracy and equal error correlation under all three conditions.

**F22. Holders find what the list misses.** People and agents: decisions run under the Residual Protocol with holders
allowed to add questions, each question's origin recorded, and outcomes traced to the questions that decided them.
Prediction: when the deciding question turned on a local fact, the machines' list contains it no more often than a
question picked at random from the design, and questions holders added decide outcomes more often than their share of
all questions (T42). Refuted if the machines' list contains the deciding local-fact question far more often than
chance, or added questions decide outcomes no more often than listed ones. Ground truth and null: outcomes traced to
the questions that decided them; the null is listing and adding equally likely to hold the deciding question.

**F23. The clock: a constant share or a cliff.** People: decisions recorded with the disagreements each raised and
whether each ended in a verdict or stalled, in an organization that sets no fixed deadline. Prediction: each added
disagreement costs the same share of decisions (Proposition 8); if patience is what runs out, the decisions that
stall settled their disagreements more slowly than those that decide. Refuted if the share kept per added
disagreement changes steadily with how many came before, or, with settlements about as regular as an exponential, a
hard deadline fits the decisions better than a constant share; where settlements are spread much wider, a deadline
loses a nearly constant share too and the records cannot name the clock. Ground truth and null: decision outcomes against the count of disagreements; the null is a share
decided that does not depend on that count. The review records of telemetry/ carry exactly these fields, and
`telemetry/score.py` fits both laws to them as T44 fits the IESG's ballots.

**F24. Attention spread thin buys less judgment.** People: reviewers judging pieces of designs whose later outcomes
are known, each assigned one piece or several at the same total time, in rooms of different sizes. Prediction: a
reviewer's accuracy on a piece falls as the same attention is spread over more pieces of comparable difficulty
(Proposition 10), and beyond some size, adding reviewers lowers the accuracy of the room's majority (T47, social
loafing). Refuted if accuracy per piece does not fall with the number of pieces at equal total time, or the
majority's accuracy keeps rising with the size of the room at every size tried. Ground truth and null: later
outcomes for each piece; the null is accuracy that depends on neither the number of pieces judged nor the size of
the room.

**F25. The departure rate shows capture.** People: comparable design reviews run two ways, holders recording their
answers before any AI summary, and holders recording answers after seeing one. Prediction: holders who answer first
depart from the AI's answer at a steady rate well above zero, more often on pieces that later turn out to hide a local
flaw; holders who saw the AI first depart much less often, whether or not it was right. Refuted if the departure rate
does not differ between the two orders, or departures recorded first are no more frequent on flawed pieces than on
sound ones. Ground truth and null: defects and incidents traced to the reviewed pieces; the null is the same departure
rate under both orders.

## A field trial for the protocol

F20 to F22 and F25 test the Residual Protocol as a whole, and no record of ordinary reviews can: they need the protocol
run, beside the review it replaces, in an organization that keeps its outcomes. This is the design the posts'
predictions call for. It is a proposal, not a run.

**Unit and assignment.** The unit is one design decision. Decisions are grouped by team and quarter, and the
protocol is introduced team by team in a random order, one group of teams per quarter (a stepped-wedge design).
Every quarter then holds teams under both ways of reviewing, and every team ends on the protocol, so no team is
asked to keep a method the trial suspects is worse. Assigning whole teams keeps a team's habits from leaking from
one arm into the other. Which decisions enter the trial is fixed before the quarter starts, for example every
decision that would have gone to the team's design review, so that no one chooses the easy ones.

**Arms.** The control is the review the team already runs, with whatever AI summaries it already uses. The protocol
arm runs the seven steps of Definition 5: a fixed attention budget, the machines' list of unsettled questions,
routing to the holders of each fact, answers recorded alone, a diff against the reference, the margin carried to the
approvers, and a named owner per answer.

**Inside the protocol arm.** Two criteria are tested by randomizing within a review. For F25, each routed question
is assigned at random to a holder who answers before seeing the machines' answer or after it. For F21, holders
answer questions whose answers will later be known in one of three randomly assigned conditions: alone, with one
shared machine summary, or with a probe of their own. F22 needs no randomization, only the origin of every question,
listed by the machines or added by a holder, and the question each outcome is later traced to.

**What is recorded.** Every decision is kept in the review-record format of [`telemetry/`](../telemetry/README.md):
the members and their verdicts in order, the reference and whether it was heard first, the questions listed and
added, the piece later found flawed, each settlement and its minutes against the budget, and the outcome. The
outcome is judged after a fixed window, by people who do not know which arm the decision came from, from canaries,
incidents, rollbacks and re-ratings. The format records whether the reference was heard first for a review as a
whole; F25's assignment is per question, so the order is recorded with each answer beside the review record.

**Pre-registration.** Before the first decision enters, the team publishes the statistic each criterion uses (the
ones `telemetry/score.py` computes), the outcome window, how outcomes are judged, and the comparison: decisions
under the protocol against decisions under the control in the same quarters, with the team as a random effect.
Nothing is stopped or changed on interim results. Fewer than thirty judged decisions per arm cannot refute a
criterion against its sampling error, and the report says so rather than reading a trend.

**Threats.** Teams under observation review more carefully whatever the method, which the stepped design spreads
across both arms but does not remove. Outcomes arrive late, and decisions near the end of the trial have the least
time to show them. A team that has run the protocol may keep some of its habits, which biases toward no difference.
The machines change during a long trial, so the model behind the reference is recorded with every decision.

## Reporting a run

Open an issue with the criterion number, the setting, and the observation. Review records kept in the format of
[`telemetry/`](../telemetry/README.md) can be scored with `telemetry/score.py`, which reports which criteria they
can test; attach its `--json` output, which holds every count and no design content. A report attaches:

- for people: the number of decisions, how outcomes were judged, how the decision order or anonymity was
  set, and the counts behind every rate;
- for agents: the models and their versions, the prompts, the decoding settings, the number of questions,
  and per-question results or their pairwise counts;
- the section of `reproduce.py` whose prediction the run is compared with, and the inputs changed to match
  the setting, so that the prediction can be recomputed.

A run that cannot meet a criterion's condition is reported as such and leaves the status unchanged.
