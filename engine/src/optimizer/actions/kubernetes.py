"""Read-only Kubernetes inventory for optimizer decisions."""

import math

from kubernetes import client
from kubernetes import config as kube_config
from kubernetes.utils.quantity import parse_quantity

from optimizer.models import ExternalServiceError, PodState


def cpu_quantity(value) -> float:
    """Convert a Kubernetes CPU quantity to cores."""
    result = float(parse_quantity(value or "0"))

    if not math.isfinite(result) or result < 0:
        raise ValueError("Invalid CPU quantity")

    return result


def container_cpu(container) -> float:
    resources = container.resources
    requests = resources.requests if resources else None

    return cpu_quantity((requests or {}).get("cpu", "0"))


def pod_cpu_request(pod) -> float:
    """Calculate effective pod CPU requests, including init containers."""
    spec = pod.spec

    regular = sum(container_cpu(c) for c in spec.containers or [])

    sidecars = 0.0
    init_peak = 0.0

    for container in spec.init_containers or []:
        request = container_cpu(container)

        if container.restart_policy == "Always":
            sidecars += request
            init_peak = max(init_peak, sidecars)
        else:
            init_peak = max(init_peak, sidecars + request)

    effective = max(regular + sidecars, init_peak)

    pod_resources = getattr(spec, "resources", None)

    if pod_resources and pod_resources.requests:
        if "cpu" in pod_resources.requests:
            effective = cpu_quantity(pod_resources.requests["cpu"])

    overhead = cpu_quantity((spec.overhead or {}).get("cpu", "0"))

    return effective + overhead


def normalize_pod(pod) -> PodState:
    metadata = pod.metadata
    labels = metadata.labels or {}

    owner = next(
        (ref.kind for ref in metadata.owner_references or [] if ref.controller),
        None,
    )

    cpu_unschedulable = any(
        condition.type == "PodScheduled"
        and condition.status == "False"
        and condition.reason == "Unschedulable"
        and "insufficient cpu" in (condition.message or "").lower()
        for condition in pod.status.conditions or []
    )

    return PodState(
        namespace=metadata.namespace,
        name=metadata.name,
        node=pod.spec.node_name,
        owner_kind=owner,
        cpu_request=pod_cpu_request(pod),
        critical=labels.get("green/critical") == "true",
        terminal=pod.status.phase in ("Succeeded", "Failed"),
        cpu_unschedulable=cpu_unschedulable,
    )


class KubernetesClient:
    def __init__(self, kubeconfig, timeout: float = 5):
        self.timeout = timeout

        try:
            self.api_client = kube_config.new_client_from_config(config_file=str(kubeconfig))
            self.api = client.CoreV1Api(self.api_client)
        except Exception as exc:
            raise ExternalServiceError(f"Kubernetes initialization failed: {exc}") from exc

    def list_nodes(self):
        try:
            return self.api.list_node(_request_timeout=self.timeout).items
        except Exception as exc:
            raise ExternalServiceError(f"Kubernetes node inventory failed: {exc}") from exc

    def list_pods(self) -> tuple[PodState, ...]:
        try:
            pods = self.api.list_pod_for_all_namespaces(_request_timeout=self.timeout).items

            return tuple(normalize_pod(pod) for pod in pods)

        except Exception as exc:
            raise ExternalServiceError(f"Kubernetes pod inventory failed: {exc}") from exc
