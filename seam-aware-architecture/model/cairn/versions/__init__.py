"""Cairn's versions: one configuration file and one assembly per version."""


def role_names(cfg: dict, role: str) -> list[str]:
    """The names of the nodes of `role` in the configuration `cfg`, sorted."""
    return sorted(n for n, node in cfg['nodes'].items() if node['role'] == role)
