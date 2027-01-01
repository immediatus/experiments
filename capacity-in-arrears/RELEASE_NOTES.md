# Release notes

The notes of each release of this experiment, newest first. A release tag `capacity-in-arrears-v<major>.<minor>`
publishes the section of its version to Zenodo as that version's notes; a tag without a section is not released.
Later changes to a published release are dated errata, recorded here and in the repository's
[`CHANGELOG.md`](https://github.com/immediatus/experiments/blob/main/CHANGELOG.md).

## v1.1 (2027-01-01)

A new version of the same record under the same concept DOI, from an engineering review of the code. No result moved:
`python3 reproduce.py --check` prints "identical" against the `expected/results.txt` of v1.0, and every figure is
unchanged.

- **Sums.** The cluster kit's demand meter (`cluster/meter.py`) sums its floats with `math.fsum`, and every integer
  sum is marked as one, as CONVENTIONS.md asks and `tools/conventions.py` checks.
- **Docstrings.** Every public model function's docstring names each of its parameters.
- **Proper tests and simulation tests.** `experiment.json` lists the 3 simulation tests of 36.
  `python3 reproduce.py --tests` runs the other 33, as continuous integration does, and `--simulation` runs the 3.
- **An index per code folder.** `model/`, `tests/`, `figures/` and `cluster/` each have a README that links every
  file in it, and the experiment's README links each index; `tests/test_code_map.py` checks both.
- **The cluster kit.** The demand meter guards its reports with a lock, since its HTTP handler and its reader run
  on separate threads; every HTTP response is closed once read; and `cluster/run_suite.py` stamps its records in
  UTC, marked `Z`. No cluster run is reported, so no number depends on them.
- **Shared tools in the archive.** `tools/results.py` reads the first number of a cell and raises on a cell with
  none, where it dropped every character but digits and signs; `tools/svg.py` refuses an axis with an empty range, a
  logarithmic axis that reaches 0, a band or line without points and a marker radius that is not a positive number,
  and `tools/harness.py` runs `--tests` and `--simulation`. Every figure builds to the same bytes.

## v1.0 (2026-12-26)

The experiment behind the four posts of *Capacity in Arrears: Autoscaling Under Dead Time, Saturated Metrics, and
Retry Debt*, as published.

- A Python port of the Kubernetes v1.34.0 replica calculation of the Horizontal Pod Autoscaler, checked against its
  upstream test cases.
- Simulations of the scaling loop under a saturated CPU metric, the backlog loop of a queue consumer, a farm with
  setup time, and the retry debt of an overloaded service, each checked against the closed forms of the posts.
- A companion page per part, the claim map, 14 falsification criteria, and a cluster kit that tests the
  predictions on a real cluster. No cluster run is reported yet.
- 49 result sections, 34 unit tests and 24 figures. Every result reruns byte for byte under two hash seeds.
