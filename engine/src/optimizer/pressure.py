"""Short-window CPU pressure, independent of historical pod identities."""

import math
import time
from dataclasses import dataclass, replace

from optimizer.decisions import Action, Decision
from optimizer.detectors import KNOWN_NODES
from optimizer.guards import evaluate_guards
from optimizer.models import InvalidMetricError

METRIC = "green_node_cpu_utilization_fast"
MAX_AGE_S = 30
HOT_NODE_THRESHOLD = 0.90


@dataclass(frozen=True, slots=True)
class FastPressure:
    utilization: dict[str, float]
    timestamp: float

    @property
    def mean(self):
        return sum(self.utilization.values()) / len(self.utilization)

    @property
    def maximum(self):
        return max(self.utilization.values())

    @property
    def projected(self):
        count = len(self.utilization)
        return sum(self.utilization.values()) / (count - 1) if count > 1 else math.inf

    def observed(self):
        return {
            "fast_cpu_by_node": self.utilization,
            "fast_cpu_mean": self.mean,
            "fast_cpu_max": self.maximum,
            "fast_cpu_projected": self.projected if len(self.utilization) > 1 else None,
            "fast_metric_timestamp": self.timestamp,
        }


def read_pressure(prometheus, state, config, *, reference_time=None):
    """Require a fresh sample for every currently running, Ready node."""
    started = time.monotonic()
    now = state.timestamp
    reference_time = now if reference_time is None else reference_time
    max_age = min(MAX_AGE_S, config.guards.stale_metric_s)
    if (
        len(state.nodes) != len(KNOWN_NODES)
        or {node.name for node in state.nodes} != KNOWN_NODES
        or any(
            not node.container_exists or node.ready != node.container_running
            for node in state.nodes
        )
    ):
        raise InvalidMetricError("Inconsistent fast-pressure node inventory")

    active = {node.name for node in state.nodes if node.ready and node.container_running}
    if not active:
        raise InvalidMetricError("No active nodes for fast pressure")

    series = prometheus.instant(METRIC, now=now, max_age=max_age)
    stamps = prometheus.source_timestamps(METRIC, now=now, max_age=max_age)
    values = {}
    for item in series:
        node = item.labels.get("node")
        value = item.samples[0].value
        if (
            node not in KNOWN_NODES
            or node in values
            or not math.isfinite(value)
            or not 0 <= value <= 1
        ):
            raise InvalidMetricError("Invalid fast CPU series")
        values[node] = value
    if set(stamps) != {(("node", node),) for node in values} or not active <= set(values):
        raise InvalidMetricError("Incomplete fast CPU metrics")
    oldest = min(stamps[(("node", node),)] for node in active)
    if (
        not math.isfinite(oldest)
        or not 0 <= reference_time + time.monotonic() - started - oldest <= max_age
    ):
        raise InvalidMetricError("Fast CPU metrics expired")

    return FastPressure({node: values[node] for node in sorted(active)}, oldest)


def restoration_candidate(state, pressure, config):
    """Escalate recent measured CPU pressure without waiting for slow history."""
    target = next(
        (
            name
            for name in reversed(config.guards.stoppable_nodes)
            if any(
                node.name == name and not node.container_running and not node.ready
                for node in state.nodes
            )
        ),
        None,
    )
    if target is None:
        return None
    if any(
        pod.cpu_unschedulable
        and not pod.terminal
        and pod.node is None
        and pod.namespace not in config.guards.protected_namespaces
        for pod in state.pods
    ):
        reason = "insufficient_cpu_for_pending_pod"
    elif pressure.mean > config.rules.restore_node.utilization_above:
        reason = "fast_high_cluster_cpu"
    elif pressure.maximum >= HOT_NODE_THRESHOLD:
        reason = "fast_hot_node"
    else:
        return None
    decision = Decision(Action.RESTORE, target, reason)
    # Only certify the short-window metric. No pod history is fabricated.
    fast_state = replace(
        state,
        prometheus_ok=True,
        metrics_valid=True,
        oldest_metric_timestamp=pressure.timestamp,
    )
    return decision, evaluate_guards(decision, fast_state, config)


def require_pressure_freshness(pressure, config, now):
    if not 0 <= now - pressure.timestamp <= min(MAX_AGE_S, config.guards.stale_metric_s):
        raise InvalidMetricError("Fast CPU metrics expired")


def require_consolidation_headroom(pressure, config):
    """An additional fail-closed veto; never substitutes for the slow rules."""
    if (
        pressure.projected >= config.rules.consolidate_node.projected_utilization_below
        or pressure.maximum >= HOT_NODE_THRESHOLD
    ):
        raise InvalidMetricError("Fast CPU pressure prevents consolidation")


def rightsizing_safe(pressure, config):
    return (
        pressure.mean <= config.rules.restore_node.utilization_above
        and pressure.maximum < HOT_NODE_THRESHOLD
    )
