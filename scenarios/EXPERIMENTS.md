# Controlled experiments — Green NetDevOps

## Calibration and fixed protocol

The 2026-12-30 calibration (four Ready nodes, three API and three Web replicas,
50 ms CPU work per API request) gave the following results:

| Offered iterations/s (one API + one Web request) | API p95 ms | API errors | Mean cluster CPU, last 30s |
| --- | ---: | ---: | ---: |
| 25 | 99.64 | 0/3750 | 31.09% |
| 40 | 272.32 | 0/6001 | 51.46% |
| 45 | 377.65 | 0/6751 | 53.71% |
| 50 | 555.98 | 11/7500 | 60.03% |
| 55 | 1650 | 235/8251 | 67.43% |

45 iterations/s is the highest tested level with zero HTTP errors and p95 below
1 s. At this level, agents were utilized at 69.38%, 69.02%, and 74.68%;
the server was at 1.77%. At 50 iterations/s, the API showed 11 EOF failures and
p95 increased to 555.98 ms; at 55 iterations/s, it breached the 1 s latency
objective. The measured CPU recording rule sums pod CPU usage, rather than
measuring the whole host or all control-plane overhead. The contractual ~75%
global target is not claimed: the three busy agents approach saturation while
the protected server is lightly loaded. We fix 45 at peak and 4 at trough,
an 11.25:1 ratio, before the first measured run (37,950 offered iterations or
75,900 HTTP requests per reference run). No architecture or policy threshold
changes are made to force passing acceptance results.

Same setup per run: `make reset`, fresh metric check, common 10-minute low-load
warm-up with neither HPA nor engine, then a fixed 30-minute open-loop profile
(5m rise, 5m peak, 5m fall, 10m trough, 5m rise). The warm-up is outside measured
results and fills the 10-minute CPU history and expires existing cooldowns.
Each iteration offers one API and one Web request in parallel. The same
CPU-correlated iperf traffic generator runs throughout. No external targets.

A: fixed replicas and nodes; B: CPU HPA on Web and API, 50%, min 1/max 4;
C: live optimizer, existing committed rules, HPA absent. In B/C the policy
starts just before the measured k6 run, not during the common warm-up.
D is a separate sudden peak test (12m low, 1s rise, 299s peak); its results
are not mixed into A/B/C statistics.

Run 2 repetitions, in order A/B/C then C/B/A. Use the same machine plugged in
with the same OS power profile, no competing workload. Do not change any
configuration or commit between repetitions; new revisions require a new
benchmark ID. Raw output can be large. The results directories are ignored by
Git. Keep them as experiment evidence.

## Execution

Stop any existing optimizer/traffic workload first. Keep monitoring, network API
and RAPL exporter running. Export the correct local endpoints (8180 if Jenkins
uses 8080), and ensure the k6 image is pulled.

```bash
export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
export NETWORK_API_URL=http://127.0.0.1:8180
export BENCHMARK_ID=green-reference-v1
bash scenarios/run-suite.sh 1
bash scenarios/run-suite.sh 2
REPETITION=1 bash scenarios/scripts/run-experiment.sh D
python3 scenarios/scripts/analyse-experiments.py "scenarios/results/experiments/$BENCHMARK_ID"
```

Run a single comparison with `make scenario-a`, `make scenario-b`, or
`make scenario-c`; set BENCHMARK_ID and REPETITION to the intended group and
replication. The suite skips completed runs, refuses to overwrite interrupted
runs and verifies a clean Git revision for each new run. If a run is incomplete,
preserve it separately before retrying under the same predeclared protocol.
Do not kill a running transaction with SIGKILL: allow the optimizer to finish
its current action. The next experiment resets the platform; the last run
does not silently reset or erase evidence.

## Outputs and acceptance

Each run writes k6 summary, gzip-compressed raw measured k6 data, raw
Prometheus responses, long-form `metrics.csv` (15-second bins, 120 bins per
reference run), missing-value sidecar, journal subset, workload and node
snapshots and `experiment-summary.json`. HTTP bins and phases use completion
timestamps; completions in the 5s graceful stop are included in the final bin.
p95 is computed on raw HTTP request duration samples, not on averages of
percentiles. Request accounting checks per-service samples and completed
iterations against the schedule; dropped iterations are not hidden as successes.
A comparison with incomplete workload accounting or dropped iterations is
inconclusive. Keep the raw failures and investigate, not discard a poor run.

CA1 and CA4 compare matched 15s samples with >=95% coverage; missing values
are never replaced by zeros. CA2 checks combined and per-service p95 per phase
(a conservative interpretation to prevent the fast Web from hiding API
degradation). CA3 compares global HTTP error rates and flags any failed HTTP
request overlapping the whole consolidation transaction as a conservative
proxy for drain-related errors; overlap is not causal proof. CA5 counts completed
off/on cycles from the journal. CA6 requires a stopped node before the separate
sudden peak, a successful automatic restoration during the peak, an increased
Ready node count and no HTTP failures in the final 60s; transient failures
remain reported. CA7 verifies ordered journal steps in observed transactions.
CA8 requires a separately witnessed clean deployment and is not inferred from
reset. Do not automatically tear down the platform to test CA8.

The analyzer writes `comparison.csv`, `acceptance.json`, `acceptance.md`;
 comparative PASS requires both repetitions. A single repetition remains a
preliminary result. Missing evidence is marked NOT_EVALUATED or INCONCLUSIVE.

`green_total_power_watts` is an explicit power model, not a physical
measurement. `green_host_rapl_watts` is the physical host CPU package, not full
laptop power. Ready-node counts reflect Kubernetes observation delay; node
lifecycle and link operations are separately visible in the journal.
