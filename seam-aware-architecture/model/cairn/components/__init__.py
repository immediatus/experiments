"""Cairn's components: the parties the version history adds, each written over `rt`."""

# Kubernetes' crash-loop backoff, in seconds: a container whose start fails is started again after the first, doubling
# up to the second (kubelet's 10 s and 5 minutes). Every component that fails `starting` waits it.
CRASH_LOOP_BACKOFF = (10.0, 300.0)
