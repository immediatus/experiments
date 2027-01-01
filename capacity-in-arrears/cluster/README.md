# cluster/

A kit for testing the series' falsification criteria on a real Kubernetes cluster (kind, Kubernetes v1.34.0,
metrics-server v0.8.1, KEDA 2.19.0). The header of [`kit.py`](kit.py) sets up the cluster, and
[`run_suite.py`](run_suite.py) runs every criterion and judges it against its frozen prediction; the predictions are
in [`../docs/FALSIFICATION.md`](../docs/FALSIFICATION.md). The kit has not been run on a real cluster yet; its
verdicts are checked on hand-built runs by [`../tests/test_cluster_suite.py`](../tests/test_cluster_suite.py).

| File | What it holds |
|---|---|
| [`broker.py`](broker.py) | Message broker for the queue-consumer runs (Part 2). Standard library only. |
| [`consumer.py`](consumer.py) | Queue consumer for the queue-consumer runs (Part 2). Standard library only. |
| [`kit.py`](kit.py) | The cluster kit: the manifests of the three experiments (the CPU HPA, KEDA on demand rates, KEDA on a backlog), the pinned kind setup, and a recorder that polls kubectl. Not yet run on a real cluster. |
| [`loadgen.py`](loadgen.py) | Open-loop load generator with client timeouts and retries. Standard library only. |
| [`meter.py`](meter.py) | Demand meter for the signal runs (Part 3, F3 and F4). Standard library only. |
| [`run_suite.py`](run_suite.py) | Runs the falsification criteria of Capacity in Arrears on a kind cluster, one run at a time, and judges each criterion against its frozen prediction. Standard library only. |
| [`server.py`](server.py) | Test service for the cluster experiment. Standard library only. |
