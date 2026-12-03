# Release notes

The notes of each release of this experiment, newest first. A release tag `correct-in-isolation-v<major>.<minor>`
publishes the section of its version to Zenodo as that version's notes; a tag without a section is not released.
Later changes to a published release are dated errata, recorded here and in the repository's
[`CHANGELOG.md`](https://github.com/immediatus/experiments/blob/main/CHANGELOG.md).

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
