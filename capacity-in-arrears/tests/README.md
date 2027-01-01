# tests/

Every test of the experiment. `python3 reproduce.py --tests` runs the proper tests, and `python3 reproduce.py --check`
runs them before it compares every section with `expected/results.txt`. The simulation tests that
[`experiment.json`](../experiment.json) lists under `simulation_tests` run the model for a second or more, and
`python3 reproduce.py --simulation` runs them. `python3 -m unittest discover -s tests` runs every test.

| File | What it checks |
|---|---|
| [`test_backlog.py`](test_backlog.py) | Checks the backlog loop: the idealized loop of backlog_ideal decays below its critical gain and grows above it, and its growth does not depend on the size of the perturbation (the filter is positively homogeneous); the deployed loop of backlog_sim rests at its equilibrium without a step and is reproducible for a seed; and the boundary of backlog_boundary separates hunting from settling. |
| [`test_cluster_suite.py`](test_cluster_suite.py) | Checks the cluster kit's verdicts (cluster/run_suite.py) on hand-built runs whose outcome is known, in a scratch directory. Standard library only. |
| [`test_code_map.py`](test_code_map.py) | Checks that the experiment links every file of its code: each code folder has a README that links every file in it, and the experiment's README links each of those indexes. |
| [`test_hpa_port.py`](test_hpa_port.py) | Checks the port of the replica calculation against cases from the Kubernetes unit tests. |
| [`test_model.py`](test_model.py) | Checks the simulations against properties they must have whatever their inputs: work is conserved, a metric that cannot saturate sizes a step in one go, the closed forms agree with the fluid model, and the request-level simulator is deterministic for a seed. |
| [`test_setup_and_tail.py`](test_setup_and_tail.py) | Checks the request-level setup simulator of setup_sim against the closed forms of Gandhi, Harchol-Balter and Adan (2010) it is compared with, and the Monte Carlo helpers of tail_study: the quantile, the Hill estimator on a sample of known tail, and the shape of a study's output. |
