"""Pure optimization rules for node capacity management."""

import math
from collections.abc import Sequence

from optimizer.config import EngineConfig
from optimizer.decisions import Action, Decision
from optimizer.models import CapacityPoint, ClusterSnapshot

KNOWN_NODES = frozenset(
    {
        "k3d-green-server-0",
        "k3d-green-agent-0",
        "k3d-green-agent-1",
        "k3d-green-agent-2",
    }
)

PROTECTED_NODES = frozenset(
    {
        "k3d-green-server-0",
        "k3d-green-agent-0",
    }
)

HISTORY_STEP_S = 15


def valid_cpu(value: float) -> bool:
    return math.isfinite(value) and value >= 0


def valid_snapshot(snapshot: ClusterSnapshot) -> bool:
    return (
        math.isfinite(snapshot.timestamp)
        and valid_cpu(snapshot.requested_cpu)
        and valid_cpu(snapshot.used_cpu)
        and not (snapshot.ready_nodes & snapshot.stopped_nodes)
        and (snapshot.ready_nodes | snapshot.stopped_nodes) == KNOWN_NODES
        and PROTECTED_NODES.issubset(snapshot.ready_nodes)
    )


def complete_window(
    history: Sequence[CapacityPoint],
    now: float,
    duration: int,
    active_nodes: int,
) -> list[CapacityPoint]:
    """Return a continuous evaluation window or an empty list."""

    if not history:
        return []

    if any(not math.isfinite(point.timestamp) for point in history):
        return []

    start = now - duration

    points = [point for point in history if start <= point.timestamp <= now]

    if not points:
        return []

    if points[0].timestamp != start:
        return []

    if points[-1].timestamp != now:
        return []

    for point in points:
        if (
            point.active_nodes != active_nodes
            or not valid_cpu(point.requested_cpu)
            or not valid_cpu(point.used_cpu)
        ):
            return []

    for previous, current in zip(points, points[1:], strict=False):
        gap = current.timestamp - previous.timestamp

        if gap <= 0 or gap > HISTORY_STEP_S:
            return []

    return points


def detect(
    snapshot: ClusterSnapshot,
    history: Sequence[CapacityPoint],
    config: EngineConfig,
) -> Decision:
    """Evaluate restoration before consolidation."""

    if not valid_snapshot(snapshot):
        return Decision(Action.NONE, None, "invalid_cluster_state")

    n = len(snapshot.ready_nodes)
    capacity = config.node_cpu_capacity

    current_utilization = snapshot.requested_cpu / (n * capacity)
    actual_utilization = snapshot.used_cpu / (n * capacity)

    restoration = config.rules.restore_node
    consolidation = config.rules.consolidate_node

    restore_target = next(
        (
            node
            for node in reversed(config.guards.stoppable_nodes)
            if node in snapshot.stopped_nodes
        ),
        None,
    )

    # Pending workloads caused by insufficient CPU
    # trigger immediate restoration.
    if snapshot.cpu_unschedulable:
        if restore_target:
            return Decision(
                Action.RESTORE,
                restore_target,
                "insufficient_cpu_for_pending_pod",
            )

        return Decision(Action.NONE, None, "no_restorable_node")

    # Each signal must independently satisfy the whole restoration window.
    # Actual usage also triggers restoration after requests have been rightsized.
    threshold = restoration.utilization_above
    if current_utilization > threshold or actual_utilization > threshold:
        window = complete_window(history, snapshot.timestamp, restoration.for_s, n)

        if restore_target and window:
            if current_utilization > threshold and all(
                point.requested_cpu / (n * capacity) > threshold for point in window
            ):
                return Decision(Action.RESTORE, restore_target, "sustained_high_cpu_requests")

            if actual_utilization > threshold and all(
                point.used_cpu / (n * capacity) > threshold for point in window
            ):
                return Decision(Action.RESTORE, restore_target, "sustained_high_actual_cpu_usage")

        return Decision(
            Action.NONE,
            None,
            "restoration_condition_not_satisfied",
        )

    if n <= config.guards.min_active_nodes:
        return Decision(Action.NONE, None, "minimum_active_nodes")

    remaining_capacity = (n - 1) * capacity

    projected = snapshot.requested_cpu / remaining_capacity

    actual_projected = snapshot.used_cpu / remaining_capacity

    if projected >= consolidation.projected_utilization_below:
        return Decision(
            Action.NONE,
            None,
            "projected_requests_too_high",
        )

    if actual_projected > 0.75:
        return Decision(
            Action.NONE,
            None,
            "projected_actual_usage_too_high",
        )

    window = complete_window(
        history,
        snapshot.timestamp,
        consolidation.for_s,
        n,
    )

    if not window:
        return Decision(
            Action.NONE,
            None,
            "incomplete_consolidation_history",
        )

    if not all(
        point.requested_cpu / remaining_capacity < consolidation.projected_utilization_below
        for point in window
    ):
        return Decision(
            Action.NONE,
            None,
            "consolidation_duration_not_satisfied",
        )

    target = next(
        (node for node in config.guards.stoppable_nodes if node in snapshot.ready_nodes),
        None,
    )

    if target is None:
        return Decision(Action.NONE, None, "no_stoppable_node")

    return Decision(
        Action.CONSOLIDATE,
        target,
        "sustained_low_projected_cpu_requests",
    )
