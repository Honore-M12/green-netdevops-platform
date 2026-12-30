# Contract clarification — restoration under actual CPU pressure

Status: implemented on feature/engine for testing; proposed amendment to
the shared technical contract v1.2 (section 5.1). The reference document
itself has not been changed. Coordinate approval before merging.

## Problem

CPU requests are a placement reservation, not a measurement of usage.
With fixed replicas and rightsized requests, CPU usage can increase
without any new unschedulable pod or increase in declared requests.
A request-only restoration rule therefore cannot reliably address CA6.

Example: two Ready nodes with 0.8 CPU of total application requests and
1.95 CPU of aggregate actual use have a reserved utilization of 40%
and actual utilization of 97.5%. The previous restoration rule would
keep both stopped agents off if no pod were unschedulable.

## Correction

Restore the next eligible stopped node (agent-1, then agent-2) if:

- total application requests / active capacity > 0.75 for 60 seconds; or
- aggregate measured node CPU usage / active capacity > 0.75 for 60
  seconds (new condition); or
- an application pod is unschedulable due to insufficient CPU.

The two historical signals must independently exceed the threshold
throughout the complete window: alternating between the signals is not
sufficient. The existing cooldown, freshness, inventory, protection and
transaction checks still apply. Demand and usage are never added.

Use the existing green_node_cpu_utilization metric; no new metric,
endpoint, port, topology, or external API is required.

## Other audit clarifications

- Revalidate current capacity, evacuation and protection immediately
  before link disable and Docker stop. A newly scheduled workload,
  unexpected node condition, stale metric or failed service cancels the
  action and triggers the existing compensations as appropriate.
- A rightsizing rollout is not proposed during actual CPU saturation
  or while an application pod is unschedulable due to CPU.
- Only a confirmed, durably recorded rightsizing success permits
  automatic cleanup of its terminal transaction marker after a crash.
  Uncertain transactions remain blocked and retain their patch intent.
- The original rules.yaml values are unchanged. Configuration rejects
  incompatible thresholds/windows or weakened cooldown/freshness
  guarantees. The drain timeout remains configurable for E5.
- The interpretation of the 300-second rightsizing condition remains
  conservative: each 2-minute usage-rate observation in that window
  must satisfy the ratio threshold.

## Validation still required

The 30-minute profile in section 7 and CA6 must be tested against the
real R1/R2/R3 integration before claiming experimental success. The
10-minute rightsizing percentile can delay savings within the 10-minute
low-load phase; it is not a reason to change the window without evidence.
The new restoration rule does not guarantee that all burst-related
service interruptions will disappear before the 60-second duration and
node startup have elapsed.

## Follow-up after the first integrated sudden-peak experiment (D)

Status: implementation and automated regression tests; live re-validation
required. This supersedes the earlier statement that all restoration
actions must wait for the node-action cooldown and that no additional
metric is necessary. It does not change the referenced PDF.

Evidence from `green-reference-v1/r1-D`: the second successful
consolidation started approximately 12.38 minutes into the profile,
after the sudden peak began at minute 12. It completed at 13.13 minutes.
Restoration succeeded only at 16.95 minutes. There were 3,903 HTTP
failures out of 32,718 requests (11.93%); the API alone experienced
28.86% failures during the sudden peak. These results remain historical
evidence and must not be overwritten.

The decision policy is now asymmetric:

- Preserve the original 120-second consolidation history, projected
  request threshold of 60%, slow CPU checks, protected workloads/nodes,
  minimum two nodes, and transaction protections.
- Add `green_node_cpu_utilization_fast`: the last two available
  cAdvisor observations via PromQL `irate(...[45s])`, recorded every
  15 seconds. Its sample timestamp must be at most 30 seconds old;
  every Ready/running node must have valid data. A missing sample is
  never treated as zero. The power model continues using the original
  two-minute CPU rate; fast pressure does not change energy accounting.
- Veto consolidation if recent projected actual CPU is at least 60% of
  remaining capacity or any active node is at least 90% utilized.
  Recheck just before cordon, before each eviction (including PDB
  retries), periodically while waiting for evacuation, before disabling
  the link and before stopping Docker. Existing rollback handles an
  aborted transaction.
- Restore immediately on a valid short-window mean above 75%, a local
  hotspot at or above 90%, or a CPU-unschedulable application pod. The
  existing 60-second restoration rules remain available. Restoration
  still requires trustworthy infrastructure inventory, journal and
  transaction state. It does not require unchanged historical pod
  identities when using the fast path.
- Apply the 120-second node-action cooldown to consolidation only.
  Restoring capacity must not wait for that cooldown. A subsequent
  consolidation still waits, including after a restoration.
- Do not initiate rightsizing if recent CPU pressure is high or the
  short-window observations are unavailable.

The 90% hotspot threshold is a conservative local saturation guard,
not a revised global 75% threshold. The 30-second engine loop, the load
profile and the acceptance criteria remain unchanged. No extra replica
or forced eviction is introduced after restoration: Kubernetes does
not redistribute existing pods on uncordon. Verify actual API pod
placement in the repeat D before selecting a safe redistribution policy.
Node-level restoration alone must not be presented as proof of recovered
application throughput. A successful live run is necessary before
claiming CA6, and before repeating expensive A/B/C comparisons.


## Redistribution after restoration (second D diagnosis)

The adaptive engine successfully restored both workers during the peak, but
the final API inventory remained on only two physical one-core nodes: two
replicas on agent-0 and one on server-0. At 45 API requests/s with 50 ms CPU
per request, this placement cannot provide 2.25 CPU cores. The API error rate
during the sudden peak was 31.10%. A separate paired 150-second calibration
at 45 API + 45 Web requests/s, preserving three replicas and the same
resources, confirmed the placement bottleneck:

| Measurement | Before one controlled eviction | After verified spreading |
|---|---:|---:|
| API requests | 6751 | 6751 |
| API errors | 1975 (29.25%) | 0 (0%) |
| API p95 | 2450 ms | 423.79 ms |
| All HTTP errors | 1975 / 13502 | 0 / 13502 |

The normal restoration executor now calls a bounded redistribution hook
after verifying Docker, link, Ready and uncordon. Only the known stateless
apps/api Deployment is eligible. It must have at least three healthy replicas
of its current ReplicaSet, no HPA, no protected labels, a current PDB that
permits disruption, and a Ready/schedulable restored node without an API
replica. One replica on a crowded node may be evicted using the eviction API
with identity preconditions. Kubernetes chooses placement; the engine verifies
the replacement is Ready, the other replicas did not move and the number of
distinct eligible nodes serving the API increased. No scaling, forced binding,
Deployment patch, database eviction, retry on PDB denial or repeated eviction
within a restoration is introduced. The original thresholds and scenario
profiles remain unchanged.

The restoration result describes verified node availability separately from
redistribution, whose status, reason, accepted eviction and before/after
placement are journaled. An unsuccessful move never stops the restored node.
An interrupted restoration is reconciled without replaying the optional move;
startup recovery has no redistribution callback. A replacement may take time
or the scheduler may decline to improve spread. The manual calibration does
not establish CA6, which still requires the full unchanged live scenario D.

Monitoring now retains kube_deployment_status_replicas_available, and live
preflight compares the API/Web counts against Kubernetes. The nine invalid
model-power intervals in the adaptive D run remain missing, not zero-filled.
The original measured RAPL series and historical results remain unchanged.
