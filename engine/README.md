# Green NetDevOps — Optimization engine (R4)

Host-side Python controller for the four-node k3d Green NetDevOps laboratory.
The engine is rule-based, not an ML predictor. It collects verified platform
observations, evaluates historical conditions, applies guarded actions and
records outcomes. It is **read-only by default**.

Reference: technical contract v1.2, section 5 and the detailed R4 task plan.
See [CONTRACT-NOTES.md](CONTRACT-NOTES.md) for the proposed clarification:
sustained actual CPU pressure can also trigger restoration. The shared
contract document is not automatically changed by this implementation.

## 1. Installation and local validation

From the repository root:

```bash
python3 -m venv engine/.venv
source engine/.venv/bin/activate
python -m pip install -e 'engine[dev]'

ruff check engine
ruff format --check engine
python -m pytest engine/tests -q
green-optimizer --check-config
```

Python 3.12 or later is required. Unit and integration tests use mocks;
they do not require a running Kubernetes cluster, Docker laboratory or
Prometheus. The HTTP exposition test opens a local ephemeral port.

`--check-config` validates YAML and environment settings without contacting
external services. It does not prove that the laboratory is running.

## 2. Configuration

Environment variables are read by the process; a `.env` file is not loaded
automatically. The root Makefile can export the shared settings.

| Variable | Default |
| --- | --- |
| `K3D_CLUSTER_NAME` | `green` |
| `KUBECONFIG` | `~/.kube/green-netdevops.yaml` |
| `PROMETHEUS_URL` | `http://localhost:9090` |
| `NETWORK_API_URL` | `http://127.0.0.1:8080` |
| `ENGINE_RULES_FILE` | `engine/config/rules.yaml` |
| `DECISION_LOG` | `engine/logs/decisions.jsonl` |
| `DRY_RUN` | `true` |
| `RUN_ID` | empty; the process then generates an identifier |

Relative file paths resolve from the project root. Select the dedicated lab
kubeconfig, not a production cluster. The rules file contains the agreed
30-second loop, thresholds, observation windows and protections.
Cooldowns cannot be weakened below their agreed minimums; the drain timeout
remains configurable based on E5. Changes to policy must be justified and
coordinated, not made in the middle of an experiment.

### First startup: initialize the journal once

If the journal has never existed and there is no unfinished transaction:

```bash
python -m optimizer.init_journal
```

Initialization refuses to overwrite an existing journal or to ignore a
pending action. Do not remove a journal simply to bypass a safe-mode block.

### Run in dry-run (after the laboratory services are available)

```bash
DRY_RUN=true green-optimizer --once
DRY_RUN=true green-optimizer
```

`--once` executes one cycle and exits. It can legitimately report a skipped
decision; its successful exit does not imply that an optimization was
performed. Stop a continuous run with Ctrl+C; the process completes its
current guarded cycle and closes the metrics server.

Node-action executors are not loaded in dry-run, so R1's `nodes.py` is not
required for evaluating decisions. Workload discovery and rightsizing plans
remain available. Kubernetes patches, Docker start/stop and network POST
mutations are forbidden in dry-run.

### Live mode — only after integration approval

All services and the R1 node driver must be delivered and verified before
running the following command on the isolated lab:

```bash
DRY_RUN=false green-optimizer
```

If R1's driver is absent or does not provide callable start/stop functions,
the process refuses live mode before creating external clients. The
executor still revalidates real platform state and individual actions
even when all adapters are available. Startup recovery is normally
evaluated before ordinary optimization.

## 3. Architecture and decisions

```text
Prometheus + Kubernetes + Docker + network API
                 |
          PlatformCollector
                 |
       historical rules + guards
                 |
       OptimizerRuntime (one cycle)
                 |
       +---------+---------+
       |         |         |
 consolidate   restore   rightsize
       |         |         |
       +---- journal + transactions ----+
                 |
       optimizer metrics on host :8000
```

- **Consolidation:** application CPU requests divided by capacity remaining
  after one node is stopped must stay below 60% for 120 seconds. Projected
  actual usage must not exceed 75%. Stop agent-2 before agent-1.
- **Restoration:** requests or actual CPU usage must independently exceed
  75% for 60 seconds, or an application pod must be unschedulable due to CPU.
  Restore agent-1 before agent-2. The actual usage condition is the documented
  proposed amendment in CONTRACT-NOTES.md.
- **Rightsizing:** continuous CPU usage/request ratio below 0.30 for 300
  seconds; new request = p95 CPU usage over 10 minutes × 1.5, rounded up
  to whole millicores, with a floor of 50m. At most one action per cycle.
  Only safe supported workloads are considered: stable Deployments or
  StatefulSets, all replicas eligible, no HPA, unambiguous container
  requests and no protected pods. The template CPU request is patched
  conditionally, all other requests and limits remain unchanged, and
  rollout completion is verified.
- **Guards:** at least two active nodes; server-0 and agent-0 are never
  stopped; protect designated namespaces and critical pods; check
  real Docker and Kubernetes state, known links, present and fresh
  metrics, cooldowns and persisted transactions.

Consolidation order: revalidate → cordon → drain → verify replacement
workloads → recheck capacity → link down → recheck → Docker stop.
Restoration order: keep cordoned → link up → Docker start → Ready →
uncordon. On failure, the engine compensates when safe and blocks
further optimization if the resulting state is uncertain.

## 4. Interfaces for the other roles

### R1 — infrastructure

Provide the four named k3d nodes, dedicated kubeconfig, labels, workload
resources, and `engine/src/optimizer/actions/nodes.py`:

```python
def stop_node(node_name: str): ...


def start_node(node_name: str): ...
```

These callbacks must only act on the whitelisted existing lab agents,
report errors and not perform unexpected destructive actions on import.
The engine independently verifies actual Docker state, link state and
Kubernetes readiness. Any R1 manual node recreation procedure is outside
normal optimization. R4 does not supply or replace this module.

For R1's Makefile and CI, the root commands may delegate to:

```bash
engine/.venv/bin/green-optimizer
engine/.venv/bin/python -m pytest engine/tests -q
```

CI should also run the two Ruff checks above after installing
`engine[dev]`. The shared Makefile and workflows remain R1's files.

### R2 — monitoring

The engine consumes:

- `green_node_active{node}`
- `green_node_cpu_utilization{node}`
- `green_pod_cpu_usage_cores{namespace,pod,node}`
- `green_pod_cpu_request_cores{namespace,pod,node}`

Units are CPU cores for pod usage/requests and a ratio in [0, 1] for
node utilization. Series also need valid original sample timestamps.
Source scrapes and recording rules follow the contractual 15-second
cadence. The engine queries instant vectors and 15-second historical
ranges; expression `timestamp(metric)` verifies sample freshness.

While the engine is running, Prometheus may scrape host port 8000
through the agreed host-to-cluster endpoint (E1). Local inspection:

```bash
curl -fsS http://127.0.0.1:8000/metrics
```

Exposed metrics:

- `optimizer_actions_total{action,result}`
- `optimizer_dry_run`

A skipped dry-run proposal is not a successful action; filter by
`result="success"` when counting actual completed optimizations.

### R3 — network

The network client uses GET /health, GET /links, GET /links/{id},
POST /links/{id}/disable and POST /links/{id}/enable.
The four contractual link IDs and topology are:

| Link | Node | Interface |
| --- | --- | --- |
| LINK-S0 | k3d-green-server-0 | r1 eth1 |
| LINK-A0 | k3d-green-agent-0 | r1 eth2 |
| LINK-A1 | k3d-green-agent-1 | r2 eth1 |
| LINK-A2 | k3d-green-agent-2 | r3 eth1 |

Only the latter two may be disabled. These are laboratory links
associated with nodes, not the real Kubernetes pod data path.

## 5. Journal, recovery and troubleshooting

Each evaluated cycle records a JSONL entry when the journal is writable.
Fields: timestamp UTC, run_id, rule, target, observed, action, dry_run,
result and detail. The following are shortened illustrative records,
not experimental evidence:

```jsonl
{"timestamp":"2026-12-18T12:00:00+00:00","run_id":"example","rule":"consolidate_node","target":"k3d-green-agent-2","observed":{"active_nodes":4,"requested_cpu":1.0,"projected_request_utilization":0.333,"steps":["final_state_verified"]},"action":"consolidate_node","dry_run":false,"result":"success","detail":"node_consolidated"}
{"timestamp":"2026-12-18T12:00:30+00:00","run_id":"example","rule":"consolidate_node","target":"k3d-green-agent-1","observed":{"active_nodes":3},"action":"consolidate_node","dry_run":true,"result":"skipped","detail":"dry_run: sustained_low_projected_cpu_requests"}
{"timestamp":"2026-12-18T12:03:00+00:00","run_id":"example","rule":"restore_node","target":"k3d-green-agent-2","observed":{"steps":["link_up_verified"],"degraded":true},"action":"restore_node","dry_run":false,"result":"failed","detail":"restoration_failed: Node Ready timeout"}
```

Inspect the most recent records:

```bash
tail -n 10 engine/logs/decisions.jsonl
```

The journal directory also contains the exclusive optimizer lock and
`pending-action.json` for an unfinished transaction. Cooldowns survive
restart. Never run multiple optimizer instances against the same laboratory
using different journal directories.

| Symptom | Check |
| --- | --- |
| Kubernetes initialization failed | Dedicated kubeconfig and R1 cluster delivery |
| Collection failed | Actual Kubernetes/Docker inventory; API health; Prometheus data and timestamps |
| Startup recovery required | Node Ready, Docker running, cordon and link state; dry-run will not restore |
| Action executor unavailable | R1 driver delivered and loadable; use dry-run until verified |
| Invalid observations / incomplete history | All contractual series, labels, scrape cadence and complete windows |
| Journal unavailable | File exists, valid JSONL, permissions; preserve evidence |
| Unfinished rightsizing transaction | Inspect persisted patch intent, workload template and rollout; do not replay blindly |
| Engine halted / degraded | Stop the engine, preserve journal and marker, reconcile actual state with the relevant role |

For an ambiguous or interrupted action, inspect the marker and journal before
changing anything. Coordinate recovery with R1/R3 if node state or link
state is uncertain. Do not manually clear a marker or truncate the journal
without establishing the actual state and preserving the evidence. A missing
or invalid journal blocks ordinary optimization. Necessary startup recovery
can be considered only after verification of the real state.

Keep the engine stopped during a platform reset. Use RUN_ID to distinguish
experimental runs; coordinate reset and cooldown timing with R2. An
experimental reset is not permission to erase a failed transaction.

## 6. Integration checklist (T10)

Not yet executed against the real laboratory. Once R1, R2 and R3 have each
delivered their minimum interfaces:

1. Confirm the four nodes, kubeconfig, Docker inventory and protected labels.
2. Confirm the Prometheus metric schemas, fresh samples and network API topology.
3. Initialize the journal if necessary and run dry-run. Verify candidate
   decisions, journal evidence, metrics and unchanged external state.
4. In an explicitly approved, isolated test, exercise consolidation and
   verify Ready replacement workloads, link down and stopped container.
5. Exercise restoration and collect evidence of link up before container
   start, Ready before uncordon, and schedulable final state.
6. Check compensations and service continuity; retain a degraded action's
   marker and evidence if a failure cannot be resolved.
7. Run scenarios A/B/C with R2 and verify CA1–CA8 jointly.

Do not report the mocked tests as E2E proof or claim energy savings before
the real measurements and team acceptance checks.
