"""Typed incidence of logical components on media, from three stored inputs.

A role row says that a module, when it runs, reads, writes or controls a kind of medium. A component touches the
medium when (M2 of the measurement design) the module is in the component's dependency closure AND the row's
enabling flag holds in the component's arguments. The medium's identity comes from the component's own flags
(bucket name, cache address, ring prefix and key), so two caches are two media and one cache used by two
subsystems is one. A row whose identity or required flag is absent forms no incidence; it is recorded as dropped,
because a module in the closure without the flag that would connect it is itself a finding: either the module
runs unconnected, or it does not start and the component falls back to defaults. A row marked `lazy` belongs to
a module that starts only when another row uses it, so its silence is not recorded.
"""
from __future__ import annotations

import re

_SCHEME = re.compile(r'^(?:dns\+|dnssrv\+|dnssrvnoa\+|dns:///|https?://)')
_SUFFIX = re.compile(r'-(?:discovery|headless)$')


def normalise(value: str) -> str:
    """An address becomes the service it names; any other value is kept as it is."""
    if not (_SCHEME.match(value) or '.svc' in value):
        return value
    host = _SCHEME.sub('', value).split('/')[0].split(':')[0].split('.')[0]
    return _SUFFIX.sub('', host)


def medium_id(row: dict, component: str, args: dict[str, str]) -> str | None:
    """`kind:identity` for the row as configured on the component, or None when a required part is absent."""
    parts = []
    for part in row['identity']:
        if part.get('self'):
            parts.append(component)
        elif 'const' in part:
            parts.append(part['const'])
        elif part['flag'] in args:
            parts.append(normalise(args[part['flag']]))
        elif 'default' in part:
            parts.append(part['default'])
        else:
            return None
    return f"{row['kind']}:{''.join(parts)}"


def incidence(components: dict[str, dict], closures: dict[str, set[str]], roles: list[dict],
              dropped: list | None = None) -> dict[tuple[str, str], dict[str, set[str]]]:
    """(component, medium) -> {role: {subroles}}, where '' marks a row with no sub-role. `dropped` collects rows whose
    module is in the closure but whose connecting flag is absent."""
    out: dict[tuple[str, str], dict[str, set[str]]] = {}
    for name in sorted(components):
        comp = components[name]
        args = comp['args']
        for r in roles:
            if r['module'] not in closures[name]:
                continue
            if r.get('only_targets') and comp['target'] not in r['only_targets']:
                continue
            en = r.get('enabled_by')
            if en and args.get(en['flag']) != en['value']:
                continue
            missing = [f for f in r.get('requires', []) if f not in args]
            mid = None if missing else medium_id(r, name, args)
            if mid is None:
                if dropped is not None and not r.get('lazy'):
                    flag = missing[0] if missing else next(p['flag'] for p in r['identity']
                                                           if 'flag' in p and p['flag'] not in args
                                                           and 'default' not in p)
                    dropped.append({'component': name, 'module': r['module'], 'kind': r['kind'],
                                    'role': r['role'], 'reason': f'{flag} absent'})
                continue
            out.setdefault((name, mid), {}).setdefault(r['role'], set()).add(r.get('subrole') or '')
    return out


def arity(inc: dict[tuple[str, str], dict], replicas: dict[str, int]) -> dict[str, dict]:
    """Per medium: logical arity |P_m|, instance arity n_m = sum of r_c over parties, and the sorted parties."""
    parties: dict[str, set[str]] = {}
    for comp, med in inc:
        parties.setdefault(med, set()).add(comp)
    return {m: {'logical': len(p), 'instance': sum(replicas[c] for c in p), 'parties': sorted(p)}
            for m, p in sorted(parties.items())}
