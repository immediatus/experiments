"""Where the sections find the measured inputs: data/ beside the experiment, or the folder the environment variable
SEAM_AWARE_ARCHITECTURE_DATA names, so that every section can be rerun on a freshly fetched copy without editing code.
"""
import os

ENV = 'SEAM_AWARE_ARCHITECTURE_DATA'
STORED = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')


def path(name: str, environ=None) -> str:
    """The path of the data file `name`: in the folder environ[ENV] names when it is set, else in data/. environ
    defaults to the process environment."""
    env = os.environ if environ is None else environ
    return os.path.join(env.get(ENV) or STORED, name)
