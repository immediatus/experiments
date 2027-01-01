# Adoption Mechanics

The experiment behind the four-post series *Adoption Mechanics* on [e-mindset.space](https://e-mindset.space):
why an organization of people, of AI agents, or of both rejects a design that is correct, and which levers
make adopting it the rational choice.

| Part | Post | What this folder reproduces |
|---|---|---|
| 1 | [Correct, and Rejected](https://e-mindset.space/blog/adoption-mechanics-part1-correct-and-rejected/) | the member model and the four stages (correlated sensing, voting in order, hand-off and the veto gates with the switching band), the career plane, the law of triviality, vote trading at the veto cliff, the calibration against peer review, and the achievable region of six levers on better and worse designs |
| 2 | [Smarter Agents, Fewer Opinions](https://e-mindset.space/blog/adoption-mechanics-part2-smarter-agents-fewer-opinions/) | learning from recorded reasons (the write-back loop), dependence of model errors on three benchmarks, pooled and within question difficulty against an item-response null, the upgrade condition and its critical elasticity, cascades among correlated peers, mixed panels and when agents help |
| 3 | [The Machine Speaks Last](https://e-mindset.space/blog/adoption-mechanics-part3-the-machine-gets-the-first-word/) | the Residual Protocol, the post's framework, and its parts: the plane of accuracy and correlation beyond Part 1's levers; routing to the holders of each fact and the machines' blind-spot list; amending a design into the approvers' win-set; a model's recall by position, calibrated on six measured models, and reading in parts; mediation for agreement and for difference by speaking order; a debate heard before or after the vote, single advocates and critics; the region of instrument combinations; instruments that share a source; and a panel captured by an input heard first, against answers recorded first and the instrument pooled after |
| 4 | [Listen Less, Hear More](https://e-mindset.space/blog/adoption-mechanics-part4-attention-is-the-scarce-input/) | the two clocks and the IESG's ballots, the Rust project's design proposals, the energy budget (the meeting's mesh of settlements against the protocol's star) and the steps that settle, carry and own the answers, the attention budget as rational inattention with the best panel size, the departure rate, the binding constraint computed, and the evidence and the psychology the model carries |

## Release

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24702863.svg)](https://doi.org/10.5281/zenodo.24702863)

The published posts rest on release `adoption-mechanics-v1.2`, archived on Zenodo as this series' own record:
[10.5281/zenodo.25669415](https://doi.org/10.5281/zenodo.25669415) pins these numbers, and the concept DOI [10.5281/zenodo.24702863](https://doi.org/10.5281/zenodo.24702863) always resolves to the
latest release. Each release's notes are in [`RELEASE_NOTES.md`](RELEASE_NOTES.md); changes after a release are dated
errata there and in [`CHANGELOG.md`](../CHANGELOG.md).

## Check it yourself

```bash
python3 adoption-mechanics/reproduce.py --check            # the proper tests, then every number: prints "identical"
python3 adoption-mechanics/reproduce.py --simulation       # the simulation tests: the model's Monte Carlo runs
python3 adoption-mechanics/reproduce.py --figures --check  # prints "figures identical"
```

These need no network: every measured input is stored in [`data/`](data/README.md). To rebuild the inputs from
their public sources and rerun every number on them:

```bash
python3 adoption-mechanics/data/fetch_helm.py lite --check     # also gpqa, mmlu_pro: byte for byte
python3 adoption-mechanics/data/fetch_ietf.py --check          # the ballots up to 2024, row for row
python3 adoption-mechanics/data/fetch_rust_rfcs.py --check     # the proposals opened up to 2024, row for row
mkdir fresh
python3 adoption-mechanics/data/fetch_helm.py lite --out fresh/model_errors.json
python3 adoption-mechanics/data/fetch_helm.py gpqa --out fresh/model_errors_gpqa.json
python3 adoption-mechanics/data/fetch_helm.py mmlu_pro --out fresh/model_errors_mmlu_pro.json
python3 adoption-mechanics/data/fetch_ietf.py --out fresh/ietf_iesg_ballots.json
python3 adoption-mechanics/data/fetch_rust_rfcs.py --out fresh/rust_rfcs.json
cp adoption-mechanics/data/liu2024_positions.json fresh/      # transcribed from a paper, not fetched
ADOPTION_MECHANICS_DATA=fresh python3 adoption-mechanics/reproduce.py T12 T44 T49
```

The HELM fetcher is pinned to the releases the stored files came from, so its refetch is exact. The Datatracker
and GitHub keep changing as ballots open, positions move and proposals close, so a later refetch may differ in a
few rows; the check says how many. [`data/manifest.json`](data/manifest.json) records each input's source, retrieval date, terms,
SHA-256 and the commands above, and the tests keep it true.

## Test it on your own reviews

The criteria are predictions about real reviews, and [`telemetry/`](telemetry/README.md) is the instrument for
checking them: a record format for one design review, kept beside its decision record, and a scorer that
computes each criterion's statistic with the estimators the posts used. It also scores an agent panel's
benchmark counts exactly as Part 2 scores HELM.

```bash
python3 adoption-mechanics/telemetry/score.py your-reviews.json
python3 adoption-mechanics/telemetry/score.py --panel your-benchmark-counts.json
```

Independent runs are the series' missing evidence. A run reported as [Reporting a run](docs/FALSIFICATION.md#reporting-a-run)
describes counts as a replication, refutations included.

## What is where

| Path | What it holds |
|---|---|
| [`model/`](model/) | The member model's stages, standard library only; [the index](model/README.md) links every module |
| [`tests/`](tests/) | Unit tests of every model function and of the telemetry kit, run by `reproduce.py --check`, but the simulation tests `experiment.json` lists, run by `reproduce.py --simulation`; [the index](tests/README.md) links every test file |
| [`sections/`](sections/) | Sections T1 to T65, listed in [`docs/SECTIONS.md`](docs/SECTIONS.md); [the index](sections/README.md) gives each module's sections |
| [`expected/results.txt`](expected/results.txt) | The frozen output every claim is checked against |
| [`figures/`](figures/) | The fourteen figures, drawn from the frozen output by [`figspec.py`](figures/figspec.py): thirteen in the posts, and the region of all 81 combinations of instruments in the Part 3 companion |
| [`telemetry/`](telemetry/README.md) | The review record format ([schema](telemetry/review-record.schema.json)), the scorer [`score.py`](telemetry/score.py) and a synthetic [example](telemetry/example-reviews.json) |
| [`data/`](data/) | The measured inputs and their fetchers: pairwise right/wrong counts of Stanford HELM Lite MMLU and HELM Capabilities GPQA and MMLU-Pro, overall and within difficulty strata, the IESG's ballots, the Rust project's design proposals, and the position curves transcribed from Liu and coauthors; [the index](data/README.md) lists every file |
| [`docs/`](docs/) | [Claims](docs/CLAIMS.md), [falsification criteria](docs/FALSIFICATION.md), [assumptions](docs/ASSUMPTIONS.md), [sources](docs/SOURCES.md), the [psycho-social coverage map](docs/COVERAGE.md), and a companion page per part |

## Data

The per-question results come from the public bucket of Stanford HELM (Lite and Capabilities). Their licence is not stated, so
the repository stores only counts: for each model its accuracy, and for each pair of models the number of
questions both answered right, one right, the other right, and both wrong, overall and within 5 and 10 strata
of question difficulty. No prompt, question or answer is
stored. [`data/fetch_helm.py`](data/fetch_helm.py) refetches them from the pinned releases, Lite up to v1.13.0 and Capabilities up to
v1.15.0.

The IESG's ballot positions come from the IETF Datatracker's public API, which the IETF points to for
programmatic access; its records are public by policy. The repository stores derived facts only, one row per
Approve ballot on a draft: the year, the number of directors holding a blocking DISCUSS, how long each took to
clear, and whether and when the document was approved. No person, document name or comment is stored.
[`data/fetch_ietf.py`](data/fetch_ietf.py) refetches them.

The Rust project's design proposals come from GitHub's public API for github.com/rust-lang/rfcs. The
repository stores derived facts only, one row per proposal: the year, the teams it was routed to, its number of
comments, its fate and the days it stayed open. No number, title, text or person is stored.
[`data/fetch_rust_rfcs.py`](data/fetch_rust_rfcs.py) refetches them.

The position curves of Part 3 are transcribed from the tables of Liu and coauthors (TACL 2024, CC BY 4.0), named
in the manifest, and are checked by reading those tables.

## How far to trust it

Every result carries the series' layer tag. **Bound** results are proofs, or facts read from a cited source.
**Fit** results are readings or approximations. **Estimate** results come from these simulations under the
assumptions in [ASSUMPTIONS.md](docs/ASSUMPTIONS.md). The member model's precision and correlation are
calibrated against public peer-review experiments (T22); the career plane's constants are illustrative and
swept (T4). The dependence of model errors is measured from one run per model on three public benchmarks, and
the within-difficulty residual is read against an item-response null with one difficulty per question (T25), a
null that a discrimination per question could refine. **No measured panel of people and agents has been run,
and no review records have been scored yet.** The falsification criteria say what a run would have to show to
refute each part, and [`telemetry/`](telemetry/README.md) is how a team records one.

## Cite

See the repository's [CITATION.cff](../CITATION.cff). The benchmark counts in [`data/`](data/) derive from
Stanford HELM's public results, which state no licence; only counts are stored. The ballots and proposals are stored
as derived facts only, as [Data](#data) describes.
