# Changelog

Releases are tagged `<series-slug>-v<major>.<minor>`. A published experiment changes only by a
dated erratum recorded here, with what changed, why, and which numbers moved.

## correct-in-isolation-v1.0 (2026-11-30)

The release the six *Correct in Isolation* posts rest on, the first archive of the series on its own Zenodo record,
holding the series folder and the shared tools it imports: [10.5281/zenodo.24808325](https://doi.org/10.5281/zenodo.24808325), concept DOI
[10.5281/zenodo.24808324](https://doi.org/10.5281/zenodo.24808324). Later changes to this experiment are dated errata.

## adoption-mechanics-v1.1 (2026-11-30)

The first archive of *Adoption Mechanics* on its own Zenodo record, holding the series folder and the shared tools
it imports: [10.5281/zenodo.24702864](https://doi.org/10.5281/zenodo.24702864), concept DOI [10.5281/zenodo.24702863](https://doi.org/10.5281/zenodo.24702863). Results, figures and numbers
are unchanged from v1.0.

## adoption-mechanics-v1.0 (2026-11-30)

The release the four *Adoption Mechanics* posts rest on, archived on Zenodo as
[10.5281/zenodo.24671150](https://doi.org/10.5281/zenodo.24671150). Later changes to this experiment are dated errata.

### adoption-mechanics

- The experiment behind *Adoption Mechanics* (four parts): one member model for people and agents, with
  sensors, aggregation, hand-off and actuator composed for a running case of 15 reviewers, 3 layers and 4
  approvers (architecture board, engineering manager, security, product); every lever priced on better and worse
  designs, and the achievable region of all 64 combinations; the write-back loop with its non-identification.
  The review can be held by groups that hold unequal evidence and decide apart, and the life of a design records
  where each review ends, including the deaths that cross-communication causes without anyone saying no (the
  decision window, conclusions carried between groups, vetoes multiplying, and the law of triviality, under which
  a design split into simple pieces stalls); the actuator includes the agenda setter, whose one compromise lands
  the status quo in the approvers' hull and ends change. AI enters the same review as an instrument: a model's
  recall of a fact by its position in a long document, calibrated on the published accuracy-by-position of six
  models, read whole or in overlapping parts; an agreement mediator that carries conclusions between groups against
  a difference mediator that pools blind judgments by reliability, in every speaking order; a debate heard before or
  after the vote, single advocates, and critics whose false flags people verify in part, under the condition by which
  a shared input captures the panel; the region of all 81 combinations of instruments; and instruments that share a source, where roles of one model
  prompted differently err together at the floor of that source however many there are, while a check grounded
  in the running system (tests, telemetry, static analysis) is a source of its own; the majority error of a
  correlated panel is computed exactly as well as simulated. In mixed panels, Proposition 5 gives the large-panel law of
  common-mode dilution: agents sharing a blind spot set the chance of adopting a worse design whatever the people know.
  A shared input is weighed against each member's own signal, group by group, so an input can capture some groups of
  a review and not others. The human energy budget runs through the series: a review's settlements form a mesh,
  quadratic in the opinion holders, and the residual protocol reconciles against the machines' reference instead, a
  star, linear in them (Proposition 9), computed exactly beside Part 1's law of triviality. Part 3's framework,
  the Residual Protocol, is computed in its parts: past Part 1's levers only accuracy and the independence of errors
  move a review, and a shared briefing buys less than evidence of one's own; routing to the holders of each fact; a
  machine list blind to the flaw against the questions holders add; and the nearest version of a design every
  approver prefers. 65 sections, 323 unit
  tests, 14 figures, all built from the frozen results (the energy figure is a table drawn in the post), 25 falsification criteria (four testing the Residual Protocol, the framework the series proposes) and a companion page per part.
- Telemetry: a record format for real design reviews (MADR-compatible decisions, agents named by OpenTelemetry's
  GenAI conventions) with its JSON Schema, a standard-library scorer that computes each criterion's statistic with
  the posts' estimators and says which criteria a set of records can test, and agent-panel scoring that reproduces
  Part 2's HELM tiers exactly; synthetic examples only, no review records scored yet.
- Measured on a real review board: the IESG's public ballots in the IETF Datatracker, 2008 to 2024 (T44), stored
  as derived facts only. A blocking objection clears in a median of 19 days and a mean of 52, far wider than an
  exponential; approval falls and time to approval grows faster than in proportion with the objections. Part 4's
  evidence section and F23's status report it.
- Two clocks (Proposition 8, T45): a review against memoryless patience loses the same share per disagreement,
  against a hard deadline it eventually loses faster than any fixed share. Fitted by maximum likelihood, the
  IESG's ballots keep a constant share per objection in every period. A deadline with exponential settlements is
  rejected for 2008 to 2024 and from 2016, but drawn with the measured clearing times a deadline of about 620 days
  fits as well (T60), so the ballots do not say which clock runs. Objections fatal one by one give the same law; the timing of the deaths does not single out
  patience (T44, rows timing), and 142 cleared objections ended in an abstention.
  One objection's clearing time grows in proportion to the objections on the ballot, as one owner settling them
  would make it grow, though harder documents could do the same. A parametric bootstrap (T52) confirms both fits
  on the sparse counts, and the timing test's intervals hold one half.
  The law of triviality and Part 3's energy budget are recomputed under patience (T45, T39), and Proposition 9's
  bound holds under either clock.
- The evidence gathered (Part 4, The Evidence So Far): every measurement behind the series by the stage it tests,
  what it confirms and what it corrects. A second shared factor leaves Proposition 1's floor unchanged at the
  total correlation when every member carries it (Part 2; tested). FALSIFICATION.md gains a field-trial design for
  F20 to F22 and F25: a stepped-wedge rollout by team, randomization within reviews for F25 and F21, blinded outcomes.
- The review record gains `disagreements` and `ended` (decided or stalled), so F23 is testable on ordinary records:
  the scorer fits Proposition 8's two laws by maximum likelihood, as T44 fits the IESG's ballots. A test keeps the
  telemetry README's sample report equal to the scorer's output.
- Stochastic members and the attention budget. Members who choose by logit (quantal response) correct cascades in
  the end (Proposition 2 (ii), T46), too slowly to matter at review size and not past a shared factor; noise
  narrows the blind poll's advantage, and capture by a sharper verdict survives it. The attention budget is derived
  from rational inattention (Proposition 10, T47): precision is attention spent, attending stops one voice earlier
  than the classic cascade (Ali's principle), attention spread thin buys less, and social loafing gives a panel a
  best size. Strategic voting at unanimous gates is computed beside sincere voting (T48). COVERAGE.md maps every
  psycho-social mechanism: modelled, carried by another term, or left out. F24 predicts the attention results.
  Proposition 10 (iv): a room whose members pay for judgment and hear each other repeats its first speaker, so
  pure attention economics makes cascades absorbing, and the laboratory's self-correction needs choice noise too.
- Four parts. The series is rebalanced into four posts; Part 4, *Listen Less, Hear More*, takes the two
  clocks and the IESG's ballots from Part 1, and the energy budget, Steps 6 and 7, attention, health, improvement,
  Monday Morning, the evidence and the psychology map from Part 3; Part 2 takes the write-back. Statements are
  numbered in reading order: Propositions 1 to 3 in Part 1, 4 to 6 in Part 2, 7 in Part 3, 8 to 10 in Part 4;
  criteria F1 to F8, F9 to F13, F14 to F22 and F23 to F25. Each post opens with a reading guide and states the
  sampling error of its simulated shares.
- A second record of engineering design review: the Rust project's design proposals on GitHub (T49), stored as
  derived facts only. Of the routed proposals decided from 2017 to 2024, 58% of the failures closed with no
  recorded decision; acceptance does not fall with the number of teams a proposal reached, a count of importance as
  much as of conversation, so the record cannot test the clock.
- Answers to two external reviews. Vote trading: issues decided together pass as a package whenever the gates
  number at most twice the issues, the best package moving the status quo to the joint hull (Proposition 3 (ii),
  T50), with a small shared gain. The write-back across cohorts with selection: decisive reviews sustain a wrong
  belief until pilots exceed a threshold, a self-confirming equilibrium (Proposition 4 (iii), T51). Proposition 5
  under a midpoint threshold (part (iv)) and the people alone judged by the panel's own rules (T55); the blind poll
  judged at its own gate bar widens the gap (T56). Joint sweeps of every illustrative constant: Part 1's conclusions
  in 100 cases (T53), where the decorrelated panel is the best single lever in 64 and a lossy chain binds first in
  the rest, and the energy budget in 2,000 draws (T54). The HELM residual among pairs from different providers
  (T57). IESG fits checked by parametric bootstrap (T52) and the timing test bounded for censoring between 0.42 and
  0.82 (T58), so the timing does not identify patience; the one-owner reading is hedged against document
  difficulty. The instrument region returns to Part 3, a veto-cliff figure joins Part 1, and Definition 5 states
  when a measured instrument may speak first. The psychology map gains authentic dissent against an assigned devil's advocate
  (Nemeth and coauthors), hierarchy (Greer and coauthors' meta-analysis) and long tenure with not-invented-here
  (Katz and Allen), each carried by an existing term; the loss-aversion weight is set beside a 2024 meta-analysis
  of 607 estimates. The parts are rebalanced: Part 3 is tightened by about two thousand words with no result
  removed, Part 4 is organized around the three prices of attention (time, energy and judgment), and the
  departure-rate criterion moves to Part 4, so the criteria run F14 to F22 in Part 3 and F23 to F25 in Part 4.
- A third review. An instrument heard after the blind vote and pooled by the tally's exact likelihood does at
  least as well as both the room and the instrument heard first (T59), so hearing it first becomes the fallback for a review that
  cannot pool. Proposition 10 (iv) holds without a tie-break, and part (v) shows a cheaper listener still
  attends after the first speaker, the attention reading of routing. Proposition 5 (iv) gains its regime of
  perfect separation; conflicting departures bring back a mesh shrunk by d^2. The clocks chart drops the IESG
  line, whose per-director rate did not match pairs of groups. Exports gather in Part 4. A fourth review: Part 3's summaries,
  ledger, map and F14 now state pooling as the rule and hearing first as the fallback; the capture figure shows the
  pooled reading; Part 4's notation gives W one meaning and lists J; four comparisons become three-row tables.
  A fifth: Proposition 10 (v) proves that a sequence ends at its most attentive member's precision; within each
  post every symbol has one meaning (Proposition 8 counts with K, Proposition 4 (iii) uses zeta and rbar, Part 1's
  dissent direction is chi and its simplex weights omega); pooling is stated as at least as good as either source.
  A sixth: drawn with the IESG's measured clearing times, a hard deadline fits the ballots as well as the
  constant share (T60), so the record no longer rules the deadline out and Part 4 states the limit of the test;
  hand-off candor judged at its own gate bar keeps the same widest gap (T61), and at Part 4's corner about half
  of what carrying the verdict gains at a fixed bar survives at each setting's own bar (T62); Proposition 10's
  public log-odds is Lambda;
  a seventh review: a meeting settling only its disagreeing pairs still stalls in four pieces, on the veto rather
  than the clock, and needs seven to twelve times the protocol's settlements (T63); under louder gates the hand-off's
  loss narrows the gap at each candor's own bar (T64); F23 asks for regular settlements; the HELM residual is stated
  per benchmark (1.25 on MMLU); Proposition 10's headlines name the individual payoff and cite Caplin, Dean and
  Leahy for the invariant posterior; two figures draw Proposition 10's attention curves, precision spread over
  pieces and the best panel size under loafing (T65);
  a full audit: the probing weight is defined in Definition 1 and every proof cites that rule; Proposition 9 (iii)
  compares the clocks only at equal means; Proposition 7 keeps capture and states its cost as a consequence; the
  IESG's ballots are read as deaths holding an open objection, since the board cannot record a no, and the evidence
  summary names the tests that could not decide; dense paragraphs became three-row tables;
  a final review: Definition 2 states the gate rule the simulation evaluates, with the merit scale that puts the
  tally in the switching band's units; Part 4's patience mean is W-bar, leaving w the probing weight series-wide;
  Proposition 3 (ii) names its additive quadratic assumption; the label-noise test and the reading model state
  their limits; three claims tagged as proofs are retagged as fits; Part 3's carried weight is H; the
  energy figure shows adoption of better and worse designs and a stalled meeting as adopting nothing; the routing
  numbers state their assumptions; Wynn, Satija and Hadfield is cited as the ICML 2025 Multi-Agent Systems workshop.
- Measured: pairwise right/wrong counts, overall and within 5 and 10 strata of question difficulty, for Stanford
  HELM Lite MMLU (95 models) and HELM Capabilities GPQA (65) and MMLU-Pro (64); counts only, licence unstated.
  Pooled dependence of errors rises with capability on all three; within difficulty it sits at an
  item-response null except among the strongest pairs, which exceed it; no measured upgrade meets the
  condition under which a better panel becomes a worse one.
- Calibrated: reviewer precision and within-review error correlation against peer review (journal reliability
  meta-analysis; NeurIPS 2014 and 2021 consistency experiments; panel and field experiments), with the running
  case rerun at calibrated constants, with asymmetric precision and negativity-biased herding, and with part of
  the shared error local to each partitioned group.

## Unreleased

### Repository

- Shared checks: `tools/check_all.py` runs every check of every experiment, locally and in continuous
  integration, with each reproduction under two hash seeds; `tools/lint.py` runs ruff with the pinned rules
  (pycodestyle, pyflakes, sorted imports, imports at module top, no import of another module's private name,
  explicit file encodings) and a standard-library fallback; `tools/coverage.py` measures model coverage;
  `tools/check_docs.py` checks every document against the code and the results.
- CONVENTIONS.md sets the standard every experiment follows: one function per closed form and per simulated
  mechanism, constants called from the function that computes them, `math.fsum` for floating-point sums (the built-in `sum`
  only for counts and integers, marked), each random draw written once, recurring parameters named once in a
  module's shared-parameter list, and a
  part page per post that restates its belief, mechanism, law, results, bill and reversal condition.
- Every experiment's SOURCES.md now lists every reference its posts cite: Correct in Isolation's tables were
  rebuilt to match the posts' reference lists after their consolidation, and Capacity in Arrears gained a
  reference list beside its source reading record. CONVENTIONS.md requires both, and the data manifest below.
- Measured inputs carry a manifest (`data/manifest.json`): source, retrieval date, terms, SHA-256, and the
  commands that rebuild them and check a refetch; fetchers pin their source's release and take `--check` and
  `--out`, and sections can be rerun on a refetched copy.
- Each series is archived on its own: a release tag runs the checks and the byte-for-byte reproduction of that
  series (`check_all.py --full --only <slug>`), and only when they pass `.github/workflows/zenodo.yml`, which packs the series
  folder with only the shared tools it imports (`tools/zenodo_release.py`, tested), reruns the series inside the
  archive, and publishes it as a version of that series' Zenodo record; the metadata lives in each
  `experiment.json`, and each release's notes in its series' `RELEASE_NOTES.md`, which become the Zenodo
  version's notes (no notes, no release). `CITATION.cff` carries each series' concept DOI and the DOI of its latest
  release, and the README lists them for each finished series: Adoption Mechanics is
  [10.5281/zenodo.24702863](https://doi.org/10.5281/zenodo.24702863). Only the first release, adoption-mechanics-v1.0,
  went through Zenodo's GitHub integration, as an archive of the whole repository.
- Releases refuse to publish twice: before creating anything, `tools/zenodo_release.py` lists the account's
  depositions and stops if the version is already there, published or as a draft, or if the series has a record but
  no `record_id`. It was added after `correct-in-isolation-v1.0` was published twice, as records 24805569 and
  24808325 with the same archive; the series references 24808325.
- A development container (`.devcontainer/`) with every tool the checks use, so TLC and P run instead of being
  skipped; TLA+, P and .NET build output kept out of version control.

### correct-in-isolation

- The experiment behind *Correct in Isolation* (six parts, November and December 2026): the simulations and
  closed forms of the five seams and the whole, 135 sections, 482 unit tests, 39 figures, TLA+ models of each
  seam's formal side (5) and P models of three, a companion page per part with its bill and reversal condition,
  the claim map, 74 falsification criteria, measured inputs from four public sources (Azure virtual-machine and Functions traces, the Kubernetes 5,000-node load test, the 1,000 most starred Helm charts) with their fetchers and manifest, a cluster kit that replays Parts 3 to 5 on the released Kubernetes API server, the assumptions, a notation page and a field guide, and
  `audit/seam_audit.py`, which runs the five whole-system tests on a cluster's own objects, with its input format
  and two tested example inputs. Every code folder has an index that links each file, and a test keeps it so.

### capacity-in-arrears

- The experiment behind *Capacity in Arrears* (four parts, October 2026): the port of the Kubernetes v1.34.0
  replica calculation with its upstream test cases, the simulations of the scaling loop, the backlog loop, the
  setup-time farm and the overload study, 49 sections, 34 unit tests, 24 figures, a companion page per part,
  the claim map, 14 falsification criteria and the cluster kit.
