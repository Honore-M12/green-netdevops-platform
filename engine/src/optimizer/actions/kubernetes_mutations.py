"""Controlled Kubernetes node mutations and workload verification."""

import time
from collections import Counter
from dataclasses import dataclass

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from optimizer.config import ALLOWED_STOPPABLE_NODES
from optimizer.models import ExternalServiceError


def owner_reference(pod):
    return next(
        (owner for owner in (pod.metadata.owner_references or []) if owner.controller),
        None,
    )


def terminal(pod):
    return pod.status.phase in {"Succeeded", "Failed"}


def pod_ready(pod):
    return (
        pod.metadata.deletion_timestamp is None
        and pod.status.phase == "Running"
        and any(
            condition.type == "Ready" and condition.status == "True"
            for condition in (pod.status.conditions or [])
        )
    )


def workload_identity(pod):
    owner = owner_reference(pod)

    if owner is None or not owner.uid:
        return None

    return pod.metadata.namespace, owner.uid


@dataclass(slots=True)
class DrainSnapshot:
    evacuated_uids: frozenset[str]
    expected_replicas: Counter
    protected_placements: dict


class KubernetesMutations:
    def __init__(
        self,
        api,
        config,
        *,
        dry_run=True,
        timeout=5,
        poll_interval=2,
    ):
        self.api = api
        self.config = config
        self.dry_run = dry_run
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.snapshots = {}

    def _authorize(self, node):
        if self.dry_run:
            raise ExternalServiceError("Kubernetes mutation forbidden in dry-run")

        if node not in ALLOWED_STOPPABLE_NODES or node not in self.config.guards.stoppable_nodes:
            raise ExternalServiceError(f"Unauthorized node: {node}")

        resource = self._node(node)

        if (resource.metadata.labels or {}).get("green/protected") == "true":
            raise ExternalServiceError(f"Protected node: {node}")

    def _node(self, node):
        try:
            return self.api.read_node(
                node,
                _request_timeout=self.timeout,
            )
        except ApiException as exc:
            raise ExternalServiceError(f"Node read failed: {exc}") from exc

    def _pods(self):
        try:
            return self.api.list_pod_for_all_namespaces(
                _request_timeout=self.timeout,
            ).items
        except ApiException as exc:
            raise ExternalServiceError(f"Pod inventory failed: {exc}") from exc

    def node_ready(self, node):
        return any(
            condition.type == "Ready" and condition.status == "True"
            for condition in (self._node(node).status.conditions or [])
        )

    def is_cordoned(self, node):
        return bool(self._node(node).spec.unschedulable)

    def _set_schedulable(self, node, schedulable):
        self._authorize(node)

        try:
            self.api.patch_node(
                node,
                {"spec": {"unschedulable": not schedulable}},
                _request_timeout=self.timeout,
            )
        except ApiException as exc:
            raise ExternalServiceError(f"Node patch failed: {exc}") from exc

    def cordon(self, node):
        self._set_schedulable(node, False)

    def uncordon(self, node):
        if not self.node_ready(node):
            raise ExternalServiceError("Cannot uncordon a NotReady node")

        self._set_schedulable(node, True)

    def _critical(self, pod):
        return (pod.metadata.labels or {}).get("green/critical") == "true"

    def _protected(self, pod):
        owner = owner_reference(pod)

        if self._critical(pod):
            return True

        if owner and owner.kind == "DaemonSet":
            return False

        return pod.metadata.namespace in self.config.guards.protected_namespaces

    def _daemonset(self, pod):
        owner = owner_reference(pod)
        return owner is not None and owner.kind == "DaemonSet"

    def _validate_candidate(self, pod):
        if self._protected(pod):
            raise ExternalServiceError(f"Protected pod: {pod.metadata.name}")

        owner = owner_reference(pod)

        if owner is None or owner.kind not in {"ReplicaSet", "StatefulSet"} or not owner.uid:
            raise ExternalServiceError(f"Unsupported pod controller: {pod.metadata.name}")

        if (pod.metadata.annotations or {}).get("kubernetes.io/config.mirror"):
            raise ExternalServiceError(f"Static pod: {pod.metadata.name}")

        if not pod_ready(pod):
            raise ExternalServiceError(f"Pod is not Ready: {pod.metadata.name}")

    def _snapshot(self, node, pods):
        candidates = []

        for pod in pods:
            if pod.spec.node_name != node or terminal(pod):
                continue

            if self._protected(pod):
                self._validate_candidate(pod)

            if self._daemonset(pod):
                continue

            self._validate_candidate(pod)
            candidates.append(pod)

        identities = {workload_identity(pod) for pod in candidates}

        expected = Counter(
            workload_identity(pod)
            for pod in pods
            if workload_identity(pod) in identities and not terminal(pod) and pod_ready(pod)
        )

        protected = {
            pod.metadata.uid: pod.spec.node_name
            for pod in pods
            if self._protected(pod) and not terminal(pod) and pod.spec.node_name is not None
        }

        snapshot = DrainSnapshot(
            evacuated_uids=frozenset(pod.metadata.uid for pod in candidates),
            expected_replicas=expected,
            protected_placements=protected,
        )

        return candidates, snapshot

    def _evict(self, pod, deadline, check_pressure=None):
        eviction = client.V1Eviction(
            metadata=client.V1ObjectMeta(
                name=pod.metadata.name,
                namespace=pod.metadata.namespace,
            ),
            delete_options=client.V1DeleteOptions(
                preconditions=client.V1Preconditions(
                    uid=pod.metadata.uid,
                    resource_version=pod.metadata.resource_version,
                ),
            ),
        )

        while time.monotonic() < deadline:
            if check_pressure is not None:
                check_pressure()
            try:
                self.api.create_namespaced_pod_eviction(
                    name=pod.metadata.name,
                    namespace=pod.metadata.namespace,
                    body=eviction,
                    _request_timeout=self.timeout,
                )
                return

            except ApiException as exc:
                if exc.status == 404:
                    return

                if exc.status != 429:
                    raise ExternalServiceError(f"Eviction failed: {exc}") from exc

                # Respect the PodDisruptionBudget.
                remaining = deadline - time.monotonic()

                if remaining > 0:
                    time.sleep(min(self.poll_interval, remaining))

        raise ExternalServiceError(f"Eviction timeout: {pod.metadata.name}")

    def _evacuation_confirmed(self, node, snapshot, pods):
        placements = {pod.metadata.uid: pod.spec.node_name for pod in pods if not terminal(pod)}

        if any(
            placements.get(uid) != original_node
            for uid, original_node in snapshot.protected_placements.items()
        ):
            raise ExternalServiceError("Protected pod placement changed")

        if snapshot.evacuated_uids.intersection(placements):
            return False

        for pod in pods:
            if pod.spec.node_name != node or terminal(pod):
                continue
            if self._protected(pod) or not self._daemonset(pod):
                return False

        ready_nodes = {
            name
            for name in (
                "k3d-green-server-0",
                "k3d-green-agent-0",
                "k3d-green-agent-1",
                "k3d-green-agent-2",
            )
            if name != node and self.node_ready(name)
        }

        actual = Counter(
            workload_identity(pod)
            for pod in pods
            if pod.spec.node_name in ready_nodes
            and pod_ready(pod)
            and workload_identity(pod) in snapshot.expected_replicas
        )

        return all(
            actual[identity] >= expected
            for identity, expected in snapshot.expected_replicas.items()
        )

    def drain(self, node, *, check_pressure=None):
        self._authorize(node)

        if not self.is_cordoned(node):
            raise ExternalServiceError("Drain requires a cordoned node")

        deadline = time.monotonic() + self.config.guards.drain_timeout_s

        candidates, snapshot = self._snapshot(node, self._pods())

        self.snapshots[node] = snapshot

        for pod in candidates:
            self._evict(pod, deadline, check_pressure)

        next_pressure_check = 0.0
        while time.monotonic() < deadline:
            if check_pressure is not None and time.monotonic() >= next_pressure_check:
                check_pressure()
                next_pressure_check = time.monotonic() + 15
            if self._evacuation_confirmed(node, snapshot, self._pods()):
                return

            remaining = deadline - time.monotonic()

            if remaining > 0:
                time.sleep(min(self.poll_interval, remaining))

        raise ExternalServiceError("Workload evacuation timeout")

    def verify_evacuated_workloads(self, node):
        snapshot = self.snapshots.get(node)

        if snapshot is None:
            return False

        if not self.is_cordoned(node):
            return False

        confirmed = self._evacuation_confirmed(node, snapshot, self._pods())
        # The node may have acquired a protection label during the drain.
        self._authorize(node)
        return confirmed
