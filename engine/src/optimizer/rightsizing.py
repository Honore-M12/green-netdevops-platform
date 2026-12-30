"""CPU rightsizing detection using historical Prometheus metrics."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from statistics import quantiles

from optimizer.config import EngineConfig
from optimizer.detectors import HISTORY_STEP_S
from optimizer.history import checked_history
from optimizer.models import InvalidMetricError, PodState, SafetyState

P95_WINDOW_S = 600
SAFETY_FACTOR = 1.5
MIN_REQUEST_M = 50


@dataclass(frozen=True, slots=True)
class RightsizeCandidate:
    namespace: str
    pod: str
    node: str
    current_request_m: int
    new_request_m: int
    p95_cpu_cores: float
    max_usage_ratio: float

    @property
    def target(self) -> str:
        return f"{self.namespace}/{self.pod}"

    @property
    def saved_cpu_m(self) -> int:
        return self.current_request_m - self.new_request_m


@dataclass(frozen=True, slots=True)
class RightsizingReport:
    candidates: tuple[RightsizeCandidate, ...]
    rejected: dict[str, str]


def pod_identity(pod: PodState):
    return (
        ("namespace", pod.namespace),
        ("node", pod.node),
        ("pod", pod.name),
    )


def time_grid(now: float, duration: int):
    return tuple(now - duration + offset for offset in range(0, duration + 1, HISTORY_STEP_S))


def valid_value(value: float) -> bool:
    return math.isfinite(value) and value >= 0


def validate_state(
    state: SafetyState,
    config: EngineConfig,
):
    """Reject observations that cannot support safe rightsizing."""

    if (
        not state.prometheus_ok
        or not state.metrics_valid
        or not state.kubernetes_ok
        or not state.docker_ok
        or not state.network_ok
        or not state.journal_ok
        or state.degraded
        or state.action_in_progress
    ):
        raise InvalidMetricError("Unsafe platform state for rightsizing")

    if (
        state.oldest_metric_timestamp is None
        or not math.isfinite(state.timestamp)
        or not math.isfinite(state.oldest_metric_timestamp)
    ):
        raise InvalidMetricError("Missing rightsizing metric timestamps")

    age = state.timestamp - state.oldest_metric_timestamp

    if not 0 <= age <= config.guards.stale_metric_s:
        raise InvalidMetricError("Stale rightsizing metrics")


def exclusion_reason(
    pod,
    active_nodes,
    config,
    last_actions,
    now,
):
    if pod.terminal:
        return "terminal_pod"

    if pod.node not in active_nodes:
        return "pod_node_unavailable"

    if pod.critical:
        return "critical_pod"

    if pod.namespace in config.guards.protected_namespaces:
        return "protected_namespace"

    if pod.owner_kind in {"DaemonSet", "Job"}:
        return "excluded_controller"

    if pod.owner_kind not in {"ReplicaSet", "StatefulSet"}:
        return "unsupported_controller"

    if not valid_value(pod.cpu_request) or pod.cpu_request <= 0:
        return "invalid_cpu_request"

    target = f"{pod.namespace}/{pod.name}"

    last_action = last_actions.get(target)

    if last_action is not None:
        elapsed = now - last_action

        if not math.isfinite(elapsed) or elapsed < 0:
            return "invalid_cooldown_timestamp"

        if elapsed < config.rules.rightsize_pod.cooldown_s:
            return "rightsize_cooldown"

    return None


def evaluate_pod(
    pod,
    usage,
    requests,
    usage_grid,
    condition_grid,
    config,
):
    """Return a candidate or a specific rejection reason."""

    if usage is None or requests is None:
        return None, "missing_pod_history"

    if not set(usage_grid).issubset(usage) or not set(condition_grid).issubset(requests):
        return None, "incomplete_pod_history"

    usage_values = [usage[timestamp] for timestamp in usage_grid]

    request_values = [requests[timestamp] for timestamp in condition_grid]

    if not all(valid_value(value) for value in usage_values):
        return None, "invalid_usage_history"

    if not all(valid_value(value) and value > 0 for value in request_values):
        return None, "invalid_request_history"

    # Conservatively require a stable request throughout
    # the sustained underutilization window.
    if not all(
        math.isclose(
            value,
            pod.cpu_request,
            rel_tol=0,
            abs_tol=1e-9,
        )
        for value in request_values
    ):
        return None, "cpu_request_changed"

    ratios = [usage[timestamp] / requests[timestamp] for timestamp in condition_grid]

    maximum_ratio = max(ratios)

    if maximum_ratio >= config.rules.rightsize_pod.usage_to_request_ratio_below:
        return None, "underutilization_condition_not_satisfied"

    # Use decimal arithmetic to avoid floating-point rounding
    # artifacts when converting the percentile to millicores.
    p95_decimal = quantiles(
        [Decimal(str(value)) for value in usage_values],
        n=100,
        method="inclusive",
    )[94]

    p95 = float(p95_decimal)

    current_m = round(pod.cpu_request * 1000)

    if not math.isclose(
        current_m / 1000,
        pod.cpu_request,
        rel_tol=0,
        abs_tol=1e-9,
    ):
        return None, "unsupported_cpu_precision"

    proposed_m = max(
        Decimal(MIN_REQUEST_M),
        p95_decimal * Decimal(str(SAFETY_FACTOR)) * 1000,
    )

    new_m = math.ceil(proposed_m)

    if new_m >= current_m:
        return None, "no_cpu_reduction_possible"

    return RightsizeCandidate(
        namespace=pod.namespace,
        pod=pod.name,
        node=pod.node,
        current_request_m=current_m,
        new_request_m=new_m,
        p95_cpu_cores=p95,
        max_usage_ratio=maximum_ratio,
    ), None


def detect_rightsizing(
    prometheus,
    state: SafetyState,
    config: EngineConfig,
    *,
    last_actions: Mapping[str, float] | None = None,
) -> RightsizingReport:
    """Detect safe per-pod CPU reduction opportunities."""

    validate_state(state, config)

    last_actions = {} if last_actions is None else last_actions

    duration = config.rules.rightsize_pod.for_s

    if duration <= 0 or duration > P95_WINDOW_S or duration % HISTORY_STEP_S:
        raise InvalidMetricError("Invalid rightsizing history duration")

    active_nodes = {
        node.name
        for node in state.nodes
        if node.ready and node.container_exists and node.container_running and node.schedulable
    }

    eligible = []
    rejected = {}
    identities = set()

    for pod in state.pods:
        target = f"{pod.namespace}/{pod.name}"

        if target in identities:
            raise InvalidMetricError(f"Duplicate pod identity: {target}")

        identities.add(target)

        reason = exclusion_reason(
            pod,
            active_nodes,
            config,
            last_actions,
            state.timestamp,
        )

        if reason is not None:
            rejected[target] = reason
        else:
            eligible.append(pod)

    if not eligible:
        return RightsizingReport((), rejected)

    end = state.timestamp
    max_age = config.guards.stale_metric_s

    usage_history = checked_history(
        prometheus,
        "green_pod_cpu_usage_cores",
        end - P95_WINDOW_S,
        end,
        max_age,
        required=False,
    )

    request_history = checked_history(
        prometheus,
        "green_pod_cpu_request_cores",
        end - duration,
        end,
        max_age,
        required=False,
    )

    usage_grid = time_grid(end, P95_WINDOW_S)

    condition_grid = time_grid(end, duration)

    candidates = []

    for pod in eligible:
        identity = pod_identity(pod)

        candidate, reason = evaluate_pod(
            pod,
            usage_history.get(identity),
            request_history.get(identity),
            usage_grid,
            condition_grid,
            config,
        )

        if candidate is not None:
            candidates.append(candidate)
        else:
            rejected[f"{pod.namespace}/{pod.name}"] = reason

    # Prioritize the largest potential CPU request reduction.
    candidates.sort(
        key=lambda candidate: (
            -candidate.saved_cpu_m,
            candidate.target,
        )
    )

    return RightsizingReport(
        tuple(candidates),
        rejected,
    )
