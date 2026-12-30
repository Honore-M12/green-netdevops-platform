"""Reconstruct historical capacity from Prometheus observations."""

import math

from optimizer.config import EngineConfig
from optimizer.detectors import HISTORY_STEP_S, KNOWN_NODES
from optimizer.models import (
    CapacityPoint,
    InvalidMetricError,
    SafetyState,
)


def index_series(series):
    """Index samples by metric identity and evaluation timestamp."""

    indexed = {}

    for item in series:
        identity = tuple(sorted(item.labels.items()))

        if identity in indexed:
            raise InvalidMetricError("Duplicate historical series")

        samples = {sample.timestamp: sample.value for sample in item.samples}

        if len(samples) != len(item.samples):
            raise InvalidMetricError("Duplicate historical sample")

        indexed[identity] = samples

    return indexed


def checked_history(
    prometheus,
    metric,
    start,
    end,
    max_age,
    *,
    required=True,
):
    """Validate values against original sample timestamps."""

    values = index_series(
        prometheus.history(
            metric,
            start,
            end,
            HISTORY_STEP_S,
            required=required,
        )
    )

    timestamps = index_series(
        prometheus.history_source_timestamps(
            metric,
            start,
            end,
            HISTORY_STEP_S,
            required=required,
        )
    )

    if set(values) != set(timestamps):
        raise InvalidMetricError(f"Inconsistent historical series: {metric}")

    for identity, samples in values.items():
        sources = timestamps[identity]

        if set(samples) != set(sources):
            raise InvalidMetricError(f"Inconsistent historical timestamps: {metric}")

        for evaluation, source in sources.items():
            age = evaluation - source

            if not math.isfinite(age) or age < 0 or age > max_age:
                raise InvalidMetricError(f"Stale historical sample: {metric}")

    return values


def values_at(series, timestamp):
    """Return all series present at one evaluation point."""

    return {
        identity: samples[timestamp] for identity, samples in series.items() if timestamp in samples
    }


def application_pods(state, config):
    """Return currently eligible scheduled application identities."""

    return {
        tuple(
            sorted(
                {
                    "namespace": pod.namespace,
                    "pod": pod.name,
                    "node": pod.node,
                }.items()
            )
        )
        for pod in state.pods
        if not pod.terminal
        and pod.node is not None
        and pod.owner_kind != "DaemonSet"
        and pod.namespace not in config.guards.protected_namespaces
    }


def excluded_pods(state, config):
    """Identify known pods excluded from application demand."""

    return {
        tuple(
            sorted(
                {
                    "namespace": pod.namespace,
                    "pod": pod.name,
                    "node": pod.node,
                }.items()
            )
        )
        for pod in state.pods
        if pod.node is not None
        and (
            pod.terminal
            or pod.owner_kind == "DaemonSet"
            or pod.namespace in config.guards.protected_namespaces
        )
    }


def reconstruct_history(
    prometheus,
    state: SafetyState,
    config: EngineConfig,
    duration: int,
) -> list[CapacityPoint]:
    """Build a complete historical capacity window."""

    end = state.timestamp
    start = end - duration
    max_age = config.guards.stale_metric_s

    if duration <= 0 or duration % HISTORY_STEP_S:
        raise ValueError("Invalid historical window duration")

    active = checked_history(
        prometheus,
        "green_node_active",
        start,
        end,
        max_age,
    )

    requests = checked_history(
        prometheus,
        "green_pod_cpu_request_cores",
        start,
        end,
        max_age,
        required=False,
    )

    utilization = checked_history(
        prometheus,
        "green_node_cpu_utilization",
        start,
        end,
        max_age,
    )

    eligible = application_pods(state, config)
    excluded = excluded_pods(state, config)

    expected_nodes = {(("node", node),) for node in KNOWN_NODES}

    current_active = {
        (("node", node.name),) for node in state.nodes if node.ready and node.container_running
    }

    result = []

    for offset in range(0, duration + 1, HISTORY_STEP_S):
        timestamp = start + offset

        active_values = values_at(active, timestamp)

        if set(active_values) != expected_nodes:
            raise InvalidMetricError("Incomplete historical node inventory")

        active_nodes = {identity for identity, value in active_values.items() if value == 1}

        if active_nodes != current_active:
            raise InvalidMetricError("Active node topology changed during window")

        request_values = values_at(requests, timestamp)

        application_values = {
            identity: value
            for identity, value in request_values.items()
            if identity not in excluded
            and dict(identity)["namespace"] not in config.guards.protected_namespaces
        }

        if set(application_values) != eligible:
            raise InvalidMetricError("Application pod inventory changed or incomplete")

        cpu_values = values_at(utilization, timestamp)

        if not active_nodes.issubset(cpu_values):
            raise InvalidMetricError("Incomplete historical CPU utilization")

        if not set(cpu_values).issubset(expected_nodes):
            raise InvalidMetricError("Unknown historical utilization node")

        requested_cpu = sum(application_values.values())

        used_cpu = sum(cpu_values[identity] for identity in active_nodes) * config.node_cpu_capacity

        result.append(
            CapacityPoint(
                timestamp=timestamp,
                active_nodes=len(active_nodes),
                requested_cpu=requested_cpu,
                used_cpu=used_cpu,
            )
        )

    return result
