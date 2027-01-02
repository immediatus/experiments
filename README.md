# Experiments

The simulations, data and figures behind the blog series on
**[e-mindset.space](https://e-mindset.space)**. Each series that rests on executed code has
a folder here. It holds the code that produced every number the posts quote and the output it
produced. The figures are drawn from that output, and the documents connect each claim to its
evidence. Anyone can rerun it and get the same numbers, byte for byte.

## Series

| Series | Folder | What it reproduces |
|---|---|---|
| [Capacity in Arrears: Autoscaling Under Dead Time, Saturated Metrics, and Retry Debt](https://e-mindset.space/series/capacity-in-arrears/) (2026) | [`capacity-in-arrears/`](capacity-in-arrears/) | A port of the Kubernetes autoscaler's replica calculation checked against its upstream tests, the fluid and request-level simulations of four posts, 49 result sections, 24 figures, and a kit for testing the predictions on a real cluster |
| [Correct in Isolation: Why Correct Parts Fail Together, and How to Find the Seams](https://e-mindset.space/series/correct-in-isolation/) (2026) | [`correct-in-isolation/`](correct-in-isolation/) | The simulations and closed forms of the series' parts: two autoscalers on one metric, nested autoscalers with scale-down memory, informers behind a queue with its wait limit and the client's backoff, start-time edges and rolling drains, mutating webhooks over every order with their match rules and audit trail, seams of every size and the whole-system audit, measured against public cloud traces, Helm charts and a real API server; 135 result sections, 39 figures and 74 falsification criteria |
| [Adoption Mechanics: Why Correct Designs Die, and Where Human Attention Belongs](https://e-mindset.space/series/adoption-mechanics/) (2026) | [`adoption-mechanics/`](adoption-mechanics/) | The member model shared by people and agents, four stages and the write-back loop, the achievable region of six levers on better and worse designs, dependence of model errors on three HELM benchmarks pooled and within question difficulty, the upgrade condition and its critical elasticity, cascades among correlated peers, mixed panels, and AI as an instrument for review (reading in parts calibrated on published curves, mediation for agreement and for difference, debate, critics and the captured panel, the region of instruments, roles of one model stacked against the floor of their shared source, the human energy budget, and the Residual Protocol: the plane of accuracy and correlation, routing to the holders of each fact, the blind-spot list and the amendment of a design into the approvers' win-set), and the attention budget (two clocks measured on the IESG's ballots and the Rust project's design proposals, rational inattention, social loafing, strategic voting at unanimous gates); four parts, 65 sections, 14 figures and 25 criteria |
| [Seam-Aware Architecture: Why Correct Diagrams Miss What Fails, and Where to Draw the Seams](https://e-mindset.space/series/seam-aware-architecture/) (2026) | [`seam-aware-architecture/`](seam-aware-architecture/) | The typed incidence of Grafana Mimir 3.2.7's rendered ingest-storage deployment read from its source, and of Cairn v1 to v6, an original backend of the same family, measured from simulated runs, each set against its official diagrams; the projection a drawing of arrows makes and what it masks, coarser grains, the register's coverage, and the inside of a shared medium (the retry trap, the view window of reload timers and a stamped moment, shuffle sharding, the bulkhead, the order seam); the third configuration a change across two parties needs, with a census of Mimir's default changes; what instruments recover of the register and where blame lands under media faults; and controls as parties, with copies of an adaptive limit and a limit divided over a membership view; four parts, 23 sections, 21 figures and 24 criteria |

## Check any experiment

Python 3.10 or later, standard library only. Nothing to install.

```bash
git clone https://github.com/immediatus/experiments.git && cd experiments
python3 capacity-in-arrears/reproduce.py --check             # prints "identical" (about seven minutes)
python3 capacity-in-arrears/reproduce.py --figures --check   # prints "figures identical"
python3 correct-in-isolation/reproduce.py --check            # prints "identical" (about twenty minutes)
python3 correct-in-isolation/reproduce.py --figures --check  # prints "figures identical"
python3 adoption-mechanics/reproduce.py --check              # prints "identical" (about twenty minutes)
python3 adoption-mechanics/reproduce.py --figures --check    # prints "figures identical"
```

`--check` runs an experiment's proper tests, then compares every number with the frozen results. `--tests` runs the
proper tests alone, in under a minute, and `--simulation` runs the simulation tests, the ones that run a model or a
model checker for a second or more. Each experiment's README explains what it is, links to its posts and says what
is where.

## Repository

| Path | Purpose |
|---|---|
| `<series>/` | One experiment per series, named by the series' URL slug |
| [`tools/`](tools/) | Shared utilities: the command line every experiment shares, the results reader, the SVG figure renderer, the repository and documentation checks, lint, model coverage, the Python-version check, the release tool, and the check of the blog's posts against the experiments |
| [`CONVENTIONS.md`](CONVENTIONS.md) | The standard every experiment follows: layout, code, figures, documents, checks, releases |
| [`CHANGELOG.md`](CHANGELOG.md) | Releases and dated errata |
| [`CITATION.cff`](CITATION.cff) | How to cite this repository |
| [`pyproject.toml`](pyproject.toml), [`requirements-dev.txt`](requirements-dev.txt), [`.python-version`](.python-version) | Lint configuration, pinned development tools, the interpreter for pyenv |
| [`.devcontainer/`](.devcontainer/) | A development container with every tool the checks use: Python, ruff, Java and TLC, the .NET SDK and P |
| [`.github/`](.github/) | The [workflows](.github/workflows/) that run the checks and the releases, and the [issue templates](.github/ISSUE_TEMPLATE/) |
| [`RELEASING.md`](RELEASING.md) | How a series is released and archived on Zenodo |
| [`LICENSE`](LICENSE) | Apache-2.0 |

Continuous integration validates the code and runs no simulation: the fast checks of every experiment (tests
less the simulation tests its `experiment.json` lists, documents, figures, the Python 3.10 floor, lint) on every
push to main, every pull request and every tag, on Python 3.10 to 3.14. The simulation tests and the
byte-for-byte reproduction, under hash seeds 0 and 1, run on a workstation before a release tag is pushed.

## Development

Running an experiment needs only Python 3.10 or later. To work on the repository:

```bash
pyenv install --skip-existing "$(cat .python-version)"   # optional: the interpreter CI uses for lint
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt                        # development tools only (ruff, pinned)
python3 tools/check_all.py                                 # every fast check, as CI runs it
python3 tools/check_all.py --full                          # plus the simulation tests and each reproduction
ruff check .
```

The checks that run TLC on the TLA+ specifications, and P on the P models, need Java and
`tla2tools.jar` (`$TLA2TOOLS`), and the .NET 8 SDK with the `p` tool; without them those checks are
skipped. [`.devcontainer/`](.devcontainer/) builds an environment with all of it at the versions the frozen verdicts were
produced with: Python 3.13, ruff 0.17.3, TLC 1.8.0 and P 3.1.0. Open the repository in it, in VS Code or
with `devcontainer up --workspace-folder .`, and every check runs.

[`pyproject.toml`](pyproject.toml) holds tool configuration only; nothing in this repository is installed as a
package.

## Reporting

Found a number, figure or claim that does not match? Ran a falsification criterion on real
infrastructure? [Open an issue](https://github.com/immediatus/experiments/issues/new/choose) with the matching template: [a discrepancy](.github/ISSUE_TEMPLATE/discrepancy.md) or [a falsification run](.github/ISSUE_TEMPLATE/falsification-run.md). A refutation is a result, and it is
recorded as one.

## Licence

[Apache-2.0](LICENSE). Experiments that derive from third-party code credit it in their
`NOTICE` file: [capacity-in-arrears](capacity-in-arrears/NOTICE) and [correct-in-isolation](correct-in-isolation/NOTICE).

## Citing

Each finished series is released as a tagged version and archived on Zenodo as its own record: the series folder
with the shared tools it imports, rerun inside the archive before it is published. Cite the version a series'
posts rest on to pin its numbers, or the series' concept DOI for its latest release. [RELEASING.md](RELEASING.md)
explains how a series is released and gets its DOI.

| Series | Latest release | Release DOI | Concept DOI |
|---|---|---|---|
| Adoption Mechanics | `adoption-mechanics-v1.3` | [10.5281/zenodo.25864925](https://doi.org/10.5281/zenodo.25864925) | [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24702863.svg)](https://doi.org/10.5281/zenodo.24702863) |
| Capacity in Arrears | `capacity-in-arrears-v1.1` | [10.5281/zenodo.25864973](https://doi.org/10.5281/zenodo.25864973) | [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25669022.svg)](https://doi.org/10.5281/zenodo.25669022) |
| Correct in Isolation | `correct-in-isolation-v1.2` | [10.5281/zenodo.25864918](https://doi.org/10.5281/zenodo.25864918) | [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24808324.svg)](https://doi.org/10.5281/zenodo.24808324) |
| Seam-Aware Architecture | `seam-aware-architecture-v1.0` | [10.5281/zenodo.25880997](https://doi.org/10.5281/zenodo.25880997) | [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25880996.svg)](https://doi.org/10.5281/zenodo.25880996) |
