# Falsification Criteria

Each part of the series ends with observations on a real cluster that would refute it, each with the
condition, the prediction and what would count as a refutation. Most are predictions: the posts were written
without running them, and nothing here claims they have been confirmed. Three are tested on the released Kubernetes
API server and controllers by the [cluster kit](../cluster/README.md), with nodes emulated, in T132 and T133. Six are
tested on public data, the measured usage ratios, surge tails, list times and published chart defaults of T122 to
T131, and say what a larger or different population would have to show to refute them. The full wording is in each
post; anyone with a cluster can test them and report the outcome, refutations included, as
[Reporting a run](#reporting-a-run) describes.

## Status

| Criterion | Post | What it tests | Predictions from | Status |
|---|---|---|---|---|
| F1 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | No rest on a shared metric | T2, T3 | predicted, not yet run |
| F2 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | The band | T2, T22 | predicted, not yet run |
| F3 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | Requested capacity held | T3, T23 | predicted, not yet run |
| F4 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | Coupling in the split pairing | T5, T39 | predicted, not yet run |
| F5 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | A custom metric that depends on CPU | T19 | predicted, not yet run |
| F6 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | The staircase signature | T23 | predicted, not yet run |
| F7 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | The tail reverses the drift | T90, T92 | predicted, not yet run |
| F8 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | A supervisor that saturates | T91 | predicted, not yet run |
| F9 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | Memory the state does not show | T103 | predicted, not yet run |
| F10 | [Two Setpoints for One Number](https://e-mindset.space/blog/correct-in-isolation-part1-two-setpoints-for-one-number/) | Where measured workloads sit | T122, T123 | measured on public data, as predicted |
| F11 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | Every round waits | T6, T27 | predicted, not yet run |
| F12 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | The cost of nesting | T6, T7 | predicted, not yet run |
| F13 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | Headroom by the round | T8 | predicted, not yet run |
| F14 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | The penalty near a boundary | T25, T26 | predicted, not yet run |
| F15 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | Headroom by the clock | T28 | predicted, not yet run |
| F16 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | Remember with pods | T33 | predicted, not yet run |
| F17 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | Release or hold | T30 | predicted, not yet run |
| F18 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | The hazard rule | T36, T38 | predicted, not yet run |
| F19 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | The lagged rule | T40 | predicted, not yet run |
| F20 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | A calm time and a heavy shortfall | T94 | predicted, not yet run |
| F21 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | A cap that hides the tail | T96 | predicted, not yet run |
| F22 | [Headroom Bought by the Round](https://e-mindset.space/blog/correct-in-isolation-part2-headroom-bought-by-the-round/) | Measured surge tails | T124 | measured on public data, as predicted |
| F23 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | Each safeguard alone | T12, T41 | predicted, not yet run |
| F24 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | The second wave | T10, T42 | predicted, not yet run |
| F25 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | Rejections, not queues | T45 | predicted, not yet run |
| F26 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | Saturation needs a long cycle | T41 | predicted, not yet run |
| F27 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | A sharp onset | T41, T43, T46 | predicted, not yet run |
| F28 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | What a restart resets | watch_cache_history.go (oldestServableLocked) | predicted, not yet run |
| F29 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | From seats to seconds | T86 | predicted, not yet run |
| F30 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | A rolling restart | T87 | predicted, not yet run |
| F31 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | Contracts that hold in a storm | T97 | predicted, not yet run |
| F32 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | Total work decides | T98, T135 | predicted, not yet run |
| F33 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | A split that ends a storm | T99 | predicted, not yet run |
| F34 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | A partition that outlasts the history | tla | predicted, not yet run |
| F35 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | A storm that spreads | T105 | predicted, not yet run |
| F36 | [A Watch Delayed Becomes a List](https://e-mindset.space/blog/correct-in-isolation-part3-a-watch-delayed-becomes-a-list/) | Measured list times | T128 | measured on public data, as predicted |
| F37 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | Recovery stops at cycles | T13 | as predicted on the released API server and ReplicaSet controller, [cluster kit](../cluster/README.md), T132 |
| F38 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | Every guarantee holds | T13 | predicted, not yet run |
| F39 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | A component that cannot heal | T47 | predicted, not yet run |
| F40 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | The stuck eviction | T47 | predicted, not yet run |
| F41 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | A finite life | T48 | predicted, not yet run |
| F42 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | Configurations kept on disk | KEP-5793 | predicted, not yet run |
| F43 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | Two real defaults | T89 | predicted, not yet run |
| F44 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | A giant stranded core | T100 | predicted, not yet run |
| F45 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | A relaxation that misses an edge | T101 | predicted, not yet run |
| F46 | [The Guarantee Nobody Breaks](https://e-mindset.space/blog/correct-in-isolation-part4-the-guarantee-nobody-breaks/) | Cycles between published defaults | T126 | measured on public data, as predicted |
| F47 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | Idempotence is the weakest | T15 | predicted, not yet run |
| F48 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | One pass per inversion | T15, T16 | predicted, not yet run |
| F49 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | A match link is never repaired | T50 | as predicted on the released API server, [cluster kit](../cluster/README.md), T133 |
| F50 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | A clean last pass misses a match link | T52 | predicted, not yet run |
| F51 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | A second admission decides | T52 | predicted, not yet run |
| F52 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | Once is a match link | T82 | as predicted on the released API server, [cluster kit](../cluster/README.md), T133 |
| F53 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | The writer called again wins | T83 | predicted, not yet run |
| F54 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | What the patch trail shows | T84 | predicted, not yet run |
| F55 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | A writer outside the chain | Dynamic Admission Control rules, resize subresource | predicted, not yet run |
| F56 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | The autoscaler's own webhook | VPA sidecar documentation, AEP-8905, Istio injector source | predicted, not yet run |
| F57 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | Iteration reaches the fixed point | T102 | predicted, not yet run |
| F58 | [The Second Pass Is the Last](https://e-mindset.space/blog/correct-in-isolation-part5-the-second-pass-is-the-last/) | Published webhooks run once | T127 | measured on public data, as predicted |
| F59 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Seams of every size, order | T53 | predicted, not yet run |
| F60 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | One pass per inversion, on every path | T54, T55 | predicted, not yet run |
| F61 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Seams of every size, assumption | T17, T53 | predicted, not yet run |
| F62 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | The series' tests, where they are exact | T17, T41, T54 | predicted, not yet run |
| F63 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Two settings for one order | T88 | predicted, not yet run |
| F64 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | A controller fails where its model does | T91, T96, T99, T101 | predicted, not yet run |
| F65 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | The tolerance that stops the drift caps the surge | T109 | predicted, not yet run |
| F66 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | An onset in proportion to the share | T110 | predicted, not yet run |
| F67 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | The size of a seam, computed | T111 | predicted, not yet run |
| F68 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | The state seam's size is a floor | T111 | predicted, not yet run |
| F69 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | A small test keeps the ratio | T112 | predicted, not yet run |
| F70 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Omissions err toward passing | T115 | predicted, not yet run |
| F71 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Three ways off one cycle | T116 | predicted, not yet run |
| F72 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | A fix in ratio order reopens a seam | T117 | predicted, not yet run |
| F73 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Pairs name the cause and miss the casualties | T129, T131 | measured on public data, as predicted |
| F74 | [Every Pair Passes](https://e-mindset.space/blog/correct-in-isolation-part6-every-pair-passes/) | Preconditions become outcomes | T126, T132 | predicted, not yet run |

A status changes only with a reported run: `as predicted`, `not as predicted`, or `REFUTED`, with a
link to the report. A refuted claim is rewritten in the post, not softened.

## Reporting a run

The [cluster kit](../cluster/README.md) replays three criteria with emulated nodes; a run on a real cluster states its setup in full. It attaches:

- the Kubernetes version and the configuration of every mechanism involved: the HorizontalPodAutoscaler
  and VerticalPodAutoscaler objects (Part 1), the autoscaler behavior fields and the Cluster Autoscaler
  flags, including `--scale-down-unneeded-time` and `--scan-interval` (Part 2), the API server's request
  timeout and the flow schemas and priority levels the informers fall into (Part 3), and every webhook configuration
  with its failure policy, selectors and match conditions, with any disruption budgets (Part 4), and the names and order of every mutating webhook configuration with each webhook's reinvocation policy (Part 5);
- the trace the criterion names, as exported metrics over the whole run: replica counts and recommendations
  for Part 1; pod readiness, pending pods and node counts with timestamps for Part 2;
  `apiserver_request_total` by verb and resource, `apiserver_flowcontrol_rejected_requests_total` by
  reason and `apiserver_flowcontrol_request_wait_duration_seconds` for Part 3;
  `apiserver_admission_webhook_rejection_count` by error type, replica counts and the drain's eviction responses for Part 4;
  the audit events of the admissions, at the `Metadata` level or higher, with their `mutation.webhook.admission.k8s.io` annotations, and the admitted and dry-run objects for Part 5;
- the trigger, with its start, its length and the share of clients or demand it affected;
- for F74, the report of the [seam audit](../audit/README.md) on the configurations exported before the loss, and whether pods were admitted again without a manual change;
- the section of `reproduce.py` whose prediction the run is compared with, and the inputs changed to match
  the cluster, so that the prediction can be recomputed.

A run that cannot meet a criterion's condition, for example because a mechanism cannot be configured as the
criterion requires, is reported as such and leaves the status unchanged.
