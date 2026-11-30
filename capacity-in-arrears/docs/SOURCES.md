# Sources

The first section is the reading record of the Kubernetes source the series simulates; the second lists every
reference the posts cite.

## Source reading record: Kubernetes HPA

Tag v1.34.0, paths under `pkg/controller/podautoscaler/` unless a full path is shown
(`apis/...` is `pkg/apis/...`). Every statement the series makes about the controller maps to one row.
The last column says whether the identical line exists at tag v1.30.0.

| Claim | File | Function | Line | Source line | Same in v1.30.0 |
|---|---|---|---|---|---|
| Replica count is computed from ready pods only | replica_calculator.go | GetResourceReplicas | 118 | `return int32(math.Ceil(usageRatio * float64(readyPodCount)))` | yes |
| Tolerance check returns the current count unchanged | replica_calculator.go | GetResourceReplicas | 112 | `if tolerances.isWithin(usageRatio) {` | NO |
| Unready pods count as 0 usage on scale-up | replica_calculator.go | GetResourceReplicas | 132 | `metrics[podName] = metricsclient.PodMetric{Value: 0}` | yes |
| Scale-up with unready pods is a separate branch | replica_calculator.go | GetResourceReplicas | 110 | `scaleUpWithUnready := len(unreadyPods) > 0 && usageRatio > 1.0` | yes |
| Missing metrics count as full request (or target) on scale-down | replica_calculator.go | GetResourceReplicas | 125 | `fallbackUtilization := int64(max(100, targetUtilization))` | yes |
| Hold if the recomputed ratio would flip direction | replica_calculator.go | GetResourceReplicas | 150 | `if tolerances.isWithin(newUsageRatio) \|\| (usageRatio < 1.0 && newUsageRatio > 1.0) \|\| (usageRatio > 1.0 && newUsageRatio < 1.0) {` | NO |
| Recomputed count uses every pod that entered the calculation | replica_calculator.go | GetResourceReplicas | 156 | `newReplicas := int32(math.Ceil(newUsageRatio * float64(len(metrics))))` | yes |
| Pending pods are grouped as unready | replica_calculator.go | groupPods | 419 | `if pod.Status.Phase == v1.PodPending {` | yes |
| During the CPU initialization period a pod is unready until one metric window after its ready transition | replica_calculator.go | groupPods | 439 | `unready = condition.Status == v1.ConditionFalse \|\| metric.Timestamp.Before(condition.LastTransitionTime.Time.Add(metric.Window))` | yes |
| After that period a pod is unready only if it has never been ready | replica_calculator.go | groupPods | 442 | `unready = condition.Status == v1.ConditionFalse && pod.Status.StartTime.Add(delayOfInitialReadinessStatus).After(condition.LastTransitionTime.Time)` | yes |
| Utilization is an integer percentage (truncated) | metrics/utilization.go | GetResourceUtilizationRatio | 49 | `currentUtilization = int32((metricsTotal * 100) / requestsTotal)` | yes |
| Tolerance band definition | replica_calculator.go | isWithin | 57 | `return (1.0-t.scaleDown) <= usageRatio && usageRatio <= (1.0+t.scaleUp)` | NO |
| Downscale stabilization takes the maximum recent recommendation | horizontal.go | stabilizeRecommendation | 972 | `} else if rec.recommendation > maxRecommendation {` | yes |
| Scale-up limit max(2 x current, 4) | horizontal.go | calculateScaleUpLimit | 1285 | `return int32(math.Max(scaleUpLimitFactor*float64(currentReplicas), scaleUpLimitMinimum))` | yes |
| Scale-up limit constants | horizontal.go | (package constants) | 62 | `scaleUpLimitFactor  = 2.0` | yes |
| External per-pod metric: ceil(usage / target per pod) | replica_calculator.go | GetExternalPerPodMetricReplicas | 392 | `replicaCountResult := math.Ceil(float64(usage) / float64(targetUsagePerPod))` | NO |
| External value metric scales the ready pod count | replica_calculator.go | getUsageRatioReplicaCount | 293 | `replicaCount = int32(math.Ceil(usageRatio * float64(readyPodCount)))` | yes |
| Default sync period 15 s | config/v1alpha1/defaults.go | RecommendedDefaultHPAControllerConfiguration | 41 | `obj.HorizontalPodAutoscalerSyncPeriod = metav1.Duration{Duration: 15 * time.Second}` | yes |
| Default downscale stabilization 5 min | config/v1alpha1/defaults.go | RecommendedDefaultHPAControllerConfiguration | 44 | `obj.HorizontalPodAutoscalerDownscaleStabilizationWindow = metav1.Duration{Duration: 5 * time.Minute}` | yes |
| Default CPU initialization period 5 min | config/v1alpha1/defaults.go | RecommendedDefaultHPAControllerConfiguration | 47 | `obj.HorizontalPodAutoscalerCPUInitializationPeriod = metav1.Duration{Duration: 5 * time.Minute}` | yes |
| Default initial readiness delay 30 s | config/v1alpha1/defaults.go | RecommendedDefaultHPAControllerConfiguration | 50 | `obj.HorizontalPodAutoscalerInitialReadinessDelay = metav1.Duration{Duration: 30 * time.Second}` | yes |
| Default tolerance 0.1 | config/v1alpha1/defaults.go | RecommendedDefaultHPAControllerConfiguration | 53 | `obj.HorizontalPodAutoscalerTolerance = 0.1` | yes |
| Default scale-up policy: 100% or 4 pods per 15 s, no stabilization | apis/autoscaling/v2/defaults.go | (package variables) | 29 | `scaleUpLimitPercent         int32 = 100` | yes |
| Per-HPA tolerance behind a feature gate | horizontal.go | tolerancesForHpa | 1445 | `allowConfigurableTolerances := utilfeature.DefaultFeatureGate.Enabled(features.HPAConfigurableTolerance)` | NO |

## Differences at v1.30.0

Five recorded lines are worded differently at v1.30.0. All five concern how the tolerance is
expressed, not what the calculation does:

- v1.30.0 has one symmetric tolerance held on the calculator and tested as
  `math.Abs(1.0-usageRatio) <= c.tolerance`. v1.34.0 has a `Tolerances` struct with separate
  scale-up and scale-down values, tested by `isWithin`, and a feature gate
  (`HPAConfigurableTolerance`) that lets one HPA override them.
- The direction-flip hold and the external per-pod rule exist at v1.30.0 with the same
  logic; only the tolerance expression inside them differs.

The ready-only ratio, the unready-as-zero rule, the pending-pod grouping, the CPU
initialization rule, integer truncation, the stabilization maximum, the scale-up limit and
all six controller defaults are identical at both tags. These statements therefore hold
for v1.30.0 through v1.34.0; line numbers are for v1.34.0.

## History, from the pull requests themselves

- kubernetes/kubernetes #33593, "HPA: Consider unready pods separately", merged
  2016-11-08. Its description gives the purpose in its own words: "pods frequently use
  extra CPU during initialization, so we want to consider them separately", and the
  effect: "unready pods cause the autoscaler to be a bit more conservative ... in
  anticipation of the new pods later becoming ready and handling load." It also states
  the rules ported here: unready pods count as 0 CPU when scaling up and are ignored when
  scaling down; a recomputation "cannot change the direction of the scale."
- #67252, "Fix HPA sample sanitization", merged 2018-08-24, and #68068, "Change CPU
  sample sanitization in HPA", merged 2018-08-31. They introduce the initialization
  period and the rule that a ready pod's sample is ignored until a full metric window
  has been collected since its transition. #67252 describes the failure it fixes: pods
  that burn CPU while initializing trigger a scale-up, and their own start-up usage then
  triggers another "even though existing pods can handle work".

What this supports: the stated purpose was start-up CPU noise and
anticipation of capacity already ordered. It does not support the claim that the maintainers
judged the documented formula unstable under delay; no description says that.

## What the documentation says (kubernetes/website, main, read 2026-10-08)

File `content/en/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale.md`, section
"Algorithm details".

- It opens: "From the most basic perspective, the HorizontalPodAutoscaler controller
  operates on the ratio between desired metric value and current metric value", followed
  by `desiredReplicas = ceil[currentReplicas x (currentMetricValue / desiredMetricValue)]`.
- Below the formula it describes the adjustments in prose: pods "set aside" when not yet
  ready or when their latest CPU sample predates readiness; missing metrics assumed at
  100% of the desired value on scale-down and 0% on scale-up; not-yet-ready pods assumed
  at 0% on scale-up; no action if the recalculated ratio "reverses the scale direction,
  or is within the tolerance".
- It states that the base ratio is calculated "using the remaining pods not set aside".
  It does not restate the formula with the ready-pod count in place of `currentReplicas`;
  the source does (`math.Ceil(usageRatio * float64(readyPodCount))`).
- It notes that "the original value for the average utilization is reported back via the
  HorizontalPodAutoscaler status, without factoring in the not-yet-ready pods or missing
  metrics, even when the new usage ratio is used". The status therefore shows a number
  the decision did not use.
- Defaults stated there: tolerance 0.1, initial readiness delay 30 seconds, CPU
  initialization period 5 minutes, downscale stabilization 5 minutes.

What this supports: the one-line formula is the documented summary and is what is
commonly quoted; the calculation as run differs from it in the ways the same page
describes. What it does not support: that the documentation is wrong or hides the behaviour.

## Default target

`pkg/apis/autoscaling/annotations.go` line 34 at v1.34.0: `const DefaultCPUUtilization = 80`,
with the comment "the default value for CPU utilization, provided no other metrics are
present". `pkg/apis/autoscaling/v2/defaults.go` line 77 applies it when an HPA specifies no
metrics. This supports saying the API's default target is 80% CPU utilization. It does not support
calling 80% an industry standard; no source read here says that.

## KEDA (documentation v2.19, kedacore/keda-docs, read 2026-10-09)

Used by the backlog study. Each line is from the named page of the documentation.

| Fact | Page | Wording or value |
|---|---|---|
| KEDA scales from 1 to N through the HPA | concepts/scaling-deployments, "Activating and Scaling thresholds" | "it is the HPA controller who takes the scaling decisions based on the configuration defined in the generated HPA" |
| KEDA itself decides only 0 to 1 and back | same page | the activation phase "only applies to 0<->1 scaling" |
| Polling interval | reference/scaledobject-spec, `pollingInterval` | default 30 seconds; from 1 to N "the HPA will also poll regularly for metrics", by default every 15 seconds |
| Metric caching | concepts/scaling-deployments, "Caching Metrics" | off by default; without it the metrics server "by default queries the scaler" on each HPA request |
| Cooldown | reference/scaledobject-spec, `cooldownPeriod` | default 300 seconds, and it "only applies when scaling to 0" |
| Replica ceiling | reference/scaledobject-spec, `maxReplicaCount` | default 100 |
| Scaling behaviour | reference/scaledobject-spec, `horizontalPodAutoscalerConfig.behavior` | passed "directly to the HPA's `behavior` field" |
| Metric type | reference/scaledobject-spec, `scalingModifiers.metricType` | `AverageValue` by default |
| Kafka lag threshold | scalers/apache-kafka, `lagThreshold` | "Target value for the total lag (sum of all partition lags)"; default 10 |
| Kafka replica cap | scalers/apache-kafka, notice | by default replicas do not exceed the number of partitions |
| SQS queue length | scalers/aws-sqs, `queueLength` | default 5; counts visible plus in-flight messages by default |
| RabbitMQ trigger modes | scalers/rabbitmq-queue, "Choosing the right trigger mode" | `QueueLength` "to keep number of messages in the queue at selected, nominal level"; `MessageRate` "to keep the consumption rate up to messages publication rate" |

With an `AverageValue` external metric the ported controller computes
`ceil(metric / target per pod)` (`GetExternalPerPodMetricReplicas`), which is the rule the
backlog study runs.

## References the posts cite

Every paper, standard and documentation set the posts cite, by part and in the order of each post's reference
list, with the passages each post quotes from it.

### Part 1: One Bit per Dead Time

| Ref | Source | Passages quoted |
|---|---|---|
| [1] | The Kubernetes Authors (2025). *kubernetes/kubernetes v1.34.0.* `pkg/apis/autoscaling/annotations.go`; `pkg/controller/podautoscaler/replica_calculator.go`, `horizontal.go` and `metrics/utilization.go`. Released 27 August 2025. | "provided no other metrics are present" |
| [2] | The Kubernetes Authors (2026). *Horizontal Pod Autoscaling*, section "Algorithm details." kubernetes.io documentation (kubernetes/website, main branch). | "From the most basic perspective, the HorizontalPodAutoscaler controller operates on the ratio between desired metric value and current metric value"; "the original value for the average utilization is reported back via the HorizontalPodAutoscaler status, without factoring in the not-yet-ready pods or missing metrics, even when the new usage ratio is used" |
| [3] | Rolik, O. & Volkov, V. (2024). *Method of horizontal pod scaling in Kubernetes to omit overregulation.* Information, Computing and Intelligent Systems, No. 5, 55-67. doi:10.20535/2786-8729.5.2024.315877. | "the over-regulation effect that occurs under certain conditions by horizontal pod autoscaling" |
| [4] | kubernetes/kubernetes pull request #33593 (2016). *HPA: Consider unready pods separately.* | "HPA: Consider unready pods separately"; "frequently use extra CPU during initialization, so we want to consider them separately."; "unready pods cause the autoscaler to be a bit more conservative"; "anticipation of the new pods later becoming ready and handling load."; "cannot change the direction of the scale." |
| [5] | kubernetes/kubernetes pull request #67252 (2018). *Fix HPA sample sanitization.* | cited for a fact stated in the post's words |
| [6] | kubernetes/kubernetes pull request #68068 (2018). *Change CPU sample sanitization in HPA.* | "even though existing pods can handle work, no problem." |
| [7] | Levin, S.A. & May, R.M. (1976). *A note on difference-delay equations.* Theoretical Population Biology 9, 178-187. | cited for a fact stated in the post's words |
| [8] | Liz, E., Tkachenko, V. & Trofimchuk, S. (2006). *Global stability in discrete population models with delayed-density dependence.* Mathematical Biosciences 199, 26-37. | cited for a fact stated in the post's words |
| [9] | Hellerstein, J.L., Diao, Y., Parekh, S. & Tilbury, D.M. (2004). *Feedback Control of Computing Systems.* Wiley-IEEE Press. | cited for a fact stated in the post's words |
| [10] | Ashby, W.R. (1956). *An Introduction to Cybernetics.* Chapman and Hall (Chapter 11, The Law of Requisite Variety). | cited for a fact stated in the post's words |
| [11] | Feldbaum, A.A. (1960-61). *Theory of Dual Control, I-IV.* Avtomatika i Telemekhanika. | cited for a fact stated in the post's words |
| [12] | Knative Authors (2026). *Configuring the Knative Pod Autoscaler* and *Autoscaling metrics.* knative.dev documentation (knative/docs, main branch). | "panic mode will be started if traffic is twice as high as the current replica population can handle" |
| [13] | Gandhi, A., Harchol-Balter, M., Raghunathan, R. & Kozuch, M.A. (2012). *AutoScale: Dynamic, Robust Capacity Management for Multi-Tier Data Centers.* ACM Transactions on Computer Systems 30(4), Article 14. | "lags in turning servers on" |

### Part 2: The Delay a Window Demands

| Ref | Source | Passages quoted |
|---|---|---|
| [1] | The Kubernetes Authors (2026). *Horizontal Pod Autoscaling*, sections "Stability of workload scale," "Stabilization window" and "Default behavior." kubernetes.io documentation (kubernetes/website, main branch). | "it is possible that the number of replicas keeps fluctuating frequently due to the dynamic nature of the metrics evaluated. This is sometimes referred to as thrashing, or flapping"; "The stabilization window is used to restrict the flapping of replica count when the metrics used for scaling keep fluctuating."; "avoids having the scaling algorithm frequently remove Pods only to trigger recreating an equivalent Pod just moments later." |
| [2] | KEDA Authors (2026). *KEDA documentation v2.19*: ScaledObject specification; Apache Kafka scaler; AWS SQS Queue scaler; RabbitMQ Queue scaler. keda.sh (kedacore/keda-docs). | "For scaling down the stabilization window is 300 seconds"; "For scaling up there is no stabilization window."; "KEDA would feed values from this section directly to the HPA's behavior field,"; "If our metric is the queue size, the threshold is 5 messages, and the current message count in the queue is 20, HPA will scale the deployment to 20 / 5 = 4 replicas, regardless of the current replica count."; "to keep number of messages in the queue at selected, nominal level"; "to keep the consumption rate up to messages publication rate" |
| [3] | The Kubernetes Authors (2025). *kubernetes/kubernetes v1.34.0.* `pkg/controller/podautoscaler/replica_calculator.go` and `horizontal.go`; `pkg/controller/controller_utils.go` (`ActivePodsWithRanks`). Released 27 August 2025. | cited for a fact stated in the post's words |
| [4] | Amazon Web Services (2026). *Scaling policy based on Amazon SQS.* Amazon EC2 Auto Scaling User Guide. | "take the acceptable latency value and divide it by the average time that an EC2 instance takes to process a message"; "A policy that targets only the number of messages in the queue does not account for the number of instances available. As a result, it can add more instances than needed while the queue drains." |
| [5] | Little, J.D.C. (1961). *A Proof for the Queuing Formula: L = λW.* Operations Research, 9(3), 383–387. | cited for a fact stated in the post's words |
| [6] | Győri, I. & Ladas, G. (1991). *Oscillation Theory of Delay Differential Equations: With Applications.* Oxford Mathematical Monographs, Oxford University Press. | cited for a fact stated in the post's words |
| [7] | Hollot, C.V., Misra, V., Towsley, D., Gong, W.-B. (2002). *Analysis and Design of Controllers for AQM Routers Supporting TCP Flows.* IEEE Transactions on Automatic Control, 47(6), 945-959. | cited for a fact stated in the post's words |
| [8] | Johari, R. & Tan, D.K.H. (2001). *End-to-end congestion control for the internet: delays and stability.* IEEE/ACM Transactions on Networking, 9(6), 818-832. | cited for a fact stated in the post's words |
| [9] | Gandhi, A., Harchol-Balter, M., Raghunathan, R. & Kozuch, M.A. (2012). *AutoScale: Dynamic, Robust Capacity Management for Multi-Tier Data Centers.* ACM Transactions on Computer Systems 30(4), Article 14. | "overshoots while scaling up capacity"; "a doubling of request rate can lead to a tripling of number of requests at a single server"; "very conservative in turning servers off" |
| [10] | Gandhi, A., Harchol-Balter, M. & Adan, I. (2010). *Server farms with setup costs.* Performance Evaluation 67(11), 1123-1138. doi:10.1016/j.peva.2010.07.004. | "counter-intuitive since not all jobs will experience the setup time" |
| [11] | Bainov, D.D. & Hristova, S.G. (2011). *Differential Equations with Maxima.* Chapman and Hall/CRC Pure and Applied Mathematics, CRC Press. | cited for a fact stated in the post's words |

### Part 3: Demand Is Not Debt

| Ref | Source | Passages quoted |
|---|---|---|
| [1] | The Kubernetes Authors (2026). *HorizontalPodAutoscaler Walkthrough*, section "Autoscaling on more specific metrics." kubernetes.io documentation (kubernetes/website, main branch). | "you can specify the following metric block to scale only on GET requests" |
| [2] | Amazon Web Services (2026). *Target tracking scaling policies for Amazon EC2 Auto Scaling.* Amazon EC2 Auto Scaling User Guide. | "the most commonly used metrics for scaling"; "will scale out the Auto Scaling group if any of the target tracking policies are ready to scale out" |
| [3] | Bronson, N., Aghayev, A., Charapko, A. & Zhu, T. (2021). *Metastable Failures in Distributed Systems.* HotOS 2021 (Workshop on Hot Topics in Operating Systems). | "a trigger causes the system to enter a bad state that persists even when the trigger is removed"; "often involving work amplification or decreased overall efficiency"; "implicit and invisible"; "the system enters a vulnerable state" |
| [4] | Huang, L., Magnusson, M., Bangalore Muralikrishna, A., Estyak, S., Isaacs, R., Aghayev, A., Zhu, T. & Charapko, A. (2022). *Metastable Failures in the Wild.* 16th USENIX Symposium on Operating Systems Design and Implementation (OSDI 22). | "by far, the most common sustaining effect is due to the retry policy, affecting more than 50% of the studied incidents" |
| [5] | Envoy Project Authors (2026). *RetryBudget*, in config.cluster.v3 CircuitBreakers. Envoy documentation. | "specifies the limit on concurrent retries as a percentage of the sum of active requests and active pending requests" |
| [6] | The Kubernetes Authors (2026). *Horizontal Pod Autoscaling*, sections "Algorithm details" and "Scaling on multiple metrics." kubernetes.io documentation (kubernetes/website, main branch). | "takes the maximum scale recommended for each metric and sets the workload to that size" |
| [7] | Alvaro, P., Isaacs, R., Majumdar, R., Muniswamy-Reddy, K.-K., Salamati, M. & Soudjani, S. (2025). *Formal Analysis of Metastable Failures in Software Systems.* arXiv:2510.03551. | "either exactly by solving a linear system or approximately through estimates of eigenvalues" |
| [8] | Habibi, F., Lorido-Botran, T., Showail, A., Sturman, D.C. & Nawab, F. (2023). *MSF-Model: Queuing-Based Analysis and Prediction of Metastable Failures in Replicated Storage Systems.* arXiv:2309.16181. | "characterize and predict metastable failures" |
| [9] | Amazon Web Services (2026). *Retry behavior*, sections "Standard mode" and "Retry settings." AWS SDKs and Tools Reference Guide (read 2026-10-22). | "a token bucket that deducts tokens for each retry and replenishes tokens when requests succeed"; "the SDK returns the error without retrying" |
| [10] | Envoy Project Authors (2026). *Adaptive Concurrency*, HTTP filters configuration reference. Envoy documentation, v1.40.0. | "dynamically adjusts the allowed number of requests that can be outstanding" |
| [11] | Netflix (2025). *concurrency-limits*, README. Netflix/concurrency-limits, release v0.5.4. | "we can use timeouts and rejected requests to aggressively back off" |

### Part 4: The Barrier the Scaler Cannot Hold

| Ref | Source | Passages quoted |
|---|---|---|
| [1] | KEDA Authors (2026). *KEDA documentation v2.19*: ScaledObject specification. keda.sh (kedacore/keda-docs). | "Optional. Default: 100" |
| [2] | Yanacek, D. (2019). *Using load shedding to avoid overload.* Amazon Builders' Library. | "In addition to bounding the size of queues, we've found it's extremely important to place an upper bound on the amount of time that an incoming request sits on a queue, and we throw it out if it's too old" |
| [3] | Gandhi, A., Harchol-Balter, M., Raghunathan, R. & Kozuch, M.A. (2012). *AutoScale: Dynamic, Robust Capacity Management for Multi-Tier Data Centers.* ACM Transactions on Computer Systems 30(4), Article 14. | "to successfully meet response time SLAs, it suffices to simply manage existing capacity carefully and not give away spare capacity recklessly" |
| [4] | Nichols, K. & Jacobson, V. (2018). *Controlled Delay Active Queue Management.* RFC 8289, IETF. | cited for a fact stated in the post's words |
| [5] | Apache HBase Authors (2026). *AdaptiveLifoCoDelCallQueue.* hbase-server, Apache HBase source (apache/hbase, master branch). | "Fail at Scale"; "if the protocol supports it" |
