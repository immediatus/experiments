"""Every number of the seam-aware architecture series, one section per table or figure.

    python3 reproduce.py                   every section          python3 reproduce.py T3   one section
    python3 reproduce.py --check           the tests, then every section against expected/results.txt

The sections live in sections/, one module per part. Part 1 (What an Arrow Carries): T1 to T9. Part 2 (The Third
Configuration): T10 to T12, T18, T20. Part 3 (A Latent Common Cause): T13, T14, T17, T21, T23. Part 4 (Every
Control Is a Party): T15, T16, T19, T22. T1 sets Grafana Mimir 3.2.7's realised incidence against its official
drawings, from the stored files in data/ (data/manifest.json). T2 sets each Cairn version's measured incidence
against its frozen diagram; its four runs go in parallel processes. The command line is the repository's shared
tools/harness.py.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'model'), os.path.join(HERE, '..', 'tools')]

import harness
from sections import part1, part2, part3, part4

PARTS = (part1, part2, part3, part4)
SECTIONS = harness.collect({name: fn for part in PARTS for name, fn in vars(part).items()})

if __name__ == '__main__':
    sys.exit(harness.main(sys.argv[1:], HERE, SECTIONS))
