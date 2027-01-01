# realmode/

The command line of real mode: Cairn on one machine, one OS process per node, on loopback ports. Real mode produces
configuration, traces and history, never numbers; every number comes from the deterministic simulation. The
library it runs is [`../model/cairn/supervisor.py`](../model/cairn/supervisor.py), and it deploys the versions a
test deploys on the real runtime: v1 whole, and the roles of v6 that v6's `REAL_ROLES` name (the write path and a
strong read, rings on Consul). The other versions, and a v6 configuration that asks for more, are refused by name.

```bash
python3 realmode/supervise.py CONFIG BASE
```

CONFIG is a version's configuration as JSON, such as [`../model/cairn/versions/v1.json`](../model/cairn/versions/v1.json),
and BASE a directory for the run. The supervisor writes the address book to `BASE/addresses.json`, starts every node
through this script, marks `BASE/_ready/ALL` once all of them serve, and stops them on SIGTERM or SIGINT.

| File | What it holds |
|---|---|
| [`supervise.py`](supervise.py) | Run Cairn in real mode: the supervisor's command line, and each node's (`--node NAME CONFIG BASE`). |
