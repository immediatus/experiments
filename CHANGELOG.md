# Changelog

Releases are tagged `<series-slug>-v<major>.<minor>`. A published experiment changes only by a
dated erratum recorded here, with what changed, why, and which numbers moved.

## Unreleased

### Repository

- A series folder still being drafted beside the others, untracked by git, needs no repository entry:
  `tools/check_repo.py` asks the README row and the CHANGELOG heading only of experiments git tracks (every
  experiment outside a git checkout), and the post coverage test in `tools/tests/test_series_posts.py` counts
  the same series.
- Code review (2026-12-29), no result moved: `tools/svg.py` validates the right Y axis (`'R'`) and rejects
  boolean or non-positive line marker radii; `tools/check_docs.py` preserves trailing empty pipe cells, parses
  escaped pipes in `coverage()`, and matches the blog host boundary rather than URL prefixes; `tools/lint.py`
  reports nested-function imports once and honors `# noqa: PLC0415` and `# noqa: PLC2701`; `tools/check_all.py`
  refuses a trailing `--tag` without a value; `tools/coverage.py` exits 2 on a non-numeric `--floor`;
  `tools/post_sync.py` reads `<canvas>` attributes in any order and tolerates partial release blocks;
  `seam-aware-architecture` draws numeric `mk=3` markers in `commons.svg` (replacing `r="True"`), aligns its post
  script, moves `__main__` blocks to EOF across eight test files, and updates `README.md`, `workload.py`,
  `querier.py`, `store_gateway.py`, and `data/README.md`; `capacity-in-arrears` adds a `threading.Lock` to
  `cluster/meter.py`, closes HTTP responses cleanly, and writes UTC timestamps in `cluster/run_suite.py`; and
  stale Part, Proposition, and Falsification references are aligned in `adoption-mechanics` and
  `correct-in-isolation` alongside `encoding='utf-8'` in `fetch_vm.py`.
- Shared checks: `tools/check_all.py` runs every check of every experiment, with each reproduction under two hash
  seeds; `tools/lint.py` runs ruff with the pinned rules
  (pycodestyle, pyflakes, sorted imports, imports at module top, no import of another module's private name,
  explicit file encodings) and a standard-library fallback; `tools/coverage.py` measures model coverage;
  `tools/check_docs.py` checks every document against the code and the results, and checks a claim that cites a
  design note, whose findings record runs of the acceptance scenarios, against the numbers written in that note.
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
- Continuous integration validates the code and runs no simulation (2026-12-27). Each experiment's tests split into
  proper tests, which check a function or a mechanism on a constructed input, and simulation tests, which run the
  model (a simulation, an ensemble or a model checker) for a second or more, listed as `simulation_tests` in its
  `experiment.json` by file, class or single test: Adoption Mechanics 10 of 324, Capacity in Arrears 3 of 36,
  Correct in Isolation 36 of 480, Seam-Aware Architecture 53 entries covering 163 of 1,484. The harness gives every
  `reproduce.py` two modes, `--tests` and `--simulation`, the second running the simulation tests; continuous
  integration runs the first on every push, pull request and tag, and the simulation tests and the byte-for-byte
  reproduction run on a workstation before a release tag is pushed (`check_all.py --full --only <slug>`). The
  weekly and per-tag reproduction jobs and `check_all.py --list` are gone, since the seam experiment's simulations
  run for hours, past what a hosted runner allows. `reproduce.py --check` gates its comparison on the proper tests,
  so a full run executes each test once. `tools/check_repo.py` checks that every listed simulation test exists.
  Each experiment's README and test index say which mode runs what, and Correct in Isolation's test of a fetch
  script's option errors now captures and checks the messages it used to print into the run. No result of any
  experiment changed: the three released experiments reproduce byte for byte under the new harness.
- The shared tools were reviewed and their defects fixed, each with a test that failed first (2026-12-27).
  `results.number` reads a number whatever unit word follows it, so '345 sec' no longer fails. `coverage.py`
  measures the packages inside `model/` and the bodies of except and case clauses, stops when a test fails, and can
  measure a second experiment in the same process. `check_docs.py` checks criteria numbered per part (P1-F1, as
  Capacity in Arrears numbers them), whose manifest now declares its 14. `check_repo.py` checks the sections,
  figures and criteria each README row states, which caught the seam row's stale counts, and no longer finds a DOI
  inside a longer one. `check_all.py` takes its options in any order. The release tool skips P, .NET and TLC build
  output when it packs a folder outside a git checkout, names the `record_id` it asks for, lists `--simulation`
  among the commands that reproduce a release, and answers `--is-release-tag`, which the checks workflow now asks
  before it archives, so a tag such as `alpha-v1.0-rc1` is checked and never archived. The workflows pass the tag
  to the shell through the environment, hand the archive job only the two Zenodo tokens, and archive on the Python
  of `.python-version`. The harness loads each experiment's `figspec.py` under a name of its own, and `svg.py`
  refuses an axis with an empty range by name. Lint adds ruff's SIM115, an `open()` outside a with statement, to
  the rules and to the standard-library fallback, after the six files that leaked were fixed. Adoption Mechanics'
  fetch scripts read their command line through `tools/cli.py` before any download, so `--help` or a mistyped
  `--check` no longer starts one. The seam experiment's `test_v3_metrics` (now `test_v3_metrics_runs`) is listed
  whole as a simulation test, since its tests share one 21-minute run.
- The code rules are checked by the repository and the review's remaining findings are fixed (2026-12-27), each
  with a test that failed first. `tools/conventions.py` checks CONVENTIONS.md §3 in every experiment, and
  `check_all.py` runs it per experiment: `math.fsum` for each float sum and `# integer sum` on an integer one, no
  `__main__` block in `model/`, and a docstring naming every parameter of a public model function. All four
  experiments keep them; in the three released ones no frozen number moved. `check_docs.py` reads a claimed number
  with its sign and exponent, a minus counting as a sign only where it starts a number, rounds decimally to the
  digits shown, reads both ends of a printed range such as `0.83..0.97`, skips `$$` display math, keeps an escaped
  pipe inside its cell, and reads each claims table on its own header. `check_repo.py` refuses a section listed
  twice in SECTIONS.md and an incomplete `zenodo` block. The release tool counts a module as shadowing a tool only
  when it is importable at the top level, finds `from tools import ...`, quotes the strings of CITATION.cff, and
  refuses to publish outside a git checkout. The lint fallback checks `io.open` and the `Path` text methods, reads
  every form of `noqa`, no longer counts an assignment as a use, and exits 2 on a path that does not exist.
  `svg.py` refuses a band or a line without points. Every tool answers `--help` with its usage and refuses an
  unknown option with exit 2 before any work (`cli.screen`), and every fetch script writes through
  `cli.write_text`, which creates the folder `--out` names; Correct in Isolation's fetch scripts dropped their own
  copy of the option reader, so three archives now carry `tools/cli.py`. The workflows pin each action to a commit,
  `requirements-dev.txt` pins ruff by hash and CI installs it in hash-checking mode, and the development container
  pins its base image by digest and the .NET SDK by its published SHA-512 and carries ruff itself. Every code folder
  of every experiment has an index that links each of its files, checked by a `test_code_map.py` in all four.
  CONVENTIONS.md documents the manifest's optional `criteria`, `zenodo` and `release` keys.
- Each series is archived on its own: a release tag runs the fast checks of that series, and only when they pass
  `.github/workflows/zenodo.yml`, which packs the series folder with only the shared tools it imports
  (`tools/zenodo_release.py`, tested), reruns the series inside the archive, and publishes it as a version of that
  series' Zenodo record; the metadata lives in each `experiment.json`, and each release's notes in its series'
  `RELEASE_NOTES.md`, which become the Zenodo version's notes (no notes, no release). `CITATION.cff` carries each
  series' concept DOI and the DOI of its latest release, and the README lists them for each finished series:
  Adoption Mechanics is [10.5281/zenodo.24702863](https://doi.org/10.5281/zenodo.24702863). Only the first release,
  adoption-mechanics-v1.0, went through Zenodo's GitHub integration, as an archive of the whole repository.
- Releases refuse to publish twice: before creating anything, `tools/zenodo_release.py` lists the account's
  depositions and stops if the version is already there, published or as a draft, or if the series has a record but
  no `record_id`. It was added after `correct-in-isolation-v1.0` was published twice, as records 24805569 and
  24808325 with the same archive; the series references 24808325.
- A development container (`.devcontainer/`) with every tool the checks use, so TLC and P run instead of being
  skipped; TLA+, P and .NET build output kept out of version control.
- Links are named by what they point to (2026-12-25): `tools/check_docs.py` requires a link to a post to carry the
  post's title from `experiment.json`, and accepts a link to the series' page named by the series' title, which
  the README rows now use. `tools/post_sync.py` checks the other direction, that the blog's posts carry every
  figure exactly as its experiment builds it, and runs only in the blog's checkout, so no release archive packs
  it.
- The repository's own documents match what runs (2026-12-25): the README and CONVENTIONS.md say the full
  reproduction runs on one Python version under hash seeds 0 and 1, where they named 3.10 and 3.14; since
  2026-12-27 it runs on a workstation, not in the checks workflow (above). CONVENTIONS.md lists `RELEASE_NOTES.md` among the files an experiment's top level may hold and
  `diagrams/` among its folders, as `tools/check_repo.py` and the seam experiment already had them, and the tools
  table of the README names every tool.
- A new release is cited everywhere or the checks fail (2026-12-25): `tools/check_repo.py` requires a released
  experiment's notes section, its README, the README's Citing row and `CITATION.cff` to name the release its
  `experiment.json` records, and in the blog's checkout `tools/post_sync.py` fails on a Zenodo DOI in a post that
  is neither the version nor the concept DOI recorded. The `## Unreleased` part moved to the top of this file,
  where the newest entries are.

## seam-aware-architecture-v1.0 (2027-01-01)

The release the four *Seam-Aware Architecture* posts rest on, the first archive of the series on its own Zenodo
record, [10.5281/zenodo.25880997](https://doi.org/10.5281/zenodo.25880997), under the concept DOI [10.5281/zenodo.25880996](https://doi.org/10.5281/zenodo.25880996), holding the series folder and
the shared tools it imports. Later changes to this experiment are dated errata.

### seam-aware-architecture

- The experiment behind *Seam-Aware Architecture* (four parts, December 2026 and January 2027):
  the typed incidence of Grafana Mimir 3.2.7's rendered ingest-storage deployment from its released source, with
  pinned fetchers and a data manifest, and of Cairn v1 to v6, an original metrics backend run in a deterministic
  simulation, each set against its frozen diagrams; the projection, masked media and coarser grains; register
  coverage; closed forms of the inside of a medium checked against seeded simulations; the census of Mimir's
  default changes from 2.0.0 to 3.2.7 with a hand classification, its rubric and a second, mechanical reading; the
  copied lookback and the cost of heavy reads under ingest storage; instruments that read only what a production
  system exports, scored against the register, and three rankers under one fault per medium kind; an adaptive limit
  per copy, pooled and held by the queue's owner, and a limit divided over a membership view with the bounded count
  of v6-SA; the window of a simultaneous change, exact and against seeded draws; exact intervals for the census and
  a bootstrap interval for its second reading; Mimir's causes grouped by reach, with the most a rule on symptoms
  can name; a probe of a single-server medium at 14 amplitudes; the splitting frontier staffed exactly by Erlang C
  and checked with seeded queues; and nested retries, exact and simulated, with and without a budget per hop. 23
  sections, the posts' 21 charts, each also written to `figures/`, and their diagrams, generated by
  `figures/figspec.py` and `figures/diagrams.py`, a companion page per part, a design note per Cairn version and
  for the instruments and the controls (M9, M10), the claim map, 24 falsification criteria, assumptions and the
  sources of every part in the order of each post's references. SOURCES.md quotes the query-frontend passage Part 1
  uses, checked on the Mimir 3.2.x page, and gives authors' initials as Crossref lists them. It also lists the
  works a post names in its text without a number, since each part keeps ten references. A NOTICE names each
  project whose behavior Cairn re-implements, its licence and the modules that follow it; no code of theirs is
  copied. Sections T11 and T12, both whole v6 deployments, are checked on their frozen output
  (`tests/test_v6_sections.py`), so the scenario tests no longer run them a second time.
- Engineering review (2026-12-27). The simulation runtime is split by what it models: `rt/sim.py` keeps the kernel,
  tasks, transports and the runtime, and the host's clocks, CPU, network conditions and disk sit in `rt/clock.py`,
  `rt/cpu.py`, `rt/net.py` and `rt/disk.py`. Both runtimes implement one `Runtime` protocol (`rt/api.py`), which a
  test checks method by method, and the rpc keyword the simulation alone took is internal. T11 records nothing it
  does not read and T12 only from minute 10 on (`Recorder.since`), with the same output. The producer measures each
  record once, the crash-loop backoff, the wait for a ring state and the role predicates are each written once, the
  scenario tests share one report class, `figspec.py` owns the parsers of T11 and T12 that the section tests use,
  and the two diagram engines come from one template. Real mode starts v1 and v6, the versions a test deploys whole
  on the real runtime, and refuses the others by name. Each code folder has an index, the fetch scripts create the
  folder `--out` names, and the real-mode tests end when their result is in instead of after a fixed time.
- The specimen, called Tally until 2026-12-26, is named Cairn: Tally is the name of an established Go metrics
  library. Its package is `model/cairn`. The workload's metric name and pod prefix and the rule groups of the v4 to
  v6 configurations keep the working name, because those strings enter the series and ruler tokens and renaming
  them would move every frozen result.
- Series review (2026-12-30); no result moved. The Part 3 loop diagram's caption says Cloudflare's report records
  most of its loop, with the timeout that closes it argued, not reported. Proposition 9's statement in the Part 4
  page and in `docs/CLAIMS.md` uses the chain's product G, h hops and a budget share psi, the symbols of the post.
  The compactor handover gives the index's age as the compactor left. `docs/SOURCES.md` records the figures of four
  papers checked in their sources: Tang 2023, Tang 2015, Sun 2020 and Fang 2026. Proposition 8 is restated as the
  price of a divided limit: its impossibility, the N-fold over-admission and the 1/N remedy are credited to Raghavan
  et al. (SIGCOMM 2007), now Part 4's reference 6, and the claim is the frontier between them, on which the bounded
  count lies. The Mimir issue joins the Mimir release as reference 5. No section or number changed.
- Code review (2026-12-30). The bounded membership count resets to the configured replicas while it fails closed,
  so a drop seen after a heartbeat stall waits the whole hold again; before, a drop armed before the stall could
  apply at the first heartbeat after it. A ConfigMap mount carries a generation, so a sync left from an earlier
  mount of the same node stops. Both have a test that failed first. The sections move from `reproduce.py` into
  `sections/part1.py` to `part4.py`, as in the other experiments; the copied lookback builds its acknowledged list
  once, and the small topology's docstring states the order it keeps. The design-note findings that the 2026-12-27
  runtime split had moved are updated from a fresh run of every scenario, shown independent of the hash seed: the
  v5 primary switch (64.5 to 89 s, median 77) and, in v6, the strong-read waits, the dual write, the handover and
  the brokers' loss, with the matching sentences of Part 2 and `docs/CLAIMS.md`. No section or number of `expected/results.txt` changed.
- The scenario findings are frozen (2026-12-31). Each scenario's measured values sit in `expected/findings.json`,
  and `record` fails a run whose value differs or was never frozen, naming where; `python3 tests/findings.py LOG`
  refreezes from a run's log. `tests/test_quoted_findings.py`, a proper test, computes every number the series
  quotes from a scenario out of the frozen file and finds it as written in the post's passage, its claims row and
  the design note. It found two quotes the run no longer supported: the v6 migration's "least and median run"
  (ten runs have no median run; the sentence now gives 10,000 to 10,200 samples, all that the run had
  acknowledged) and the v5 recovery median, 65 s, not 70 s.
- Second review (2026-12-31). Two numbers the posts quote are now printed: T3 gives the fewest party sets without
  the runtime overrides (4, of 291 cliques) and T10 the stated conditions on a shared medium's inside (2 of 6).
  These are the only two lines of `expected/results.txt` that changed. The Envoy controller is pinned to commit
  b12dbfaae98b, the main branch's file when it was read; with `min_concurrency_limit` unset it holds the floor the
  model uses. In `docs/CLAIMS.md` the window of Proposition 4 runs to the later of the readers' last switch and the
  old data's end, FCI's adjacency tests are named as what T23 applies, the fluid delay is set beside the measured
  mean, and Proposition 9's budget bound is a bound on the average over the requests a budget counts.
  `docs/FALSIFICATION.md` names the Cairn runs behind F13 (the v6 handover) and F14 (the v5 smaller shard) beside
  the source read, and the v6 design note no longer says its findings are still to come.
- Third review (2026-12-31). Two model defects were fixed, each with a test that failed first. Copies of the
  gradient controller that pool one limit now share an integer pool and each admits its whole share of it, so
  eight copies over a pool of 18 admit at most 16 (they admitted up to 20 before), and a window of instant round
  trips doubles the limit as Envoy's clamp does instead of dividing by zero. Only T15's three pooled rows moved,
  by at most 0.014 s in the median (eight copies: 0.636 s, was 0.645). The log producer now checks a partition's
  backoff after it takes a send slot, so a batch that waited for the slot while another batch to the same
  partition failed waits out the backoff behind it, and both go out in the order they were taken. The
  discipline test lists the incidence instrument it checks and fails when that file is missing, and a test pins
  that CPU steal never takes a whole host. Scenario medians of an even count are now the mean of the two middle
  values, so 89 medians in `expected/findings.json` moved (v3 to v6), and the producer's fix moved one more value,
  one v6 dual-write run's retries from 27 to 28. The v4 design note's rule-group medians, the v6 note's strong-read
  waits and Part 2's chained-group range now quote the true medians, and `tests/test_quoted_findings.py` also checks
  the v4 rule-group spans. `docs/FALSIFICATION.md`
  states for F2, F8, F9, F12, F13, F14, F17, F18, F20 and F21 which runs carry them and under which conditions
  they apply, `docs/ASSUMPTIONS.md` records the anomaly detector's sensitivity, the call-recording limit of
  recent eBPF tracers and the floor that deployed retry budgets add to a bare share, and `docs/SOURCES.md` lists
  Envoy's circuit breaker reference and the four works Part 1 names in its text.
- Before the tag (2027-01-01): the simulation tests are the files whose names end in `_runs` or `_scenarios`,
  listed whole, and a few slow tests listed by name. Ten files that mixed fast and slow tests were split, among them
  each Cairn version's `test_vN.py` into `test_vN_config.py` and `test_vN_runs.py`, so 42 fast tests (the versions'
  configuration tests among them) run in `--tests` and continuous integration, and `tests/test_simulation_files.py`
  keeps the split. Three configuration tests still asserted that real mode deploys v2, v3 and v4 whole; they now
  assert that those versions run in the simulation only, as real mode's registry has said since the audit. No
  result moved.
- Before the tag (2027-01-01): the fast checks hung on Python 3.10 and 3.11 until their one-hour limit. There,
  `asyncio.wait_for` drops a cancel that arrives as its call completes, so a log broker's replica follower outlived
  the cancel that stopped its node, and stopping the real-mode cluster waited for it forever. A stopped node now
  cancels each task until it ends and no longer swallows a cancel of its own stop; a test pins both. Real mode only:
  no result moved, and the fast tests pass on Python 3.10 to 3.14.

## correct-in-isolation-v1.2 (2027-01-01)

A new version of the *Correct in Isolation* record, [10.5281/zenodo.25864918](https://doi.org/10.5281/zenodo.25864918), under its concept DOI
[10.5281/zenodo.24808324](https://doi.org/10.5281/zenodo.24808324), from an engineering review of the code,
with the notes in its `RELEASE_NOTES.md`. No result or figure moved.

### correct-in-isolation

- Engineering review (2026-12-27), for v1.2; no result moved. The Kolmogorov-Smirnov distance of the tail fit
  evaluates the fitted law once per distinct size, at both ends of each run of equal sizes, which gives the same
  distance to the bit and halves the time of the refit on the 681,081 stored surge sizes. The convention checks moved
  to `tools/conventions.py`, the fetch scripts use the repository's `tools/cli.py`, the cluster kit and three tests close
  the files they open, ASSUMPTIONS.md has one title, and the README names the proper and simulation tests.
- Before the tag (2027-01-01): the field guide gives the closed-form 99.4% beside the sampled 0.993, a docstring of
  `model/nested.py` cites Proposition 40, and the archive carries the stricter `tools/results.py` and `tools/svg.py`
  of the repository's code review (2026-12-29). No result or figure moved.

## adoption-mechanics-v1.3 (2027-01-01)

A new version of the *Adoption Mechanics* record, [10.5281/zenodo.25864925](https://doi.org/10.5281/zenodo.25864925), under its concept DOI
[10.5281/zenodo.24702863](https://doi.org/10.5281/zenodo.24702863), from an engineering review of the code,
with the notes in its `RELEASE_NOTES.md`. No result or figure moved.

### adoption-mechanics

- Engineering review (2026-12-27), for v1.3; no result moved. Every float sum uses `math.fsum`
  (`model/actuator.py` and three sums of `sections/post1.py`) and every integer sum is marked; every public model
  function's docstring names its parameters; the fetch scripts read their command line before any download and
  create the folder `--out` names; the README names the proper and simulation tests.
- Before the tag (2027-01-01): a criterion in `docs/FALSIFICATION.md` reads as one sentence again, the telemetry
  scorer names F23 and the IESG tests name Part 4, and the archive carries the stricter `tools/results.py` and
  `tools/svg.py` of the repository's code review (2026-12-29). No result or figure moved.

## capacity-in-arrears-v1.1 (2027-01-01)

A new version of the *Capacity in Arrears* record, [10.5281/zenodo.25864973](https://doi.org/10.5281/zenodo.25864973), under its concept DOI
[10.5281/zenodo.25669022](https://doi.org/10.5281/zenodo.25669022), from an engineering review of the code,
with the notes in its `RELEASE_NOTES.md`. No result or figure moved.

### capacity-in-arrears

- Engineering review (2026-12-27), for v1.1; no result moved. The cluster kit's demand meter sums its floats with
  `math.fsum` and every integer sum is marked; every public model function's docstring names its parameters; each
  code folder (model, tests, figures, cluster) has an index, checked by `tests/test_code_map.py`; the README names the
  proper and simulation tests.
- Before the tag (2027-01-01): the cluster kit's demand meter guards its reports with a lock, every HTTP response is
  closed once read, `cluster/run_suite.py` stamps its records in UTC, and the archive carries the stricter
  `tools/results.py` and `tools/svg.py` of the repository's code review (2026-12-29). No result or figure moved.

## capacity-in-arrears-v1.0 (2026-12-26)

The release the four *Capacity in Arrears* posts rest on, the first archive of the series on its own Zenodo record,
holding the series folder and the shared tools it imports: [10.5281/zenodo.25669023](https://doi.org/10.5281/zenodo.25669023), concept DOI
[10.5281/zenodo.25669022](https://doi.org/10.5281/zenodo.25669022). Later changes to this experiment are dated errata.

### capacity-in-arrears

- The experiment behind *Capacity in Arrears* (four parts, October 2026): the port of the Kubernetes v1.34.0
  replica calculation with its upstream test cases, the simulations of the scaling loop, the backlog loop, the
  setup-time farm and the overload study, 49 sections, 34 unit tests, 24 figures, a companion page per part,
  the claim map, 14 falsification criteria and the cluster kit.

## adoption-mechanics-v1.2 (2026-12-26)

An erratum release of the *Adoption Mechanics* experiment, [10.5281/zenodo.25669415](https://doi.org/10.5281/zenodo.25669415), a new version of its Zenodo record under the concept DOI
[10.5281/zenodo.24702863](https://doi.org/10.5281/zenodo.24702863), with the notes in its `RELEASE_NOTES.md`. It
restates two results and narrows two claims to the data, and no frozen number moved.

### adoption-mechanics

- Full review of the posts and the experiment (2026-12-23). Proposition 6 of Part 2 is now the critical-elasticity
  condition, derived by the chain rule, and Corollary 1 the Mills-ratio result, in the post, CLAIMS.md and the
  Part 2 page. The label-noise row keeps only the GPQA residual. Figure captions lost their semicolons and a
  contrast frame and match the posts byte for byte, and a test comment that named Corollary 2 (ii) now names
  Corollary 3 (ii). SOURCES.md adds Dixit (1991), gives Pier's six coauthors and Kim's 9.95% from the version 2
  abstract, and restates the Hossain and Hao rows as the papers report them (Hao: 37% of pairs unstable, 29% of
  stable pairs adopted, corrections outnumbering harmful adoptions). Links to the posts carry the posts' titles,
  where the claim and criteria tables named them by part number, the README and data/README.md cover the Rust RFC
  data with its fetcher and terms, and SOURCES.md lists each part in the order of the post's reference list, with
  the two papers no post cites (Turkmen and coauthors, Perkins and coauthors) in a table of their own
  (2026-12-25). No frozen number moved, and every figure plots the same data: 9 figures change only their words.

## correct-in-isolation-v1.1 (2026-12-26)

An erratum release of the *Correct in Isolation* experiment, [10.5281/zenodo.25669888](https://doi.org/10.5281/zenodo.25669888), a new version of its Zenodo record under the concept DOI
[10.5281/zenodo.24808324](https://doi.org/10.5281/zenodo.24808324), with the notes in its `RELEASE_NOTES.md`. It
renumbers propositions and corrects documents, and no frozen value moved.

### correct-in-isolation

- Full review of the posts and the experiment (2026-12-23). Proposition 9 of Part 2 applied Proposition 8 to c
  rounds of geometric growth, so under the rule that a numbered result must add content and a real proof it became
  the named statement "Headroom by the round", and Propositions 10 to 41 became 9 to 40 in the six posts,
  CLAIMS.md, the part pages, the result headers and the figure captions, with every anchor id kept. The Part 4
  claim row and part page cite the valid-sequence existence result of *The Constraint Sequence and the Handover
  Boundary*, which that series no longer numbers. Figure captions lost their semicolons and match the posts byte
  for byte. CLAIMS.md and the TLA+ notes quote TLC's totals (93 distinct states for the storm model, 541 for the
  unbounded network), F73 matches the post's wording, NOTATION.md adds $\omega$ and $F$ to the letters that change
  meaning between parts, and SOURCES.md moves the Borg "top 1%" quote from Akbari [14] to Tirmazi [13]. The Part 6
  page quotes the post's closed-form share of unflagged charts, 99.4% at 320, where it gave the sampled 99.3%.
  Links to the posts carry the posts' titles, where the claim and criteria tables named them by part number
  (2026-12-25). No value in the frozen results moved, and every figure plots the same data: 19 figures change only
  their words.

## correct-in-isolation-v1.0 (2026-11-30)

The release the six *Correct in Isolation* posts rest on, the first archive of the series on its own Zenodo record,
holding the series folder and the shared tools it imports: [10.5281/zenodo.24808325](https://doi.org/10.5281/zenodo.24808325), concept DOI
[10.5281/zenodo.24808324](https://doi.org/10.5281/zenodo.24808324). Later changes to this experiment are dated errata.

### correct-in-isolation

- The experiment behind *Correct in Isolation* (six parts, November and December 2026): the simulations and
  closed forms of the five seams and the whole, 135 sections, 482 unit tests, 39 figures, TLA+ models of each
  seam's formal side (5) and P models of three, a companion page per part with its bill and reversal condition,
  the claim map, 74 falsification criteria, measured inputs from four public sources (Azure virtual-machine and Functions traces, the Kubernetes 5,000-node load test, the 1,000 most starred Helm charts) with their fetchers and manifest, a cluster kit that replays Parts 3 to 5 on the released Kubernetes API server, the assumptions, a notation page and a field guide, and
  `audit/seam_audit.py`, which runs the five whole-system tests on a cluster's own objects, with its input format
  and two tested example inputs. Every code folder has an index that links each file, and a test keeps it so.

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
