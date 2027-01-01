"""Build the stored usage ratios from the Azure 2019 virtual-machine trace:

    python3 data/fetch_vm.py              -> data/vm_cpu_ratios.json
    python3 data/fetch_vm.py --check      refetch, rebuild, and compare with the stored file
    python3 data/fetch_vm.py --out PATH   write elsewhere

Microsoft's AzurePublicDataset V2 publishes, for a sample of the virtual machines in Azure over 30 days of 2019, the
minimum, maximum and average CPU utilization of each machine in every five-minute interval, and a table of the
machines with their lifetimes and workload category (Cortez et al., "Resource Central", SOSP 2017; licence
CC BY 4.0). This script takes the machines that ran through the whole first day, collects the five-minute averages
of that day, and stores per machine its category (Interactive, Delay-insensitive or Unknown), its mean utilization
and the ratios of its 50th, 90th and 95th percentiles to that mean, which is the q of Part 1: the percentile the
vertical autoscaler sizes from over the mean the horizontal one holds. No identifier is stored.

Five-minute averages smooth out the shorter peaks the vertical autoscaler's per-minute samples see, so these ratios
are lower than a per-minute q would be. reproduce.py never calls this script; it reads the stored file.
"""
from __future__ import annotations

import array
import gzip
import json
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'tools')]
from cli import options, write_text  # noqa: E402
from fetching import download  # noqa: E402

OUT = os.path.join(HERE, 'vm_cpu_ratios.json')
BASE = 'https://github.com/Azure/AzurePublicDataset/releases/download/dataset-v2/'
TABLE = 'trace_data_vmtable_vmtable.csv.gz'
READINGS = ['trace_data_vm_cpu_readings_vm_cpu_readings-file-%d-of-195.csv.gz' % i for i in range(1, 8)]
DAY = 86400
MIN_SAMPLES = 250


def fetch(name: str, work: str) -> str:
    """The trace file name, downloaded into work unless it is already there; its path."""
    return download(BASE + name, os.path.join(work, name))


def percentile(s: list[float], p: float) -> float:
    """The p-th percentile of a sorted list, interpolating linearly between neighbours."""
    x = p * (len(s) - 1)
    lo = int(x)
    return s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (x - lo)


def build(work: str) -> dict:
    """For every machine that runs the whole first day, its category and percentiles of its readings over that day."""
    full, cat = {}, {}
    with gzip.open(fetch(TABLE, work), 'rt', encoding='utf-8') as f:
        for line in f:
            p = line.rstrip().split(',')
            if int(p[3]) <= 0 and int(p[4]) >= DAY:
                full[p[0]] = array.array('d')
                cat[p[0]] = p[8][0]
    for name in READINGS:
        with gzip.open(fetch(name, work), 'rt', encoding='utf-8') as f:
            for line in f:
                t, _, rest = line.partition(',')
                if int(t) >= DAY:
                    continue
                vm, _, vals = rest.partition(',')
                a = full.get(vm)
                if a is not None:
                    a.append(float(vals.rsplit(',', 1)[1]))
    rows = []
    for vm, a in full.items():
        if len(a) < MIN_SAMPLES:
            continue
        s = sorted(a)
        mean = math.fsum(s) / len(s)
        if mean <= 0:
            continue
        rows.append([cat[vm], round(mean, 2), round(percentile(s, 0.5) / mean, 3),
                     round(percentile(s, 0.9) / mean, 3), round(percentile(s, 0.95) / mean, 3)])
    rows.sort()
    return {'source': BASE, 'files': [TABLE] + READINGS, 'day_seconds': DAY, 'min_samples': MIN_SAMPLES,
            'columns': ['category', 'mean_util_percent', 'p50_over_mean', 'p90_over_mean', 'p95_over_mean'],
            'machines': rows}


def main(argv: list[str]) -> int:
    """Writes the machine data, or with --check rebuilds it from the trace and reports whether it is identical."""
    opts = options(argv, __doc__, flags=('--check',), values=('--out',))
    out = opts['--out'] or OUT
    work = os.environ.get('VM_TRACE_DIR') or tempfile.mkdtemp()
    data = build(work)
    if opts['--check']:
        with open(OUT, encoding='utf-8') as f:
            same = json.load(f) == json.loads(json.dumps(data))
        print('identical' if same else 'differs')
        return 0 if same else 1
    write_text(out, json.dumps(data, separators=(',', ':')) + '\n')
    print(f'wrote {out}: {len(data["machines"])} machines')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
