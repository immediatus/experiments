# data/

The measured inputs of the structural track: Grafana Mimir 3.2.7, studied as its builders designed and deploy it. Mimir's `pkg/` is AGPL-3.0, so from it only facts are stored: module names, dependency edges, roles with a citation per row (path, line, a short token) and each cited file's SHA-256. Its `operations/` folder is Apache-2.0; from the rendered deployment the stored facts are each workload's kind, name, replicas, target and flags. The official diagrams are not stored; their URL, retrieval date, SHA-256 and a transcription are.

| File | What it holds |
|---|---|
| [`manifest.json`](manifest.json) | Every stored input's source, retrieval date, terms, SHA-256 and size, and the commands that rebuild it and check a refetch; [`../tests/test_data.py`](../tests/test_data.py) keeps it true |
| [`fetch_mimir.py`](fetch_mimir.py) | Builds the module graph, the workloads and the census facts from a checkout of tag `mimir-3.2.7` (commit `8ee7c07`), cloning it unless `--repo` names one; `--check` rebuilds and compares, `--out` writes elsewhere, `--pins` checks every citation of the role table |
| [`fetch_readwrite.py`](fetch_readwrite.py) | Builds the read-write grouping from `pkg/mimir/modules.go` at tag `mimir-2.17.0` (commit `e150acb`), downloading it unless `--file` names a copy; the file's SHA-256 must be the pinned one; `--check` rebuilds and compares |
| [`pins.py`](pins.py) | The pin check: each cited file's SHA-256 first, then each token on its line |
| [`mimir_modules.json`](mimir_modules.json) | The single binary's modules and its static dependency map, and the ruler's dependencies for each combination of its three conditions |
| [`mimir_workloads.json`](mimir_workloads.json) | The 21 Deployments and StatefulSets of the rendered final step of the ingest-storage migration. Its flags are the test deployment's: it sets `-compactor.deletion-delay` to 2h, where Part 1's register quotes the binary default of 12 hours |
| [`mimir_roles.json`](mimir_roles.json) | 68 role rows: which module reads, writes or controls which kind of medium, under which flag, with the flags that give the medium its identity, and the citation; and the per-tenant limits with the module that reads each, the cited reading line, and every non-test file of `pkg/` that names the getter ; and the ring consequences: a module that reads a ring, what follows when its copy of the ring is empty, and the cited chain from the request through the deployment's jsonnet to the alert that watches it |
| [`mimir_diagrams.json`](mimir_diagrams.json) | The three official ingest-storage diagrams, transcribed: nodes, arrows, copies drawn, and the medium an arrow stands for |
| [`mimir_readwrite.json`](mimir_readwrite.json) | Mimir 2.17.0's read-write deployment mode: its three targets, read, write and backend, and the targets each runs; Part 1 uses it as a coarser drawing of 3.2.7's components |
| [`mimir_changelog.json`](mimir_changelog.json) | The census of default changes (Part 2): the 165 `[CHANGE]` entries of Mimir 2.0.0 to 3.2.7 (binary and jsonnet) that mention a default, as facts (release, section, pull requests, flags, the medium kind each flag's prefix gives, the text's SHA-256), and the 138 per-tenant limit flags of 3.2.7 |
| [`mimir_defaults_review.json`](mimir_defaults_review.json) | The hand classification of each census entry by the medium whose inside it sets, whether it changes the drawing, and whether it states a rollout order or a condition across components, with the rubric |

The sections read this folder, or the folder the environment variable `SEAM_AWARE_ARCHITECTURE_DATA` names, so a refetched copy can be checked without editing code.
