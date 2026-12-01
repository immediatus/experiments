# Release notes

The notes of each release of this experiment, newest first. A release tag `adoption-mechanics-v<major>.<minor>`
publishes the section of its version to Zenodo as that version's notes; a tag without a section is not released.
Later changes to a published release are dated errata, recorded here and in the repository's
[`CHANGELOG.md`](../CHANGELOG.md).

## v1.1 (2026-11-30)

The first archive of this series on its own record: the series folder with only the shared tools it imports, rerun
inside the archive before it was published. Every result, figure and number is unchanged from v1.0.

- The archive holds `adoption-mechanics/`, the three shared modules it imports from `tools/` (`harness.py`,
  `results.py`, `svg.py`), the license, and a README and citation file for the series.
- Release notes now live in the series' `RELEASE_NOTES.md`, one section per release, and each version's notes end
  with the commands that reproduce it.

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
