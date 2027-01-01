"""Run Cairn in real mode: one OS process per node of a version's configuration, on loopback ports.

    python3 realmode/supervise.py CONFIG BASE

CONFIG is a version's configuration file, such as the output of `cairn.versions.v1.load()` written as JSON, and
BASE a directory for the run. The supervisor starts every node through this script (`--node NAME CONFIG BASE`),
marks BASE/_ready/ALL once all of them serve, and stops them on SIGTERM or SIGINT; model/cairn/supervisor.py
describes the run. Real mode produces configuration, traces and history, never numbers.
"""
import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')]

from cairn import supervisor  # noqa: E402

if __name__ == '__main__':
    sys.exit(supervisor.main(sys.argv[1:], os.path.abspath(__file__)))
