"""Cairn's versions: one configuration file and one assembly per version."""


def role_names(cfg: dict, role: str) -> list[str]:
    """The names of the configuration's nodes of `role`, sorted."""
    return sorted(n for n, node in cfg['nodes'].items() if node['role'] == role)
