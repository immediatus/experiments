# sections/

The sections [`../reproduce.py`](../reproduce.py) collects, one module per post: a function `tN` per table or figure,
printing a header line starting `TN ` and then its rows. [`../docs/SECTIONS.md`](../docs/SECTIONS.md) says what each prints, and
[`../expected/results.txt`](../expected/results.txt) holds their frozen output.

| File | Sections |
|---|---|
| [`__init__.py`](__init__.py) | The sections reproduce.py collects, one module per post: post1 to post4 (T1 to T65). |
| [`post1.py`](post1.py) | Sections of Post 1, the human ledger: T1 to T10; the life of a design: T26; cross-communication: T27; review traces: T28; stochastic members: T46; strategic voting at unanimous gates: T48. T7, the write-back, is quoted in Post 2. |
| [`post2.py`](post2.py) | Sections of Post 2, scaling to agents and the blueprint: T11 to T21, T24, T25, T38; and the calibration of Post 1: T22, T23. |
| [`post3.py`](post3.py) | Sections of Post 3, AI as an instrument for human review: reading a long design (T29), mediation for agreement and for difference (T30), a two-sided debate against a single advocate (T31), positional recall calibrated to published measurements (T32), the critic and tuning (T33), the region of instrument combinations (T34), instruments that share a source (T35), roles of one model stacked against the floor, with and without an evidence channel (T36), the exact majority error of a correlated panel, which sets the upper edge of the capture band (T37), and the human energy budget: the meeting's mesh of settlements against the unrouted protocol's star (T39); then the Residual Protocol's results: the accuracy-correlation plane beyond Part 1's levers (T40), routed review (T41), the blind-spot exhaust (T42) and the amendment of a design into the approvers' win-set (T43). T39 and T40, the energy budget and the plane of accuracy and correlation, are quoted in Post 4 as well. |
| [`post4.py`](post4.py) | Sections of Post 4, the attention budget: the decision window measured on the IESG's public ballots: T44; the two clocks of a review: T45; the attention budget as rational inattention: T47; the Rust project's design proposals: T49. |
