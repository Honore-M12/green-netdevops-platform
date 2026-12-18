"""Controlled CPU rightsizing of Kubernetes workloads."""

import time
from dataclasses import dataclass

from kubernetes.utils.quantity import parse_quantity

from optimizer.actions.kubernetes_mutations import (
    owner_reference,
    pod_ready,
)
from optimizer.models import ExternalServiceError
from optimizer.rightsizing import MIN_REQUEST_M, P95_WINDOW_S


@dataclass(frozen=True, slots=True)
class WorkloadPlan:
    namespace: str
    kind: str
    name: str
    uid: str
    resource_version: str
    generation: int
    container: str
    raw_request: str
    current_request_m: int
    new_request_m: int
    replicas: int
    affected_pods: tuple[str, ...]
    limits: dict
    other_requests: dict

    @property
    def target(self):
        return f"{self.namespace}/{self.kind.lower()}/{self.name}"

    @property
    def saved_cpu_m(self):
        return (self.current_request_m - self.new_request_m) * self.replicas

    def observed(self):
        return {
            "namespace": self.namespace,
            "workload_kind": self.kind,
            "workload_name": self.name,
            "workload_uid": self.uid,
            "container": self.container,
            "old_request_m": self.current_request_m,
            "new_request_m": self.new_request_m,
            "affected_pods": list(self.affected_pods),
            "replicas": self.replicas,
            "saved_cpu_m": self.saved_cpu_m,
        }


class WorkloadOperations:
    def __init__(
        self,
        core,
        apps,
        autoscaling,
        config,
        *,
        timeout=5,
        poll_interval=2,
    ):
        self.core = core
        self.apps = apps
        self.autoscaling = autoscaling
        self.config = config
        self.timeout = timeout
        self.poll_interval = poll_interval

    @staticmethod
    def _require(condition, message):
        if not condition:
            raise ExternalServiceError(message)

    def _call(self, method, *args, **kwargs):
        try:
            return method(
                *args,
                _request_timeout=self.timeout,
                **kwargs,
            )
        except Exception as exc:
            raise ExternalServiceError(f"Kubernetes workload API failure: {exc}") from exc

    @staticmethod
    def _protected(metadata):
        labels = metadata.labels or {}

        return labels.get("green/critical") == "true"

    def _cpu_data(self, spec):
        """Support only unambiguous single-container CPU requests."""

        self._require(
            len(spec.containers or []) == 1
            and not spec.init_containers
            and not getattr(spec, "ephemeral_containers", None)
            and not getattr(spec, "overhead", None)
            and getattr(spec, "resources", None) is None,
            "unsupported_pod_resource_layout",
        )

        container = spec.containers[0]

        resources = container.resources
        requests = dict(resources.requests or {}) if resources else {}

        limits = dict(resources.limits or {}) if resources else {}

        self._require(
            "cpu" in requests,
            "missing_container_cpu_request",
        )

        raw = str(requests.pop("cpu"))

        try:
            milli = parse_quantity(raw) * 1000
        except (ValueError, TypeError, ArithmeticError) as exc:
            raise ExternalServiceError("invalid_container_cpu_request") from exc

        self._require(
            milli.is_finite() and milli > 0 and milli == milli.to_integral_value(),
            "invalid_container_cpu_precision",
        )

        return (
            container.name,
            raw,
            int(milli),
            limits,
            requests,
        )

    def _read_workload(self, namespace, kind, name):
        if kind == "Deployment":
            method = self.apps.read_namespaced_deployment
        elif kind == "StatefulSet":
            method = self.apps.read_namespaced_stateful_set
        else:
            raise ExternalServiceError("unsupported_workload_kind")

        return self._call(method, name, namespace)

    def _inventory(self, namespace):
        pods = self._call(
            self.core.list_namespaced_pod,
            namespace,
        ).items

        replica_sets = self._call(
            self.apps.list_namespaced_replica_set,
            namespace,
        ).items

        hpas = self._call(
            self.autoscaling.list_namespaced_horizontal_pod_autoscaler,
            namespace,
        ).items

        replica_owners = {}

        for replica_set in replica_sets:
            owner = owner_reference(replica_set)

            if owner is not None and owner.kind == "Deployment":
                replica_owners[replica_set.metadata.uid] = (
                    owner.kind,
                    owner.name,
                    owner.uid,
                )

        groups = {}

        for pod in pods:
            owner = owner_reference(pod)

            if owner is None:
                continue

            if owner.kind == "ReplicaSet":
                key = replica_owners.get(owner.uid)
            elif owner.kind == "StatefulSet":
                key = (
                    owner.kind,
                    owner.name,
                    owner.uid,
                )
            else:
                continue

            if key is not None:
                groups.setdefault(key, []).append(pod)

        return groups, hpas

    @staticmethod
    def _has_hpa(hpas, kind, name):
        return any(
            hpa.spec.scale_target_ref.kind.lower() == kind.lower()
            and hpa.spec.scale_target_ref.name == name
            for hpa in hpas
        )

    def _validate_strategy(self, workload, kind):
        if kind == "Deployment":
            strategy = workload.spec.strategy

            self._require(
                not workload.spec.paused and (strategy is None or strategy.type == "RollingUpdate"),
                "unsupported_deployment_strategy",
            )

        elif kind == "StatefulSet":
            strategy = workload.spec.update_strategy
            rolling = strategy.rolling_update if strategy else None

            self._require(
                strategy is not None
                and strategy.type == "RollingUpdate"
                and (rolling is None or not rolling.partition),
                "unsupported_statefulset_strategy",
            )

    @staticmethod
    def _rollout_complete(workload, kind):
        status = workload.status
        replicas = workload.spec.replicas

        if status is None or replicas is None or replicas < 1 or status.observed_generation is None:
            return False

        ready = (
            status.observed_generation >= workload.metadata.generation
            and status.replicas == replicas
            and status.updated_replicas == replicas
            and status.ready_replicas == replicas
            and status.available_replicas == replicas
        )

        if kind == "StatefulSet":
            ready = (
                ready
                and bool(status.current_revision)
                and status.current_revision == status.update_revision
            )

        return ready

    def _plan_group(
        self,
        namespace,
        key,
        pods,
        hpas,
        candidates,
        last_actions,
        now,
    ):
        kind, name, uid = key

        target = f"{namespace}/{kind.lower()}/{name}"

        self._require(
            namespace not in self.config.guards.protected_namespaces,
            "protected_namespace",
        )

        self._require(
            not self._has_hpa(hpas, kind, name),
            "hpa_controls_workload",
        )

        if target in last_actions:
            elapsed = now - last_actions[target]

            self._require(
                elapsed >= self.config.rules.rightsize_pod.cooldown_s,
                "workload_rightsize_cooldown",
            )

        workload = self._read_workload(namespace, kind, name)

        self._require(
            workload.metadata.uid == uid
            and bool(workload.metadata.resource_version)
            and workload.metadata.deletion_timestamp is None,
            "workload_identity_changed",
        )

        self._require(
            not self._protected(workload.metadata)
            and not self._protected(workload.spec.template.metadata),
            "protected_workload",
        )

        self._validate_strategy(workload, kind)

        self._require(
            self._rollout_complete(workload, kind),
            "workload_rollout_in_progress",
        )

        self._require(
            len(pods) == workload.spec.replicas,
            "incomplete_workload_replicas",
        )

        container, raw, current_m, limits, other_requests = self._cpu_data(
            workload.spec.template.spec
        )

        selected = []

        for pod in pods:
            pod_target = f"{namespace}/{pod.metadata.name}"

            candidate = candidates.get(pod_target)

            self._require(
                candidate is not None,
                f"replica_not_eligible:{pod_target}",
            )

            self._require(
                pod_ready(pod) and not self._protected(pod.metadata),
                f"replica_unavailable:{pod_target}",
            )

            created = pod.metadata.creation_timestamp

            self._require(
                created is not None
                and created.tzinfo is not None
                and now - created.timestamp() >= P95_WINDOW_S,
                f"replica_history_too_short:{pod_target}",
            )

            pod_container, _, pod_request_m, _, _ = self._cpu_data(pod.spec)

            self._require(
                candidate.node == pod.spec.node_name
                and pod_container == container
                and pod_request_m == current_m
                and candidate.current_request_m == current_m,
                f"replica_resource_mismatch:{pod_target}",
            )

            selected.append(candidate)

        new_m = max(candidate.new_request_m for candidate in selected)

        self._require(
            MIN_REQUEST_M <= new_m < current_m,
            "no_workload_cpu_reduction",
        )

        return WorkloadPlan(
            namespace=namespace,
            kind=kind,
            name=name,
            uid=uid,
            resource_version=workload.metadata.resource_version,
            generation=workload.metadata.generation,
            container=container,
            raw_request=raw,
            current_request_m=current_m,
            new_request_m=new_m,
            replicas=workload.spec.replicas,
            affected_pods=tuple(sorted(candidate.target for candidate in selected)),
            limits=limits,
            other_requests=other_requests,
        )

    def select(self, report, now, last_actions):
        candidates = {candidate.target: candidate for candidate in report.candidates}

        rejected = dict(report.rejected)
        plans = []

        namespaces = {candidate.namespace for candidate in report.candidates}

        for namespace in sorted(namespaces):
            groups, hpas = self._inventory(namespace)

            for key, pods in groups.items():
                kind, name, _ = key

                if not any(f"{namespace}/{pod.metadata.name}" in candidates for pod in pods):
                    continue

                try:
                    plans.append(
                        self._plan_group(
                            namespace,
                            key,
                            pods,
                            hpas,
                            candidates,
                            last_actions,
                            now,
                        )
                    )

                except ExternalServiceError as exc:
                    rejected[f"{namespace}/{kind.lower()}/{name}"] = str(exc)

        plans.sort(
            key=lambda plan: (
                -plan.saved_cpu_m,
                plan.target,
            )
        )

        return (
            plans[0] if plans else None,
            rejected,
        )

    def _verify_template(self, workload, plan):
        container, _, request, limits, other_requests = self._cpu_data(workload.spec.template.spec)

        self._require(
            workload.metadata.uid == plan.uid
            and workload.spec.replicas == plan.replicas
            and container == plan.container
            and request == plan.new_request_m
            and limits == plan.limits
            and other_requests == plan.other_requests,
            "modified_workload_template_not_confirmed",
        )

    def patch_and_verify(self, plan):
        self._require(
            not self.config.dry_run,
            "rightsizing_forbidden_in_dry_run",
        )

        self._require(
            MIN_REQUEST_M <= plan.new_request_m < plan.current_request_m,
            "invalid_rightsizing_request",
        )

        cpu_path = "/spec/template/spec/containers/0/resources/requests/cpu"

        patch = [
            {
                "op": "test",
                "path": "/metadata/uid",
                "value": plan.uid,
            },
            {
                "op": "test",
                "path": "/metadata/resourceVersion",
                "value": plan.resource_version,
            },
            {
                "op": "test",
                "path": "/spec/template/spec/containers/0/name",
                "value": plan.container,
            },
            {
                "op": "test",
                "path": cpu_path,
                "value": plan.raw_request,
            },
            {
                "op": "replace",
                "path": cpu_path,
                "value": f"{plan.new_request_m}m",
            },
        ]

        if plan.kind == "Deployment":
            method = self.apps.patch_namespaced_deployment
        elif plan.kind == "StatefulSet":
            method = self.apps.patch_namespaced_stateful_set
        else:
            raise ExternalServiceError("unsupported_workload_kind")

        patched = self._call(
            method,
            plan.name,
            plan.namespace,
            patch,
            _content_type="application/json-patch+json",
        )

        self._verify_template(patched, plan)

        generation = patched.metadata.generation

        self._require(
            generation > plan.generation,
            "workload_generation_not_changed",
        )

        deadline = time.monotonic() + self.config.guards.drain_timeout_s

        while time.monotonic() < deadline:
            current = self._read_workload(
                plan.namespace,
                plan.kind,
                plan.name,
            )

            self._verify_template(current, plan)

            self._require(
                current.metadata.generation == generation,
                "concurrent_workload_modification",
            )

            if self._rollout_complete(current, plan.kind):
                groups, hpas = self._inventory(plan.namespace)

                self._require(
                    not self._has_hpa(hpas, plan.kind, plan.name),
                    "hpa_detected_during_rollout",
                )

                pods = groups.get(
                    (plan.kind, plan.name, plan.uid),
                    [],
                )

                if len(pods) == plan.replicas and all(
                    pod_ready(pod) and self._cpu_data(pod.spec)[2] == plan.new_request_m
                    for pod in pods
                ):
                    return

            remaining = deadline - time.monotonic()

            if remaining > 0:
                time.sleep(min(self.poll_interval, remaining))

        raise ExternalServiceError("rightsizing_rollout_timeout")
