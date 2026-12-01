"""Helpers that more than one test shares; not a test module itself.

    pareto_grid(alpha, n, kmin)   n sizes at the quantiles of a Pareto law, a deterministic stand-in for a draw
"""


def pareto_grid(alpha, n=20000, kmin=2.0):
    """n surge sizes at the quantiles of a Pareto law of exponent alpha above kmin, (i + 0.5) / n for i below n: a
    deterministic sample whose averages converge to the law's means without sampling noise."""
    return [kmin * (1.0 - (i + 0.5) / n) ** (-1.0 / alpha) for i in range(n)]
