"""Normalize observed platform state for the decision engine."""

import math
import time
from dataclasses import replace

from optimizer.config import EngineConfig
from optimizer.detectors import KNOWN_NODES
from optimizer.models import (
    ClusterSnapshot,
    InvalidMetricError,
    SafetyState,
)


def build_snapshot(
    state: SafetyState,
    used_cpu: float,
    config: EngineConfig,
) -> ClusterSnapshot:
    """Build the application CPU demand and node capacity snapshot."""

    if not state.kubernetes_ok or not state.docker_ok:
        raise InvalidMetricError("Platform state unavailable")

    if not state.prometheus_ok or not state.metrics_valid:
        raise InvalidMetricError("Metrics unavailable")

    if not math.isfinite(used_cpu) or used_cpu < 0:
        raise InvalidMetricError("Invalid CPU usage")

    nodes = {node.name: node for node in state.nodes}

    if len(nodes) != len(state.nodes) or set(nodes) != KNOWN_NODES:
        raise InvalidMetricError("Invalid node inventory")

    ready_nodes = frozenset(
        node.name for node in nodes.values() if node.ready and node.container_running
    )

    stopped_nodes = frozenset(
        node.name
        for node in nodes.values()
        if node.container_exists and not node.container_running and not node.ready
    )

    if ready_nodes | stopped_nodes != KNOWN_NODES:
        raise InvalidMetricError("Inconsistent node state")

    requested_cpu = 0.0
    cpu_unschedulable = False
    identities = set()

    for pod in state.pods:
        identity = (pod.namespace, pod.name)

        if identity in identities:
            raise InvalidMetricError("Duplicate pod")

        identities.add(identity)

        if (
            pod.terminal
            or pod.owner_kind == "DaemonSet"
            or pod.namespace in config.guards.protected_namespaces
        ):
            continue

        if pod.node is None:
            cpu_unschedulable |= pod.cpu_unschedulable
            continue

        if pod.node not in ready_nodes:
            raise InvalidMetricError("Application pod assigned to unavailable node")

        if not math.isfinite(pod.cpu_request) or pod.cpu_request < 0:
            raise InvalidMetricError("Invalid pod CPU request")

        requested_cpu += pod.cpu_request

    return ClusterSnapshot(
        timestamp=state.timestamp,
        ready_nodes=ready_nodes,
        stopped_nodes=stopped_nodes,
        requested_cpu=requested_cpu,
        used_cpu=used_cpu,
        cpu_unschedulable=cpu_unschedulable,
    )


def require_fresh_metrics(state: SafetyState, config: EngineConfig, now: float) -> None:
    """Reject observations that expired while collecting or deciding."""
    stamp = state.oldest_metric_timestamp
    if stamp is None or not math.isfinite(stamp) or not math.isfinite(now):
        raise InvalidMetricError("Missing metric timestamp")

    if not 0 <= now - stamp <= config.guards.stale_metric_s:
        raise InvalidMetricError("Metrics expired before action")


class PlatformCollector:
    """Collect and cross-check current platform observations."""

    def __init__(self, prometheus, kubernetes, docker, network, config):
        self.prometheus = prometheus
        self.kubernetes = kubernetes
        self.docker = docker
        self.network = network
        self.config = config

    def collect_inventory(self, now: float) -> SafetyState:
        from optimizer.models import NodeState

        now = int(now)

        containers = self.docker.inspect_nodes()
        kube_nodes = self.kubernetes.list_nodes()
        pods = self.kubernetes.list_pods()

        if not self.network.health():
            raise InvalidMetricError("Network API unavailable")

        links = self.network.list_links()
        nodes = []

        for item in kube_nodes:
            name = item.metadata.name

            if name not in containers:
                raise InvalidMetricError(f"Unknown Kubernetes node: {name}")

            ready = any(
                condition.type == "Ready" and condition.status == "True"
                for condition in item.status.conditions or []
            )

            labels = item.metadata.labels or {}

            nodes.append(
                NodeState(
                    name=name,
                    ready=ready,
                    schedulable=not bool(item.spec.unschedulable),
                    protected=labels.get("green/protected") == "true",
                    container_exists=True,
                    container_running=containers[name].running,
                )
            )

        if len(nodes) != len(KNOWN_NODES) or {node.name for node in nodes} != KNOWN_NODES:
            raise InvalidMetricError("Invalid Kubernetes inventory")

        return SafetyState(
            timestamp=now,
            nodes=tuple(nodes),
            pods=pods,
            links=tuple(links),
            prometheus_ok=False,
            metrics_valid=False,
            oldest_metric_timestamp=None,
            kubernetes_ok=True,
            docker_ok=True,
            network_ok=True,
            journal_ok=False,
        )

    def collect(self, now: float) -> tuple[SafetyState, float]:
        started = time.monotonic()
        reference_time = now
        state = self.collect_inventory(now)
        now = state.timestamp
        nodes = state.nodes
        pods = state.pods

        oldest = now
        observations = {}

        for metric in (
            "green_node_active",
            "green_node_cpu_utilization",
            "green_pod_cpu_usage_cores",
            "green_pod_cpu_request_cores",
        ):
            required = metric.startswith("green_node_")

            series = self.prometheus.instant(
                metric,
                now=now,
                required=required,
                max_age=self.config.guards.stale_metric_s,
            )

            timestamps = self.prometheus.source_timestamps(
                metric,
                now=now,
                required=required,
                max_age=self.config.guards.stale_metric_s,
            )

            values = {tuple(sorted(item.labels.items())): item.samples[0].value for item in series}

            if set(values) != set(timestamps):
                raise InvalidMetricError(f"Inconsistent metric timestamps: {metric}")

            if timestamps:
                oldest = min(oldest, *timestamps.values())

            observations[metric] = values

        active = observations["green_node_active"]

        for node in nodes:
            identity = (("node", node.name),)

            if active.get(identity) != int(node.ready):
                raise InvalidMetricError(f"Inconsistent Ready state: {node.name}")

        if len(active) != len(KNOWN_NODES):
            raise InvalidMetricError("Invalid active node metrics")

        utilization = observations["green_node_cpu_utilization"]

        for node in nodes:
            identity = (("node", node.name),)

            if node.ready and identity not in utilization:
                raise InvalidMetricError(f"Missing node utilization: {node.name}")

        for identity in utilization:
            if dict(identity)["node"] not in KNOWN_NODES:
                raise InvalidMetricError("Unknown utilization node")

        requests = observations["green_pod_cpu_request_cores"]
        usage = observations["green_pod_cpu_usage_cores"]

        for pod in pods:
            if (
                pod.terminal
                or pod.node is None
                or pod.owner_kind == "DaemonSet"
                or pod.namespace in self.config.guards.protected_namespaces
            ):
                continue

            identity = tuple(
                sorted(
                    {
                        "namespace": pod.namespace,
                        "pod": pod.name,
                        "node": pod.node,
                    }.items()
                )
            )

            if identity not in requests or identity not in usage:
                raise InvalidMetricError(f"Missing application metrics: {pod.name}")

            if not math.isclose(
                requests[identity],
                pod.cpu_request,
                abs_tol=0.001,
            ):
                raise InvalidMetricError(f"Inconsistent CPU request: {pod.name}")

        used_cpu = (
            sum(
                value
                for identity, value in utilization.items()
                if dict(identity)["node"] in {node.name for node in nodes if node.ready}
            )
            * self.config.node_cpu_capacity
        )

        state = replace(
            state,
            prometheus_ok=True,
            metrics_valid=True,
            oldest_metric_timestamp=oldest,
        )

        require_fresh_metrics(state, self.config, reference_time + time.monotonic() - started)

        return state, used_cpu
