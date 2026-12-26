# Release notes

The notes of each release of this experiment, newest first. A release tag `capacity-in-arrears-v<major>.<minor>`
publishes the section of its version to Zenodo as that version's notes; a tag without a section is not released.
Later changes to a published release are dated errata, recorded here and in the repository's
[`CHANGELOG.md`](https://github.com/immediatus/experiments/blob/main/CHANGELOG.md).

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
