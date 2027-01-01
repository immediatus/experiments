# figures/

The series' charts and diagrams, built from the frozen results so that the posts and this folder show the same numbers.
`python3 reproduce.py --figures` draws every chart from `expected/results.txt` into this folder, and
`python3 reproduce.py --figures --check` compares the drawn charts with the stored ones byte for byte.

| File | What it holds |
|---|---|
| [`figspec.py`](figspec.py) | Figure specifications for the seam-aware architecture series: each chart's axes, marks, description and caption, read from the sections of the frozen results; the posts carry the same specifications on a canvas. |
| [`diagrams.py`](diagrams.py) | The series' diagrams, as small multiples drawn by one canvas engine: components as boxes, media as capsules and edges typed by what they carry, ten for Part 1 and five to seven for each later part. The posts carry each diagram's block as this module builds it. |

## Charts

Each chart in post order, with its part and the claim its caption opens with.

| Chart | Part | What it shows |
|---|---|---|
| [`arity-mimir.svg`](arity-mimir.svg) | 1 | Replication keeps every Mimir seam off the point where arrows keep ends and copies, and only one has exactly two components. |
| [`arity-cairn.svg`](arity-cairn.svg) | 1 | Cairn v4 meets the same ground: no seam sits where arrows keep ends and copies. |
| [`grains.svg`](grains.svg) | 1 | A coarser drawing puts more seams where no line reaches. |
| [`trap.svg`](trap.svg) | 1 | One copy never fills the medium, and 9 together keep it full. |
| [`skew.svg`](skew.svg) | 1 | The more copies read a medium, the longer they disagree after it changes, up to the whole reload period. |
| [`activation.svg`](activation.svg) | 1 | Stamping a change with the moment it takes effect buys agreement with a delay. |
| [`window.svg`](window.svg) | 2 | A simultaneous change keeps a failing configuration live for most of the period its copies switch over, and the share grows with the copies. |
| [`lookback.svg`](lookback.svg) | 2 | Each raised setting moves a step of the loss, and only all seven together remove it. |
| [`census.svg`](census.svg) | 2 | Mimir's builders changed the inside of a shared medium in most releases, a few entries at a time. |
| [`decoupling.svg`](decoupling.svg) | 2 | Decoupling moved the cost of heavy reads from the writers to the strong reads. |
| [`coverage.svg`](coverage.svg) | 3 | What runs shows the network half of a system's media, and in Cairn configuration named the rest. |
| [`episodes.svg`](episodes.svg) | 3 | A medium that drives a small share of its parties' anomalies needs hundreds of incidents before causal discovery can see it. |
| [`blame.svg`](blame.svg) | 3 | Rankers of components named a party of every medium fault they saw, and missed the fault inside a component. |
| [`reach.svg`](reach.svg) | 3 | Mimir 3.2.7 has 34 causes a fault can sit in, its media and its components, and 20 of them share a signature with another. |
| [`probe.svg`](probe.svg) | 3 | Past a point, a larger probe teaches less about the medium and risks more. |
| [`commons.svg`](commons.svg) | 4 | More copies of a controller answer more queries at a longer delay, and a cap held by the queue's owner answers as many at a shorter one. |
| [`divided.svg`](divided.svg) | 4 | A limit divided over a split view admits more than the limit, and without a rejoin it keeps doing so after the network heals. |
| [`inspection.svg`](inspection.svg) | 4 | No number of inspections lifts a line past the dashed coverage. |
| [`frontier.svg`](frontier.svg) | 4 | Exact staffing makes the cost of a smaller blast radius higher than the square-root rule says, and makes some splits a waste. |
| [`nesting.svg`](nesting.svg) | 4 | A deadline nests when the caller waits longer than every attempt of the call below it, backoff included. |
| [`retries.svg`](retries.svg) | 4 | Nested retries multiply only in an outage. |
