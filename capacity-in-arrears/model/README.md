# model/

The port of the Kubernetes HPA replica calculation and the simulations built on it, standard library only. No module
runs on its own: [`../reproduce.py`](../reproduce.py) and [`../tests/`](../tests/README.md) call them.

| File | What it holds |
|---|---|
| [`backlog_boundary.py`](backlog_boundary.py) | Deployed backlog loop (ported HPA) against the idealized boundary. |
| [`backlog_ideal.py`](backlog_ideal.py) | Idealized backlog loop, to locate its stability boundary. |
| [`backlog_sim.py`](backlog_sim.py) | Queue-length (backlog) scaling through the ported HPA, as KEDA configures it by default. |
| [`formulas.py`](formulas.py) | The closed-form results of the series, one function each, so every section that compares a simulation with a formula uses the same formula. Numbering follows the posts. |
| [`hpa_port.py`](hpa_port.py) | Plain-Python port of the Kubernetes HPA replica calculation. |
| [`loop_sim.py`](loop_sim.py) | Fluid simulation of one Deployment under the ported HPA, with client timeouts, retries, wasted work, an optional admission bound, and a choice of scaling signal. |
| [`request_sim.py`](request_sim.py) | Request-level check of the trap condition (the fluid model has no randomness). |
| [`setup_sim.py`](setup_sim.py) | Request-level check against exact results for server farms with setup times. |
| [`tail_study.py`](tail_study.py) | Monte Carlo: overload factor K ~ Pareto(alpha), x_min 1.5, applied as a sustained step. Reports how the tail of K maps onto recovery time and onto size (backlog, loss, overshoot). |
