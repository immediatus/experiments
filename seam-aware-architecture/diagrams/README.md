# diagrams/

Each Cairn version's container diagram in Mermaid, drawn the way the family's documentation draws its architecture:
boxes are components, arrows are request flow, the bucket and the log are cylinders. Each was frozen before any
mechanism of its version existed, so the instruments that later read the architecture from the running system
cannot have shaped it; [`../tests/test_history.py`](../tests/test_history.py) checks that every version with a
mechanism has its diagram. Section T2 reads v1 to v4 with
[`../model/incidence/mermaid.py`](../model/incidence/mermaid.py) and sets each against the incidence its run
measures; v5 and v6 are drawn by the same rules and are not measured against a run.

| File | What it draws |
|---|---|
| [`v1.mmd`](v1.mmd) | v1: tenant writers and readers, the distributor, the ingester, the querier and the object store. |
| [`v2.mmd`](v2.mmd) | v2: v1 plus a compactor and store-gateways in front of the object store. |
| [`v3.mmd`](v3.mmd) | v3: v2 plus a query-frontend, a query-scheduler and a results cache on the read path. |
| [`v4.mmd`](v4.mmd) | v4: v3 plus the three block caches and the ruler with its rules bucket. |
| [`v5.mmd`](v5.mmd) | v5: the same boxes and arrows as v4, because the architecture page draws neither the gossip cluster nor the runtime overrides. |
| [`v6.mmd`](v6.mmd) | v6: ingest storage as Mimir's "About ingest storage architecture" page draws it, the write path ending at Kafka and ingesters consuming partitions; zones, the partition ring and offsets are not drawn. |
