# figures/

The series' 24 charts, built from the frozen results so that the posts and this folder show the same numbers.
`python3 reproduce.py --figures` draws them from `expected/results.txt` into this folder, and
`python3 reproduce.py --figures --check` compares the drawn charts with the stored ones byte for byte.

| File | What it holds |
|---|---|
| [`figspec.py`](figspec.py) | Figure specifications for Capacity in Arrears: each chart's axes, marks, description and caption, read from the sections of the frozen results; the posts carry the same specifications on a canvas. |

## Charts

Each chart in the order figspec builds it, with its part and the claim its caption opens with.

| Chart | Part | What it shows |
|---|---|---|
| [`stale.svg`](stale.svg) | 1 | The largest gain at which the stale ratio rule still settles, against how many sync periods old its replica count is. |
| [`staircase-time.svg`](staircase-time.svg) | 1 | Time until capacity meets the load against the size of the overload, on a log scale. |
| [`staircase-backlog.svg`](staircase-backlog.svg) | 1 | Peak backlog against the size of the overload, both on log scales. |
| [`staircase.svg`](staircase.svg) | 1 | Pods ordered after a load step of 3x, 10x and 30x in the running specimen, on a doubling scale. |
| [`frontier.svg`](frontier.svg) | 1 | The achievable region of Definition 3 for a thirtyfold overload. |
| [`hottest.svg`](hottest.svg) | 1 | The hottest whole-percent target for each overload and round budget, from the hottest-target condition with the limit equal to the request. |
| [`efficiency-time.svg`](efficiency-time.svg) | 1 | What degradation under load does to the time until capacity meets the load, for a tenfold and a thirtyfold overload. |
| [`efficiency-peak.svg`](efficiency-peak.svg) | 1 | The same runs, peak pods over pods needed. |
| [`phi.svg`](phi.svg) | 2 | Φ(w), the standing delay the idealized loop needs, against the window measured in dead times. |
| [`agreement.svg`](agreement.svg) | 2 | The prediction lands within 6% on average and 14% at worst. |
| [`cost.svg`](cost.svg) | 2 | What stability costs at a 90-second dead time and the default window: every quantity changes regime at the same standing delay, and noise widens the band without moving the boundary. |
| [`hunt.svg`](hunt.svg) | 2 | Pods each minute over the last hour of a twenty-hour run, with demand flat at two hundred pods' worth, a 90-second dead time and the default 300-second window. |
| [`reach.svg`](reach.svg) | 1 | One sync of the ported CPU calculation, swept over the pods already ordered. |
| [`backlog-rule.svg`](backlog-rule.svg) | 2 | The ported external per-pod calculation swept over the backlog, for three current replica counts. |
| [`boundary-window.svg`](boundary-window.svg) | 2 | The smallest standing delay at which the deployed loop stops hunting, against the window, for four dead times. |
| [`trap.svg`](trap.svg) | 3 | Recovery time of a fixed-capacity service after a 300-second tenfold spike, against A·ρ. |
| [`scaler.svg`](scaler.svg) | 3 | An autoscaler that counts first attempts only holds ρ at its target, so it lands at A·ρ = A × target. |
| [`anatomy-first.svg`](anatomy-first.svg) | 3 | The first-attempt scaler provisions exactly the need, and the need is spent entirely on debt. |
| [`anatomy-ingress.svg`](anatomy-ingress.svg) | 3 | The ingress-rate scaler under the same step and on the same scales. |
| [`ceiling.svg`](ceiling.svg) | 4 | A replica ceiling against the amplified load. |
| [`time-size.svg`](time-size.svg) | 4 | Size against time under heavy-tailed overloads, at matching percentiles. |
| [`tail.svg`](tail.svg) | 4 | What an admission bound does to the tail, in 99th percentiles over 3,000 heavy-tailed overloads. |
| [`map.svg`](map.svg) | 4 | Every signal and lever on one map, for a sustained tenfold step with a 10-second timeout: each by the pods it holds over the hour per pod of stepped demand and the work it loses. |
| [`hill.svg`](hill.svg) | 4 | How sure the tail indices are. |
