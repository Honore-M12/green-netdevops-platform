"""Bounded, PDB-aware API spreading after verified node restoration."""

import time
from collections import Counter

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from optimizer.actions.kubernetes_mutations import owner_reference, pod_ready
from optimizer.config import ALLOWED_STOPPABLE_NODES
from optimizer.detectors import KNOWN_NODES
from optimizer.models import ExternalServiceError

NAMESPACE = "apps"
DEPLOYMENT = "api"
WAIT_S = 45


class ApiRedistributor:
    """Move at most one API replica, preserving the Deployment and PDB.

    Kubernetes still chooses the destination. A successful eviction alone
    is not evidence of redistribution; the replacement must be Ready and
    increase replica spread across eligible nodes.
    """

    def __init__(self, workloads, policy):
        self.workloads = workloads
        self.policy = policy

    def _eligible_nodes(self):
        w = self.workloads
        nodes = w._call(w.core.list_node).items
        return {
            node.metadata.name
            for node in nodes
            if node.metadata.name in KNOWN_NODES
            and not node.spec.unschedulable
            and not any(
                taint.effect in {"NoSchedule", "NoExecute"}
                for taint in getattr(node.spec, "taints", None) or []
            )
            and any(c.type == "Ready" and c.status == "True" for c in node.status.conditions or [])
        }

    def _snapshot(self):
        w = self.workloads
        deployment = w._read_workload(NAMESPACE, "Deployment", DEPLOYMENT)
        groups, hpas = w._inventory(NAMESPACE)
        key = ("Deployment", DEPLOYMENT, deployment.metadata.uid)
        pods = groups.get(key, [])
        w._require(
            bool(deployment.metadata.uid)
            and deployment.metadata.deletion_timestamp is None
            and not w._protected(deployment.metadata)
            and not w._protected(deployment.spec.template.metadata)
            and not deployment.spec.paused
            and not w._has_hpa(hpas, "Deployment", DEPLOYMENT),
            "deployment_not_eligible",
        )
        w._require(
            w._rollout_complete(deployment, "Deployment")
            and deployment.spec.replicas >= 3
            and len(pods) == deployment.spec.replicas
            and all(
                pod_ready(p)
                and not w._protected(p.metadata)
                and not (p.metadata.annotations or {}).get("kubernetes.io/config.mirror")
                and bool(p.metadata.uid)
                and bool(p.metadata.resource_version)
                and (p.metadata.labels or {}).get("app") == DEPLOYMENT
                and owner_reference(p) is not None
                and owner_reference(p).kind == "ReplicaSet"
                and bool(owner_reference(p).uid)
                for p in pods
            )
            and len({owner_reference(p).uid for p in pods}) == 1
            and len({p.metadata.uid for p in pods}) == len(pods),
            "api_replicas_not_stable",
        )
        return deployment, pods

    def _pdb_allows_eviction(self):
        w = self.workloads
        pdb = w._call(self.policy.read_namespaced_pod_disruption_budget, DEPLOYMENT, NAMESPACE)
        selector = pdb.spec.selector
        return (
            pdb.metadata.deletion_timestamp is None
            and selector is not None
            and selector.match_labels == {"app": DEPLOYMENT}
            and not selector.match_expressions
            and pdb.status is not None
            and pdb.status.observed_generation == pdb.metadata.generation
            and (pdb.status.disruptions_allowed or 0) >= 1
        )

    @staticmethod
    def _placements(pods):
        return {p.metadata.name: p.spec.node_name for p in pods}

    def __call__(self, restored_node):
        w = self.workloads
        result = {"target_node": restored_node, "status": "skipped"}
        if (
            w.config.dry_run
            or NAMESPACE in w.config.guards.protected_namespaces
            or restored_node not in ALLOWED_STOPPABLE_NODES
            or restored_node not in w.config.guards.stoppable_nodes
        ):
            return {**result, "reason": "redistribution_not_authorized"}

        try:
            eligible = self._eligible_nodes()
            deployment, pods = self._snapshot()
            before = self._placements(pods)
            result["before"] = before
            counts = Counter(before.values())
            if restored_node not in eligible or not set(counts) <= eligible:
                return {**result, "reason": "node_not_ready_or_schedulable"}
            if restored_node in counts:
                return {**result, "reason": "restored_node_already_serves_api"}
            crowded = [n for n, count in counts.items() if count >= 2]
            if not crowded:
                return {**result, "reason": "api_already_spread"}
            source = min(crowded, key=lambda n: (-counts[n], n))
            pod = min(
                (p for p in pods if p.spec.node_name == source),
                key=lambda p: p.metadata.name,
            )
            if not self._pdb_allows_eviction():
                return {**result, "reason": "pdb_disruption_not_allowed"}
            # Verify the live pod immediately before the single eviction.
            current = w._call(w.core.read_namespaced_pod, pod.metadata.name, NAMESPACE)
            w._require(
                current.metadata.uid == pod.metadata.uid
                and bool(current.metadata.resource_version)
                and pod_ready(current)
                and not w._protected(current.metadata)
                and not (current.metadata.annotations or {}).get("kubernetes.io/config.mirror")
                and current.spec.node_name == source
                and (current.metadata.labels or {}).get("app") == DEPLOYMENT
                and owner_reference(current) == owner_reference(pod),
                "api_eviction_candidate_changed",
            )
        except ExternalServiceError as exc:
            return {**result, "reason": str(exc)}

        result.update(candidate_pod=pod.metadata.name, source_node=source, eviction_accepted=None)
        eviction = client.V1Eviction(
            metadata=client.V1ObjectMeta(name=pod.metadata.name, namespace=NAMESPACE),
            delete_options=client.V1DeleteOptions(
                preconditions=client.V1Preconditions(
                    uid=current.metadata.uid,
                    resource_version=current.metadata.resource_version,
                ),
            ),
        )
        try:
            w.core.create_namespaced_pod_eviction(
                name=pod.metadata.name,
                namespace=NAMESPACE,
                body=eviction,
                _request_timeout=w.timeout,
            )
        except ApiException as exc:
            if exc.status in {404, 409, 429}:
                return {
                    **result,
                    "eviction_accepted": False,
                    "reason": f"eviction_rejected:{exc.status}",
                }
            return {**result, "status": "unconfirmed", "reason": f"eviction_api:{exc.status}"}
        except Exception as exc:
            return {**result, "status": "unconfirmed", "reason": f"eviction_response:{exc}"}

        result["eviction_accepted"] = True
        # Do not retry or delete another replica if the response or placement is uncertain.
        remaining = {
            p.metadata.uid: p.spec.node_name for p in pods if p.metadata.uid != pod.metadata.uid
        }
        deadline = time.monotonic() + min(WAIT_S, w.config.guards.drain_timeout_s)
        while time.monotonic() < deadline:
            try:
                current_deployment, current_pods = self._snapshot()
            except ExternalServiceError:
                time.sleep(min(w.poll_interval, max(0, deadline - time.monotonic())))
                continue
            if (
                current_deployment.metadata.uid != deployment.metadata.uid
                or current_deployment.metadata.generation != deployment.metadata.generation
                or current_deployment.spec.replicas != deployment.spec.replicas
            ):
                return {**result, "status": "unconfirmed", "reason": "deployment_changed"}
            by_uid = {p.metadata.uid: p.spec.node_name for p in current_pods}
            if pod.metadata.uid not in by_uid:
                result["after"] = self._placements(current_pods)
                replacements = set(by_uid) - set(remaining)
                if len(replacements) == 1 and all(
                    by_uid.get(uid) == node for uid, node in remaining.items()
                ):
                    replacement_node = by_uid[next(iter(replacements))]
                    try:
                        eligible = self._eligible_nodes()
                    except ExternalServiceError as exc:
                        return {**result, "status": "unconfirmed", "reason": str(exc)}
                    result["replacement_node"] = replacement_node
                    if len(set(by_uid.values())) > len(counts) and set(by_uid.values()) <= eligible:
                        return {**result, "status": "verified", "reason": "api_spread_increased"}
                    return {**result, "status": "not_improved", "reason": "scheduler_placement"}
                return {**result, "status": "unconfirmed", "reason": "other_replicas_changed"}
            time.sleep(min(w.poll_interval, max(0, deadline - time.monotonic())))
        return {**result, "status": "unconfirmed", "reason": "replacement_timeout"}
