# Data

The measured inputs of the series and the scripts that fetch them. Every stored file is listed in
[`manifest.json`](manifest.json) with its source, the date it was retrieved, its terms, its SHA-256 and size, and the
commands that rebuild it and check a refetch against it; [`../tests/test_data.py`](../tests/test_data.py) keeps the
manifest true. `reproduce.py` reads the stored files and never fetches; to rerun every section on a fresh fetch, write
it to a folder and point `CORRECT_IN_ISOLATION_DATA` at that folder.

| File | What it holds |
|---|---|
| [`chart_census.json`](chart_census.json) | The 1,000 most starred Helm charts on Artifact Hub, rendered at their defaults: per chart its admission webhooks, CPU targets, rendered autoscalers and workloads with cluster-wide list rights (T123, T125 to T127, T129 to T131). |
| [`function_surges.json`](function_surges.json) | Surge sizes per application cut from the Azure Functions 2019 trace, and the fitted tails of 18 cuts (T124). |
| [`vm_cpu_ratios.json`](vm_cpu_ratios.json) | Per virtual machine of the Azure 2019 trace that ran the whole first day: its category, mean CPU and percentile-to-mean ratios (T122, T123). |
| [`scale_lists.json`](scale_lists.json) | Per run of the Kubernetes 5,000-node load test: nodes, pods held, and the latency percentiles of cluster-wide pod lists (T128). |
| [`manifest.json`](manifest.json) | Source, terms, hash and commands of every stored file. |
| [`fetching.py`](fetching.py) | HTTP for the fetch scripts: a generic user agent, retries with backoff, the waits a server asks for, and downloads that leave no partial file. The command line and the output file are the repository's [`tools/cli.py`](../../tools/cli.py): `--help` prints the usage, a mistyped option stops before any download, and `--out` into a new folder creates it. |
| [`fetch_charts.py`](fetch_charts.py) | Builds and checks the chart census; needs Helm v3.16.4 and PyYAML. |
| [`fetch_functions.py`](fetch_functions.py) | Builds and checks the surge sizes from the Azure Functions 2019 trace. |
| [`fetch_scale.py`](fetch_scale.py) | Builds and checks the list times from the Kubernetes scalability tests' public results. |
| [`fetch_vm.py`](fetch_vm.py) | Builds and checks the usage ratios from the Azure 2019 virtual-machine trace. |
