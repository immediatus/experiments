# Release notes

The notes of each release of this experiment, newest first. A release tag `seam-aware-architecture-v<major>.<minor>`
publishes the section of its version to Zenodo as that version's notes; a tag without a section is not released.
Later changes to a published release are dated errata, recorded here and in the repository's
[`CHANGELOG.md`](https://github.com/immediatus/experiments/blob/main/CHANGELOG.md).

## v1.0 (2027-01-01)

The experiment behind the four posts of *Seam-Aware Architecture: Why Correct Diagrams Miss What Fails, and Where to
Draw the Seams*, as published.

- Two specimen tracks. The structural track reads the typed incidence of Grafana Mimir 3.2.7's rendered
  ingest-storage deployment, its module graph and its official diagrams from the released source, stored as facts
  with pinned fetchers and a data manifest. The dynamic track runs Cairn, an original multi-tenant metrics backend
  designed from the practice of the Cortex, Thanos and Mimir family, through versions v1 to v6 and the first item of
  the seam-aware change set, v6-SA, in a deterministic simulation whose nondeterminism is drawn from seeds.
- What a drawing of arrows keeps and masks: each version's incidence measured from its recorded calls and set
  against its frozen diagram by the same rules as Mimir's, the media a drawing masks, two coarser grains, and the
  register's coverage.
- The inside of a medium: the retry trap, the view window of reload timers, shuffle sharding, the bulkhead and the
  order seam, as closed forms checked against seeded simulations.
- Change across parties: the third configuration a change needs when both mixed configurations break a medium, the
  window of a simultaneous change, a census of Mimir's default changes from 2.0.0 to 3.2.7 with a hand
  classification, its rubric, a second mechanical reading and exact intervals, and the copied lookback of ingest
  storage.
- Observation and control: the instruments a running system exports scored against the register, three rankers
  under one fault inside each kind of medium, copies of an adaptive limit against a cap held by the queue's owner,
  and a limit divided over a membership view with the bounded count of v6-SA.
- 23 result sections, 21 figures, 24 falsification criteria, a design note per Cairn version, and the scenario
  findings the posts quote frozen in `expected/findings.json`. Every result reruns byte for byte under two hash seeds.
  No production system has run it.
- 1,514 tests: 1,388 proper tests, which `python3 reproduce.py --tests` and continuous integration run in about a
  minute, and 126 simulation tests, which `python3 reproduce.py --simulation` runs. The simulation tests are the
  files whose names end in `_runs` or `_scenarios` and a few slow tests listed by name, and
  `tests/test_simulation_files.py` keeps that split, so a fast test cannot hide among them.
