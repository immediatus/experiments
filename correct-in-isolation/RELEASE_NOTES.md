# Release notes

The notes of each release of this experiment, newest first. A release tag `correct-in-isolation-v<major>.<minor>`
publishes the section of its version to Zenodo as that version's notes; a tag without a section is not released.
Later changes to a published release are dated errata, recorded here and in the repository's
[`CHANGELOG.md`](https://github.com/immediatus/experiments/blob/main/CHANGELOG.md).

## v1.2 (2027-01-01)

A new version of the same record under the same concept DOI, from an engineering review of the code. No result moved:
`python3 reproduce.py --check` prints "identical" against the `expected/results.txt` of v1.1, and every figure is
unchanged.

- **The tail fit, faster to the bit.** The Kolmogorov-Smirnov distance in `model/measure.py` evaluated the fitted law
  at every size of the tail. Over a run of equal sizes the law is constant and the empirical step rises, so the
  largest gap lies at one of the run's two ends; the distance now evaluates only those, by the same expression.
  `tests/test_measure.py` checks it against the every-point maximum, bit for bit, on 200 random tails with repeated
  sizes, and that the law is evaluated once per distinct size. The refit on the 681,081 stored surge sizes takes
  about half the time.
- **Proper tests and simulation tests.** `experiment.json` lists the 36 simulation tests of 480.
  `python3 reproduce.py --tests` runs the other 444, as continuous integration does, and `--simulation` runs the 36.
- **Conventions checked by the repository.** The checks of float sums, marked integer sums and model docstrings
  moved from `tests/test_code_conventions.py` to the repository's `tools/conventions.py`; the test keeps the two
  rules of this experiment alone, one draw per random variate and the section index.
- **Fetch scripts.** They read their command line and write their output through the repository's `tools/cli.py`,
  which the archive now carries; `data/fetching.py` keeps HTTP only. An `--out` into a folder that does not exist
  is created, where it failed after the download.
- **Files closed.** The cluster kit's process launcher and three tests (`test_p.py`, `test_tla.py`,
  `test_seam_audit.py`) close every file they open.
- **Documents.** `docs/ASSUMPTIONS.md` has one title and a section per part; the README and `tests/README.md` say
  which mode runs which tests.
- **Two documents.** The field guide gives the closed-form share of unflagged charts, 99.4% at 320, beside the
  sampled 0.993, and a docstring of `model/nested.py` cites Proposition 40, as numbered since v1.1.
- **Shared tools in the archive.** `tools/results.py` reads the first number of a cell and raises on a cell with
  none, where it dropped every character but digits and signs; `tools/svg.py` refuses an axis with an empty range, a
  logarithmic axis that reaches 0, a band or line without points and a marker radius that is not a positive number,
  and `tools/harness.py` runs `--tests` and `--simulation`. Every figure builds to the same bytes.

## v1.1 (2026-12-26)

A new version of the same record under the same concept DOI. It renumbers the series' propositions and corrects documents, and keeps every claim. No value moved: every number in
`expected/results.txt` is the number of v1.0, every figure plots the same data, and the code changed only in comments,
docstrings and the words of result headers.

- **Propositions renumbered.** Proposition 9 of Part 2 applied Proposition 8 to c rounds of geometric growth and
  added no content of its own, so it became the named statement "Headroom by the round". Propositions 10 to 41 of
  v1.0 are Propositions 9 to 40 of this version, the same statements in the same order. The rename runs through
  the six posts, `docs/CLAIMS.md`, the part pages, the figure captions, the comments of the code, the headers of
  13 result sections (T76, T82, T115, T124 to T127 and T129 to T134) and one row header of T86. Their values are
  unchanged. Every anchor id in the posts is kept. A reader citing v1.0's
  Proposition n for n of 10 or more finds it here as Proposition n minus 1.
- **References corrected.** The Part 4 claim row and part page cite the valid-sequence existence result of *The
  Constraint Sequence and the Handover Boundary*, which that series no longer numbers, where v1.0 cited it as its
  Proposition 66. `docs/SOURCES.md` credits the Borg "top 1%" quote to Tirmazi and coauthors [13], where v1.0 gave
  it to Akbari and coauthors [14].
- **Documents made to match the posts and the checkers.** `docs/CLAIMS.md` and the TLA+ notes quote TLC's own
  totals, 93 distinct states for the storm model and 541 for the unbounded network. Criterion F73 has the post's
  wording. The Part 6 page quotes the post's closed-form share of stranded charts that no check of one or two
  charts flags, 99.4% at 320 charts, where it gave the sampled 99.3%. `docs/NOTATION.md` adds omega and F to the
  letters that change meaning between parts.
- **Figures in words only.** Nineteen figures change their titles, captions or descriptions and no mark:
  census-chain, census-cycle, census-pairs, coupling, cross-frontier, hazard, headroom, measured-q,
  measured-tail, memoryless, pod-memory, position-share, rest-band, scale-lists, seam-ratios, settings,
  surge-tail, tail-regimes and unneeded. Their words now match the posts byte for byte. `figures/figspec.py` also
  gives the cold-start caption it builds for Part 4 the reason the step at 1,400.7 s is flat, and the SVG is
  unchanged.
- **Documents.** The README gains the release and its DOIs, and its part summaries follow the posts. Links to the
  posts carry the posts' titles, where the claim and criteria tables named them by part number, and the criteria
  tables call that column Post.

## v1.0 (2026-11-30)

The experiment behind the six posts of *Correct in Isolation: Why Correct Parts Fail Together, and How to Find the
Seams*, as published.

- Five seams of one control plane, each between mechanisms that keep their documented contracts: two autoscalers on
  one metric, a pod autoscaler nested in a node autoscaler, overload protection against the client's re-list,
  start-time dependencies through admission webhooks, and mutating webhooks in an order nobody promises.
- For each seam, a simulation of the documented behavior and the closed forms of the posts' propositions checked
  against it; TLA+ models of each seam's formal side and P models of three.
- Seams of every order, the whole-system test for each, and `audit/seam_audit.py`, which runs those tests on a
  cluster's own objects. No production cluster has run it.
- Measured on public data: the CPU usage ratios of 214,444 Azure virtual machines against the rest band, the
  surge sizes of the Azure Functions 2019 trace, the list times of the Kubernetes 5,000-node load test, and a
  census of the admission webhooks, CPU targets and list rights that the 1,000 most starred Helm charts install by
  default, with clusters assembled from it. Only derived values are stored.
- A cluster kit that runs the released Kubernetes 1.37.3 API server, controller manager and scheduler as
  processes, with nodes emulated by kwok, and replays sustained re-listing for Part 3, the start-time cycle of Part 4 and
  the webhook order of Part 5.
- 135 result sections, 482 unit tests, 39 figures and 74 falsification criteria. Every result reruns byte for
  byte under two hash seeds.
