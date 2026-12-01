"""Random draws that more than one simulation uses, each written once so that every module and section draws the
same way from the same seeded random.Random.

Shared parameters:
- rng: a seeded random.Random, owned by the caller, so that a run is reproducible from its seed
"""


def pareto_draw(rng, alpha: float, xmin: float = 1.0) -> float:
    """One draw from a Pareto law with tail exponent alpha (> 0; survival (x / xmin)^-alpha) above xmin, by inverse
    transform of one uniform: xmin (1 - U)^(-1 / alpha). The result has the unit of xmin."""
    return xmin * (1.0 - rng.random()) ** (-1.0 / alpha)
