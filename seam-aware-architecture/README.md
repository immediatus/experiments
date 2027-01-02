# Seam-Aware Architecture

**The code and data behind the blog series
[Seam-Aware Architecture: Why Correct Diagrams Miss What Fails, and Where to Draw the Seams](https://e-mindset.space/series/seam-aware-architecture/)
on [e-mindset.space](https://e-mindset.space).**

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25880996.svg)](https://doi.org/10.5281/zenodo.25880996)

The published posts rest on release `seam-aware-architecture-v1.0`, archived on Zenodo as this series' own record:
[10.5281/zenodo.25880997](https://doi.org/10.5281/zenodo.25880997) pins these numbers, and the concept DOI [10.5281/zenodo.25880996](https://doi.org/10.5281/zenodo.25880996) always resolves to the
latest release. Each release's notes are in [`RELEASE_NOTES.md`](RELEASE_NOTES.md); changes after a release are dated
errata there and in [`CHANGELOG.md`](../CHANGELOG.md).

| Part | Post | What it finds | Here |
|---|---|---|---|
| 1 | [What an Arrow Carries](https://e-mindset.space/blog/seam-aware-architecture-part1-what-an-arrow-carries/) | A drawing of arrows keeps a shared medium's ends and copies only where two components that each run one copy share it, and in Mimir 3.2.7's deployment, as in Cairn's four versions, no seam sits there; the official diagrams join 5 of the 63 parties of Mimir's 21 seams to a node, and the inside of a medium (a trap, a view window, an order) belongs to no copy | [part page](docs/part1-what-an-arrow-carries.md), sections T1 to T9 |
| 2 | [The Third Configuration](https://e-mindset.space/blog/seam-aware-architecture-part2-the-third-configuration/) | When both mixed configurations of a change across two parties break a shared medium's condition, every schedule of switches fails and a third value is necessary; Mimir's three documented migrations each carry one, the in-place ingest migration leaves out its 12-hour wait, and of 62 changelog entries that set a medium's inside with the incidence unchanged, one states its condition | [part page](docs/part2-the-third-configuration.md), sections T10 to T12, T18, and T20, the [v1](docs/v1-design-note.md) to [v6](docs/v6-design-note.md) design notes |
| 3 | [A Latent Common Cause](https://e-mindset.space/blog/seam-aware-architecture-part3-a-latent-common-cause/) | Two parties of an unmeasured medium stay joined in what causal discovery returns, so the medium comes back as a group and never by its name; Mimir's own spans draw only its queues among the media, Cairn's run-time instruments join 18 of its 50 parties, and node rankers name a party of a faulty medium while the medium itself goes unnamed | [part page](docs/part3-a-latent-common-cause.md), sections T13, T14, T17, T21, and T23, the [M9 design note](docs/m9-design-note.md) |
| 4 | [Every Control Is a Party](https://e-mindset.space/blog/seam-aware-architecture-part4-every-control-is-a-party/) | A control that reads a medium and acts on it is one more party of that medium; copies of an adaptive limit set a delay floor by their number, a cap held by the queue's owner dominates them, and a limit divided by a membership view pays for every share it keeps after a scale-down with over-admission during a split, a price a counting floor minimizes, while in Mimir the split outlasts the heal without a rejoin | [part page](docs/part4-every-control-is-a-party.md), sections T15, T16, T19, and T22, the [M10 design note](docs/m10-design-note.md) |

Every section is listed in [docs/SECTIONS.md](docs/SECTIONS.md) and every claim with its section is in [docs/CLAIMS.md](docs/CLAIMS.md); the falsification criteria are in [docs/FALSIFICATION.md](docs/FALSIFICATION.md), the assumptions in [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) and the references in [docs/SOURCES.md](docs/SOURCES.md).

The series has two specimen tracks. The structural track measures Grafana Mimir 3.2.7 itself: its rendered ingest-storage deployment, its module graph and its official diagrams, stored as facts in [`data/`](data/) (section T1). The dynamic track builds Cairn, an original multi-tenant metrics backend. Every component is written against one runtime interface (`model/cairn/rt/`) and runs unchanged in two modes: a deterministic simulation, which produces every number, and a real mode on one machine, which produces configuration, traces and history. Section T2 runs Cairn v1 to v4 in the simulation, measures each version's incidence from the recorded calls, and sets it against that version's diagram in [`diagrams/`](diagrams/); T1 and T2 share one comparison, so Mimir's drawings and Cairn's are judged by the same rules. Section T3 reads Mimir's drawing of arrows by what it cannot tell apart, the fewest and most party sets that draw it and the media it masks, and redraws the deployment at two coarser grains, the middle one the read-write grouping of release 2.17.0.

Section T10 is the census of Mimir's default changes from release 2.0.0 to 3.2.7, and T11 and T12 run Cairn v6, which adds ingest storage, for the conditions a migration and a log carry. T13 and T14 score the instruments a running system has against the register and rank the components under faults inside media. T15 and T16 run the first item of the seam-aware change set, v6-SA, on the query path's queue and on a limit divided over a membership view. T17 to T23 compute closed forms and check them against seeded draws: Mimir's causes grouped by reach (T17), the window of a simultaneous change (T18), the splitting frontier staffed exactly (T19), the census's intervals (T20), a probe of one server's queue (T21), nested retries (T22) and the episodes an independence test needs to see a medium (T23). Each Cairn version's design note records its requirement, its change, its rulings and what its acceptance scenarios showed: [v1](docs/v1-design-note.md), [v2](docs/v2-design-note.md), [v3](docs/v3-design-note.md), [v4](docs/v4-design-note.md), [v5](docs/v5-design-note.md), [v6](docs/v6-design-note.md), and for the instruments and the controls [M9](docs/m9-design-note.md) and [M10](docs/m10-design-note.md).

What is where:

| Folder | What it holds |
|---|---|
| [`sections/`](sections/README.md) | The sections `reproduce.py` collects, one module per part, with the seeds and sweeps each uses |
| [`model/`](model/README.md) | Cairn, written against one runtime interface with its simulation and real runtimes, and `incidence/`, the measurements of every part |
| [`tests/`](tests/README.md) | Every test: the proper tests that `--tests` runs and the simulation tests `experiment.json` lists |
| [`data/`](data/README.md) | The stored facts about Mimir 3.2.7, the scripts that rebuild them from a checkout, and their manifest |
| [`diagrams/`](diagrams/README.md) | Each Cairn version's diagram, frozen before its mechanisms were built |
| [`figures/`](figures/README.md) | The charts drawn from the frozen results, and the specifications of the posts' charts and diagrams |
| [`realmode/`](realmode/README.md) | Real mode's command line: v1, and v6's write path and strong read, as one process per node on one machine |
| [`docs/`](docs/) | A page per part, the claims, sections, falsification criteria, assumptions, sources and design notes |

Run the checks from this folder. `python3 reproduce.py --tests` runs the proper tests, in about a minute. `python3 reproduce.py --check` runs them, then every section against `expected/results.txt`, byte for byte; it takes several hours, because the v6 runs keep Mimir's real time constants. `python3 reproduce.py --simulation` runs the simulation tests that `experiment.json` lists, whole deployments under faults, and takes many hours more. The scenario tests among them compare what they measure with `expected/findings.json` and fail on any difference; after a change that is meant to move them, `python3 reproduce.py --simulation > run.log` and then `python3 tests/findings.py run.log` refreezes the classes the log printed.

Cairn re-implements behavior read from Grafana Mimir and the projects it builds on; no code of theirs is copied. [NOTICE](NOTICE) names each project, its licence and the modules that follow it.
