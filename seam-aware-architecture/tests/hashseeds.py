"""Run a Python snippet once under each of the hash seeds 0 and 1, from the tests' folder, and return the words each
run printed: a determinism test asserts the two lists are equal."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def under_hash_seeds(code: str) -> list[list[str]]:
    """The words the snippet prints under PYTHONHASHSEED 0 and then 1; a run that fails raises."""
    return [subprocess.run([sys.executable, '-c', code], env=dict(os.environ, PYTHONHASHSEED=seed),
                           capture_output=True, text=True, check=True, cwd=HERE).stdout.split()
            for seed in ('0', '1')]
