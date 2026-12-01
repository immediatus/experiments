"""Where the sections find their stored inputs: the measured data in data/ beside the experiment, or the folder the
environment variable CORRECT_IN_ISOLATION_DATA names, so that every section can be rerun on a freshly fetched copy
without editing code; and the cluster kit's recorded runs in cluster/recorded/.
"""
import os

ENV = 'CORRECT_IN_ISOLATION_DATA'
STORED = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')


def path(name: str, environ=None) -> str:
    """The path of the data file `name`: in the folder environ[ENV] names when it is set, else in data/. environ
    defaults to the process environment."""
    env = os.environ if environ is None else environ
    return os.path.join(env.get(ENV) or STORED, name)


RECORDED = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'cluster', 'recorded')


def recorded(name: str) -> str:
    """The path of a run the cluster kit recorded, cluster/recorded/<name>."""
    return os.path.join(RECORDED, name)
