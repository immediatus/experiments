"""Build the stored surge sizes from the Azure Functions 2019 trace:

    python3 data/fetch_functions.py              -> data/function_surges.json
    python3 data/fetch_functions.py --check      refetch, rebuild, and compare with the stored file
    python3 data/fetch_functions.py --out PATH   write elsewhere

Microsoft's AzurePublicDataset publishes, for a sample of the applications on Azure Functions over 14 days of July
2019, how many times each function was invoked in each minute, with its trigger type (Shahrad et al., "Serverless
in the Wild", USENIX ATC 2020; licence CC BY 4.0). This script sums the functions of each application into one
per-minute demand series over the 14 days and cuts surges from it with model/measure.py: a surge starts where a
minute's demand reaches twice the mean of the hour before it, that mean being at least ten invocations a minute,
and its size is the peak over that baseline. It stores, per application, whether every function it has is HTTP
triggered and its surge sizes to four significant digits; no identifier is stored. It also stores the fitted tail
of the same cut at three baselines, three floors and both trigger sets, since those need the series themselves.

reproduce.py never calls this script; it reads the stored file.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', 'model'), os.path.join(HERE, '..', '..', 'tools')]
from cli import options, write_text  # noqa: E402
from fetching import get_bytes  # noqa: E402
from measure import cluster_bootstrap, pareto_fit, surges  # noqa: E402

OUT = os.path.join(HERE, 'function_surges.json')
URL = ('https://github.com/Azure/AzurePublicDataset/releases/download/dataset-functions-2019/'
       'azurefunctions_dataset2019_azurefunctions-dataset2019.tar.xz')
WINDOW, FLOOR, THRESHOLD = 60, 10, 2.0
GRID = [(w, f) for w in (30, 60, 240) for f in (1, 10, 100)]


def series(archive: bytes) -> tuple[dict, dict]:
    """Per-minute invocation counts per application over the trace's fourteen days, summed over its functions, and
    whether every function of the application is triggered by HTTP."""
    apps, http = {}, {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:xz') as t:
        names = sorted(n for n in t.getnames() if 'invocations_per_function_md' in n)
        for day, name in enumerate(names):
            text = io.TextIOWrapper(t.extractfile(name), encoding='utf-8')
            r = csv.reader(text)
            next(r)
            for row in r:
                a = apps.setdefault(row[1], [0] * (1440 * len(names)))
                http[row[1]] = http.get(row[1], True) and row[3] == 'http'
                off = day * 1440
                for i, v in enumerate(row[4:1444]):
                    if v != '0':
                        a[off + i] += int(v)
    return apps, http


def stored(sizes: list[float]) -> list[float]:
    """Surge sizes as the data file keeps them, to four significant digits; the grid is fitted on the same values
    as the sections, so one configuration gives one estimate."""
    return [float('%.4g' % k) for k in sizes]


def build() -> dict:
    """The stored surge sizes per application with surges, and the fit of the tail exponent with its bootstrap
    interval for each window and floor of the grid, for all triggers and for HTTP alone."""
    archive = get_bytes(URL, timeout=600)
    apps, http = series(archive)
    rows = []
    for key in sorted(apps):
        s = surges(apps[key], WINDOW, FLOOR, THRESHOLD)
        if s:
            rows.append([1 if http[key] else 0, stored(s)])
    grid = []
    for trig in ('all', 'http'):
        for w, f in GRID:
            groups = [stored(surges(apps[k], w, f, THRESHOLD)) for k in sorted(apps) if trig == 'all' or http[k]]
            groups = [g for g in groups if g]
            ks = [k for g in groups for k in g]
            fit = pareto_fit(ks)
            lo, hi = cluster_bootstrap(groups, fit['xmin'], resamples=200, seed=7)
            grid.append({'trigger': trig, 'window': w, 'floor': f, 'apps': len(groups), 'surges': len(ks),
                         'xmin': round(fit['xmin'], 4), 'a': round(fit['a'], 4), 'lo': round(lo, 4),
                         'hi': round(hi, 4), 'tail': fit['tail'], 'ks': round(fit['ks'], 4)})
            print(grid[-1], file=sys.stderr)
    return {'source': URL, 'archive_sha256': hashlib.sha256(archive).hexdigest(), 'window': WINDOW,
            'floor': FLOOR, 'threshold': THRESHOLD, 'apps': rows, 'grid': grid}


def main(argv: list[str]) -> int:
    """Writes the surge data, or with --check rebuilds it from the archive and reports whether it is identical."""
    opts = options(argv, __doc__, flags=('--check',), values=('--out',))
    out = opts['--out'] or OUT
    data = build()
    if opts['--check']:
        with open(OUT, encoding='utf-8') as f:
            stored = json.load(f)
        same = stored == json.loads(json.dumps(data))
        print('identical' if same else 'differs')
        return 0 if same else 1
    write_text(out, json.dumps(data, separators=(',', ':'), sort_keys=True) + '\n')
    print(f'wrote {out}: {len(data["apps"])} applications with surges')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
