# telemetry/

The series' predictions about reviews come from a model, calibrated against published measurements but not
yet checked against design reviews themselves. This folder is the instrument for checking them: a record of
one real review that a team can keep alongside its decision records, and [`score.py`](score.py), which reads
the records and computes each falsification criterion's statistic with the same estimators the posts used. It
needs nothing beyond Python's standard library.

It answers three gaps an outside review named: no field data, no independent replication, and no common way to
measure. A team that records its reviews in this format produces field data; two teams that do produce numbers
that can be compared; and a run reported against [FALSIFICATION](../docs/FALSIFICATION.md) is an independent
replication, whatever it finds.

## What to record

One record per decision. [`review-record.schema.json`](review-record.schema.json) states every field for JSON
Schema tools; [`score.py`](score.py) checks the same rules and names each problem it finds.

| Field | What it holds | Criteria it serves |
|---|---|---|
| `id`, `title`, `date`, `madr` | The decision, with a link to its decision record if the team keeps MADR files | all |
| `adopted` | Whether the design was adopted | all |
| `order` | `blind`: verdicts written before any is heard; `sequential`: given in turn, each hearing the earlier ones | F2 |
| `anonymous` | Whether dissent could be given without a name | F3 |
| `members` | Pseudonyms, `kind` person or agent, and optionally `senior`, `endorsed_incumbent`, `gate`; an agent's identity under `gen_ai` | F1, F3 |
| `verdicts` | Each member's `adopt` or `reject`, its `phase` (blind or open) and `position` in the order spoken | F1, F2, F3, F25 |
| `reference` | A machine verdict: its `source` (model, debate, advocate, mediator, critic), its verdict, and whether it was `heard` first or recorded after the blind verdicts | F14, F15, F25 |
| `listed`, `added`, `flaw` | The pieces the machine listed as unsettled, the pieces a holder of the fact added, and the piece later found flawed | F20, F22 |
| `settlements`, `budget_minutes` | Each disagreement settled and its minutes, against the attention budget | the energy budget |
| `disagreements`, `ended` | The disagreements the decision raised, settled or not, and whether it ended `decided` (a verdict, adopt or reject) or `stalled` (no verdict: its window closed or its sponsor moved on) | F23 |
| `outcome` | Whether the design later proved `better` or `worse` (or `unknown`), and how it was judged: canary, incident, rollback, re-rating or a pre-registered set | F1, F2, F14, F15 |

Two existing conventions shape the format. The decision fields follow the Markdown Architectural Decision
Records template (MADR, adr.github.io/madr), so a record can sit beside the decision file a team already writes
and link to it. Agent members and references are named with OpenTelemetry's semantic conventions for generative
AI (`gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.agent.name`, `gen_ai.agent.version`), so a panel's
records line up with the traces of the same agents. Those conventions are still marked Development; the names
used here are the ones they define as of November 2026.

## Privacy

Use pseudonyms that stay the same across reviews and never names; the statistics need only that the same person
carries the same id. Record no design content: titles can be generic, and the pieces of `listed`, `added` and
`flaw` need only be names the team recognizes. Nothing in a report needs more than the counts [`score.py`](score.py)
prints with `--json`.

## Score it

```bash
python3 telemetry/score.py telemetry/example-reviews.json          # the text report
python3 telemetry/score.py your-reviews.json --json                # every statistic and criterion, as JSON
```

[`example-reviews.json`](example-reviews.json) holds four synthetic records that use every field once; they show
the format and are not data. On them the report begins:

```
4 reviews, 3 with a judged outcome
member error: critic 0.00, r1 1.00, r2 0.33, r3 0.50, r4 0.00
majority error 0.3333, decision error 0.3333, latent rho 0.9990 over 1 pairs, floor 0.3666
attention: 3 settlements, 95 minutes against 210 budgeted; reviews over budget: 1
clock: 4 decisions; a constant share keeps 0.7935 per disagreement (log-likelihood -1.39), a deadline of 2.5 settlements gives -1.03

F1   testable  Correlated experience sets a floor (compare T1, T2); few records: 3, fewer than 30 cannot refute it
F2   testable  Sequential votes lock in (compare T3, T8); few records: 3, fewer than 30 cannot refute it
```

The clock line fits the two laws of Part 4's Proposition 8 to the decisions, by maximum likelihood, exactly as T44
fits the IESG's ballots: a constant share kept per disagreement, and a hard deadline. A team with records at several
counts of disagreements can often tell whether its reviews run against a deadline. A constant share fits memoryless
patience and disagreements fatal one by one alike; telling them apart takes how long the stalled decisions took. The deadline law assumes exponential settlement times. When settlements are much wider, as on the IESG's ballots
(T60), a deadline can fit as well as the constant share, and the clock is then not identified from these fields.

Each criterion says whether the records can test it, the section of `reproduce.py` whose prediction it is
compared with, and, when they cannot, what they would need. Fewer than 30 records cannot refute a criterion
against its sampling error, and the report says so. Fourteen criteria need a designed study, such as anonymity
switched on for half the reviews, rather than records of ordinary reviews; the report lists them, and
[FALSIFICATION](../docs/FALSIFICATION.md) describes each.

## Agent panels

```bash
python3 telemetry/score.py --panel data/model_errors.json --tiers 4 --above 0.5
```

A panel is scored from the count record Part 2 reads, written by `build_record` in
[`../model/correlation.py`](../model/correlation.py): each model's accuracy and, for each pair, the four counts
of their answers being right or wrong together. The scorer splits the models into accuracy tiers and reports each
tier's mean error, latent correlation and error floor, and whether each upgrade lowers the floor while the
correlation rises (F10, F11). On the shipped HELM record it reproduces section T12 to the fourth decimal, which
[`../tests/test_telemetry.py`](../tests/test_telemetry.py) checks; any benchmark recorded the same way is scored
the same way.

## Report a run

Open an issue as [Reporting a run](../docs/FALSIFICATION.md#reporting-a-run) describes, and attach the
`--json` output: it holds every count behind every rate and no design content. Refutations are as welcome as
confirmations; a criterion a run refutes is recorded as refuted and the post's claim is rewritten.
