"""Shared optimizer data models."""

from dataclasses import dataclass


class ExternalServiceError(RuntimeError):
    """An external service is unavailable or returned invalid data."""


class InvalidMetricError(ExternalServiceError):
    """A required metric cannot be trusted."""


@dataclass(frozen=True, slots=True)
class MetricSample:
    timestamp: float
    value: float


@dataclass(frozen=True, slots=True)
class MetricSeries:
    labels: dict[str, str]
    samples: tuple[MetricSample, ...]


@dataclass(frozen=True, slots=True)
class NetworkLink:
    link_id: str
    node: str
    router: str
    interface: str
    status: str


@dataclass(frozen=True, slots=True)
class CapacityPoint:
    """Cluster capacity at one historical evaluation point."""

    timestamp: float
    active_nodes: int
    requested_cpu: float
    used_cpu: float


@dataclass(frozen=True, slots=True)
class ClusterSnapshot:
    """Current normalized cluster state."""

    timestamp: float
    ready_nodes: frozenset[str]
    stopped_nodes: frozenset[str]
    requested_cpu: float
    used_cpu: float
    cpu_unschedulable: bool = False


@dataclass(frozen=True, slots=True)
class PodState:
    namespace: str
    name: str
    node: str | None
    owner_kind: str | None
    cpu_request: float
    critical: bool = False
    terminal: bool = False
    cpu_unschedulable: bool = False


@dataclass(frozen=True, slots=True)
class NodeState:
    name: str
    ready: bool
    schedulable: bool
    protected: bool
    container_exists: bool
    container_running: bool


@dataclass(frozen=True, slots=True)
class SafetyState:
    timestamp: float
    nodes: tuple[NodeState, ...]
    pods: tuple[PodState, ...]
    links: tuple[NetworkLink, ...]
    prometheus_ok: bool
    metrics_valid: bool
    oldest_metric_timestamp: float | None
    kubernetes_ok: bool
    docker_ok: bool
    network_ok: bool
    journal_ok: bool
    last_node_action_at: float | None = None
    action_in_progress: bool = False
    degraded: bool = False
