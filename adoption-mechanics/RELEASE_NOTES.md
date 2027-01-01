# Release notes

The notes of each release of this experiment, newest first. A release tag `adoption-mechanics-v<major>.<minor>`
publishes the section of its version to Zenodo as that version's notes; a tag without a section is not released.
Later changes to a published release are dated errata, recorded here and in the repository's
[`CHANGELOG.md`](https://github.com/immediatus/experiments/blob/main/CHANGELOG.md).

## v1.3 (2027-01-01)

A new version of the same record under the same concept DOI, from an engineering review of the code. No result moved:
`python3 reproduce.py --check` prints "identical" against the `expected/results.txt` of v1.2, and every figure is
unchanged.

- **Float sums.** Every floating-point sum uses `math.fsum`: the hull search of `model/actuator.py` and three sums of
  `sections/post1.py`. Every integer sum is marked as one, as CONVENTIONS.md asks and `tools/conventions.py` checks.
- **Docstrings.** Every public model function's docstring names each of its parameters; `model/pipeline.py`,
  `model/stochastic.py` and `model/writeback.py` list their shared parameters once.
- **Proper tests and simulation tests.** `experiment.json` lists the 10 simulation tests of 324.
  `python3 reproduce.py --tests` runs the other 314, as continuous integration does, and `--simulation` runs the 10.
- **Fetch scripts.** They read their command line through the repository's `tools/cli.py` before any download, so
  `--help` or a mistyped `--check` no longer starts one (`tests/test_data.py` checks it with the network cut), and
  an `--out` into a folder that does not exist is created.
- **Stale references.** A criterion in `docs/FALSIFICATION.md` reads as one sentence again, the telemetry scorer's
  docstring names F23 where it named F7, and the IESG tests name Part 4, where the measurement moved with the
  four-part split.
- **Shared tools in the archive.** `tools/results.py` reads the first number of a cell and raises on a cell with
  none, where it dropped every character but digits and signs; `tools/svg.py` refuses an axis with an empty range, a
  logarithmic axis that reaches 0, a band or line without points and a marker radius that is not a positive number,
  and `tools/harness.py` runs `--tests` and `--simulation`. Every figure builds to the same bytes.

## v1.2 (2026-12-26)

A new version of the same record under the same concept DOI. It corrects what v1.1 says about its numbers and keeps every claim of the series. No number moved:
`expected/results.txt` is byte for byte the file of v1.1, every test and section is the same, and every figure plots
the same data.

- **Two results restated.** Proposition 6 of Part 2 now states the critical-elasticity condition, derived from
  Proposition 1 by the chain rule: a small upgrade from error p lowers a large panel's floor if and only if the
  elasticity of correlation with respect to error is below 2p/(abs(z) phi(z)), z = Phi^-1(p), and a finite step of
  an upgrade path lowers it if and only if its margin is positive. Corollary 1 is now what follows: the critical
  elasticity rises with p and behaves as 2/z^2 as p falls toward zero, so the better the members, the less
  correlation growth an upgrade can absorb. v1.1 gave the margin condition alone as Proposition 6 and the
  elasticity condition as Corollary 1.
- **Two claims narrowed to the data.** The label-noise row keeps only the GPQA residual of the weakest fifth of
  models, 1.36 against a null of 1.17 (1.12 to 1.22). Their 1.16 on MMLU-Pro sits below its null of 1.25, and v1.1
  counted it as a residual. The capture figure of Part 3 says a verdict pooled after the room's answers makes the
  review better than both unless one of them can decide alone, here a verdict right between about 56% and 99% of
  the time. v1.1 said better wherever the verdict carries information.
- **Sources read again.** The judge correlations of Hossain and coauthors, 0.36 to 0.39, are between judges that
  differ only in training seed, where v1.1 said two runs of one model. Pier has six coauthors, Kim's 9.95% comes
  from the version 2 abstract, and the Hao row gives the paper's own results (37% of pairs unstable, 29% of stable
  pairs adopted, corrections outnumbering harmful adoptions). Dixit (1991) is added. `docs/SOURCES.md` lists each
  part in the order of its post's reference list, and the two papers the experiment read that no post cites,
  Turkmen and coauthors (2026) and Perkins and coauthors (2026), in a table of their own.
- **Figures in words only.** Nine figures change their titles, captions or descriptions and no mark: capture,
  correlation, energy, iesg, instruments, lifecycle, loafing, reading and upgrade. Their words now match the posts
  byte for byte.
- **Documents.** Links to the posts carry the posts' titles, where the claim and criteria tables named them by part
  number, and the criteria tables call that column Post. The README and `data/README.md` cover the Rust RFC data,
  its fetcher and its terms. A test comment names Corollary 3 (ii), where it named Corollary 2 (ii).

## v1.1 (2026-11-30)

The first archive of this series on its own record: the series folder with only the shared tools it imports, rerun
inside the archive before it was published. Every result, figure and number is unchanged from v1.0.

## v1.0 (2026-11-30)

The experiment behind the four posts of *Adoption Mechanics: Why Correct Designs Die, and Where Human Attention
Belongs*, as published.

- One model of a review shared by people and AI agents: correlated judgments, voting in order, hand-off through
  layers and veto gates, with the closed forms of the series' ten propositions checked against simulation.
- Measured on public records: error dependence among language models on Stanford HELM (MMLU, GPQA, MMLU-Pro),
  pooled and within question difficulty against an item-response null; 4,276 IESG ballots from the IETF
  Datatracker, 2008 to 2024; and 663 Rust design proposals, 2017 to 2024. Only derived counts are stored.
- The Residual Protocol's routing, energy and attention budgets computed, and a telemetry kit for scoring a
  team's own reviews against the series' predictions.
- 65 result sections, 323 unit tests, 14 figures and 25 falsification criteria. Every result reruns byte for byte
  under two hash seeds.
