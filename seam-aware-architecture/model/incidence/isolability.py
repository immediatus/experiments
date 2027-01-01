"""Part 3: which causes a rule on component symptoms can tell apart.

A cause is a medium, whose state reaches the anomalies of its parties, or a fault inside a component, whose state
reaches that component's anomaly alone, a medium of one party. Causes with the same reach form a class; under
Definition 7, for every model with a fault at one cause of a class there is a model with a fault at another giving
the same distribution of every measured variable, so a rule that knows only the anomalies and the parties names at
most one cause of each class correctly in every model.

  reach_classes(media, components)  the classes, each sorted, media by name and components as 'component:NAME', in
      the order of their first member; media without parties are not causes
  best_share(classes)               (classes, causes): the most causes such a rule can name in every model, and of how many
  mean_rule_check(register, a)      the register's mean rule against its corollary: when the most anomalous component
      is the only party of some medium, a medium of one party scores the largest anomaly, which no medium of several
      parties reaches unless all its parties are as anomalous, so the rule's first pick is a medium of one party
"""
from __future__ import annotations

from incidence.rca import register_rule


def reach_classes(media: dict[str, set[str]], components: set[str]) -> list[list[str]]:
    """The causes grouped by reach: `media` (medium -> its parties) by their party sets, and the own fault of each
    of `components` by itself alone."""
    reach: dict[frozenset, list[str]] = {}
    for m in sorted(media):
        if media[m]:
            reach.setdefault(frozenset(media[m]), []).append(m)
    for c in sorted(components):
        reach.setdefault(frozenset([c]), []).append('component:' + c)
    return sorted((sorted(v) for v in reach.values()), key=lambda v: v[0])


def best_share(classes: list[list[str]]) -> tuple[int, int]:
    """Of the cause `classes`, one cause per class at most, out of all the causes."""
    return len(classes), sum(map(len, classes))  # integer sum


def mean_rule_check(register: dict[str, list[str]], a: dict[str, float]) -> dict:
    """The register rule's first pick, and whether the corollary predicts it: `predicted_holds` is None when the most
    anomalous component (ties by name) is the only party of no registered medium, otherwise whether the first pick is
    a medium of one party as anomalous as it."""
    top = min(a, key=lambda c: (-a[c], c))
    owns_single = any(register[m] == [top] for m in register)
    ranked = register_rule(register, a)
    first = ranked[0] if ranked else None
    first_single = first is not None and len(register[first]) == 1
    holds = None
    if owns_single:
        holds = first_single and a.get(register[first][0], 0.0) == a[top]
    return {'top': top, 'owns_single': owns_single, 'first': first, 'first_single': first_single,
            'predicted_holds': holds}
