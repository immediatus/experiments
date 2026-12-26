"""Per-tenant limits held in memory, for tests of what a component does with a limit. How a change reaches a component
through the ConfigMap, the kubelet and the reload is tests/test_media_overrides.py's subject."""


class FixedLimits:
    def __init__(self, defaults, **tenants):
        self.defaults, self.tenants = dict(defaults), {t: dict(v) for t, v in tenants.items()}

    def get(self, tenant, name):
        return self.tenants.get(tenant, {}).get(name, self.defaults[name])
