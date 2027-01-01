# Correct in Isolation

**The code and data behind the blog series
[Correct in Isolation: Why Correct Parts Fail Together, and How to Find the Seams](https://e-mindset.space/series/correct-in-isolation/)
on [e-mindset.space](https://e-mindset.space).**

*When every part meets its contract, the contract stops describing the system.*

The most dangerous sentence in a design review is "every component is correct", because it is
usually true. The whole fails in what the parts share and nobody owns. The series
takes mechanisms of one control plane that each honor their documented contract, finds what they share,
derives the condition under which the whole fails while each part passes, and shows why a review of pairs
finds the cause and misses the blast radius. This folder holds everything the series' numbers come from: the simulations, the
closed forms they are checked against, their frozen output, and the figures drawn from it.

| Part | Post | What it finds | Here |
|---|---|---|---|
| 1 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | A horizontal and a vertical autoscaler on one CPU metric rest only inside a narrow band of targets, which most measured cloud machines miss at common targets; below it the replica count climbs a staircase with requested CPU unchanged, and the recommended split is safe except under an old collector near a full heap | [docs/part1](docs/part1-two-setpoints-for-one-number.md) |
| 2 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | A pod autoscaler nested in a node autoscaler pays a node wait every round; headroom is bought by the round, a little of it can make a surge slower than none, leftover nodes are best released at once or held through the gap, and measured surges are lighter than a power law | [docs/part2](docs/part2-headroom-bought-by-the-round.md) |
| 3 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | Overload protection and the client's re-list rule share the delay; past a list cost they lock into a storm that spends all capacity on lists, set by total work rather than any one list, which the server's wait limit delays but does not prevent; sustained re-listing is observed on the real API server | [docs/part3](docs/part3-a-watch-delayed-becomes-a-list.md) |
| 4 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | A start-time cycle strands a cluster while every component keeps its guarantee, and published charts form such cycles at their defaults; a webhook that rejects its own pods cannot heal, and one rolling upgrade removes it or stalls at a stuck eviction | [docs/part4](docs/part4-the-guarantee-nobody-breaks.md) |
| 5 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | Idempotent webhooks in an order nobody promises, set by configuration names: two passes repair one enabling step, a link through a selector is never repaired, and a second admission of the admitted pod tells which | [docs/part5](docs/part5-the-second-pass-is-the-last.md) |
| 6 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Seams of every size for a shared signal, assumption and order, invisible to every smaller check, so that in published charts a review of pairs finds the cause and misses the blast radius; a whole-system test for each seam, run as an audit in the order the seams bind | [docs/part6](docs/part6-every-pair-passes.md) |


## Release

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24808324.svg)](https://doi.org/10.5281/zenodo.24808324)

The published posts rest on release `correct-in-isolation-v1.1`, archived on Zenodo as this series' own record:
[10.5281/zenodo.25669888](https://doi.org/10.5281/zenodo.25669888) pins these numbers, and the concept DOI [10.5281/zenodo.24808324](https://doi.org/10.5281/zenodo.24808324) always resolves to the
latest release. Each release's notes are in [`RELEASE_NOTES.md`](RELEASE_NOTES.md); changes after a release are dated
errata there and in [`CHANGELOG.md`](../CHANGELOG.md).

![LISTs still running eight hours after a trigger, against the cost of one LIST](figures/storm.svg)

*Past a threshold cost, the storm keeps itself going. Lists completed in the eighth hour after a trigger, against the cost of one list. A storm that holds spends all capacity on lists, the gray band both storms sit on. The idealized queue storms from a cost of 90, the real server, with its wait limit and the client's backoff, from 114 after any trigger (113 after a sudden one), and each line breaks where the count jumps. Below 37.5 no order of service can sustain a storm.*

## Check it yourself

Python 3.10 or later, standard library only. Nothing to install. From this folder:

```bash
python3 reproduce.py --check            # the proper tests, then every number, byte for byte: prints "identical"
python3 reproduce.py --simulation       # the simulation tests: closed forms against the simulation, P and TLC verdicts
python3 reproduce.py --figures --check  # redraws all 39 figures and compares: "figures identical"
python3 reproduce.py T41                # one section: the numbers behind one table or figure
```

The full check, `--check` and then `--simulation`, takes about twenty-five minutes on one core of a recent machine.
`--check` starts with the proper tests, which take under a minute, and the simulation tests take about five.

## Audit your own cluster

[`audit/seam_audit.py`](audit/seam_audit.py) runs the five whole-system tests of Part 6 on a cluster's own objects, with no cluster access of its own:

```bash
kubectl get mutatingwebhookconfigurations,validatingwebhookconfigurations,namespaces,hpa,vpa -A -o json > cluster.json
python3 audit/seam_audit.py cluster.json --description description.json   # description optional
```

It reports each seam's ratio and whether it binds. The objects give the signal, assumption and order tests; the
optional description adds what no object records: the facts each mutating webhook writes and needs, the
informers and their list costs, the server's capacity and history, and the surge to plan for. [`audit/README.md`](audit/README.md)
documents every field and runs the tool on the tested example inputs. An incomplete description can hide an assumption, order or state
failure but never invent one, and a coupling it leaves out can move the signal's verdict either way.

## What is where

| Folder | Contents |
|---|---|
| [`model/`](model/) | The simulations: the two autoscalers on one metric with the vertical recommender's decaying histogram (`hpa_vpa.py`), the pod autoscaler nested in the node autoscaler with scale-up and scale-down (`nested.py`), informers behind a queue, idealized, with its wait limit and the client's backoff, and with fair queuing (`relist.py`), recovery from failures with start-time dependencies (`recovery.py`) and random start-time graphs (`percolation.py`), mutating admission in sequence, with an orchestrator that iterates it (`admission.py`), the tails of surge sizes and list costs (`tail_buffer.py`, `tail_lists.py`), the whole-system tests (`audit.py`), the size of a seam, its ratio and incomplete descriptions (`interaction.py`, `ratios.py`, `incomplete.py`), a supervisor for the whole (`supervisor_whole.py`), current collectors' cost data (`gc_data.py`), and every closed form of the posts by seam (`formulas_signal.py`, `formulas_time.py`, `formulas_state.py`, `formulas_assumption.py`, `formulas_order.py`, `formulas_whole.py`), gathered under one name by `formulas.py`; [the index](model/README.md) links every module |
| [`sections/`](sections/) | The sections [`reproduce.py`](reproduce.py) collects, one module per part (`part1.py` to `part6.py`), and the constants two parts share (`common.py`); [the index](sections/README.md) lists each module's sections |
| [`cluster/`](cluster/) | A real Kubernetes 1.37.3 control plane run as processes, with kwok for nodes, and the demonstrations of Parts 3 to 5 on it; [the index](cluster/README.md) lists every file |
| [`data/`](data/) | The measured inputs, their manifest and the scripts that fetch them; [the index](data/README.md) lists every file |
| [`tests/`](tests/) | Each closed form against the simulation, each safeguard alone, the client backoff against its source, the transcribed data, the model checkers' frozen verdicts and the audit tool; [the index](tests/README.md) links every test file by part |
| [`expected/`](expected/) | [`results.txt`](expected/results.txt): the frozen output every post quotes |
| [`tla/`](tla/) | The formal side checked with TLC: one TLA+ specification per seam, each contract holding alone and failing composed, the network bound included, with the frozen verdicts and a runner that needs Java and `tla2tools.jar`; [`tla/README.md`](tla/README.md) links every specification and configuration |
| [`p/`](p/) | The hidden memory checked with P: models of Part 3's backoff, Part 4's repair race and Part 5's second pass as communicating state machines, what each abstracts and why it is sound ([`p/README.md`](p/README.md)), the frozen verdicts and a runner that needs the .NET 8 SDK and the `p` tool |
| [`audit/`](audit/) | [`seam_audit.py`](audit/seam_audit.py), the five whole-system tests run on a cluster's own objects, its [README](audit/README.md) with the input format, and two example inputs the tests use |
| [`figures/`](figures/) | The figures as SVG, and [`figspec.py`](figures/figspec.py), which builds them from the results |
| [`docs/`](docs/) | A page per part; [CLAIMS](docs/CLAIMS.md), every claim mapped to its evidence; [SECTIONS](docs/SECTIONS.md), what each section prints; [FALSIFICATION](docs/FALSIFICATION.md), the predictions and their status; [ASSUMPTIONS](docs/ASSUMPTIONS.md); [SOURCES](docs/SOURCES.md), the documentation and source read; [NOTATION](docs/NOTATION.md), every symbol of the series; [FIELD_GUIDE](docs/FIELD_GUIDE.md), each seam's symptom, test and fixes for an operator |

[`reproduce.py`](reproduce.py) is the entry point for the results and [`audit/seam_audit.py`](audit/seam_audit.py) for auditing a cluster; the model files are
libraries with no entry point of their own. The simulators take their settings as one record (`PairSettings` in
`hpa_vpa.py`; a `SplitController` in `relist.py`) and return one (`PairRun`, `LimitedRun`). The model's defaults are the series' specimen, and each function's docstring lists its
inputs and outputs. [`experiment.json`](experiment.json) describes this experiment for the repository's tools.

## Data

The models rest on documented contracts; ten sections measure how common their preconditions are, on public data.
Every stored file is listed in [`data/manifest.json`](data/manifest.json) with its source, terms, hash and the
command that rebuilds and checks it. [`reproduce.py`](reproduce.py) reads the stored files and never fetches.

- **Usage ratios** (T122, Part 1). Microsoft's Azure Public Dataset V2 (CC BY 4.0): the five-minute CPU averages of
  the first day for the 214,444 virtual machines that ran through it. Stored per machine: its category, mean and
  the ratios of three percentiles to the mean, with no identifier. [`data/fetch_vm.py`](data/fetch_vm.py) rebuilds them.
- **Surge sizes** (T124, Part 2). The Azure Functions 2019 trace (CC BY 4.0): per-minute invocation counts over 14
  days. Stored per application: whether it is wholly HTTP triggered and the sizes of its surges, with no identifier,
  and the fitted tails of 18 other cuts. [`data/fetch_functions.py`](data/fetch_functions.py) rebuilds them.
- **List times** (T128, Part 3). The Kubernetes project's 5,000-node load test, public results in the bucket
  kubernetes-ci-logs: per run the pods held and the latency percentiles of cluster-wide pod lists.
  [`data/fetch_scale.py`](data/fetch_scale.py) rebuilds them.
- **Chart census** (T123, T125 to T127, T129 to T131, Parts 1 and 3 to 6). The 1,000 most starred Helm charts on Artifact Hub,
  rendered at their default values with Helm v3.16.4. Stored per chart: its webhooks' failure policy, Pod-creation
  match, selectors, reinvocation policy, timeout and the labels of the pods that serve them, its CPU targets and the
  kinds of workload with cluster-wide list rights; no template or value text. [`data/fetch_charts.py`](data/fetch_charts.py) rebuilds it
  and needs Helm and PyYAML, which nothing else here does.

## How far to trust it

Every result carries the series' layer tag. **Bound** results are proofs, or facts read from the
documentation or the source. **Fit** results are readings or approximations. **Estimate** results come
from these simulations under the assumptions in [ASSUMPTIONS.md](docs/ASSUMPTIONS.md). **Measured** results are read
from real data: the public traces, the chart census, the project's scalability logs and the recorded cluster runs. Where a contract
leaves behavior open, the model takes the worst case it allows, and every simulation states its trace
inputs. **No production cluster has run it.** The measured sections place public workloads and
published defaults against the models' conditions, and the cluster kit runs sustained re-listing for Part 3 and the admission failures of Parts 4 and
5 on Kubernetes's own API server and controllers, with nodes emulated by kwok. The falsification criteria say what a run would
have to show to refute each part.

## Cite

See the repository's [CITATION.cff](../CITATION.cff). Behavior modeled from Kubernetes source
(Apache-2.0) is listed in [NOTICE](NOTICE).
