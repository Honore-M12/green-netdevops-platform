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
