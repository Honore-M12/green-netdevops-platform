"""Safety checks performed before node actions."""

import math
from dataclasses import dataclass

from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.config import EngineConfig
from optimizer.decisions import Action, Decision
from optimizer.detectors import KNOWN_NODES, PROTECTED_NODES
from optimizer.models import SafetyState


@dataclass(frozen=True, slots=True)
class GuardResult:
    allowed: bool
    reason: str


def reject(reason: str) -> GuardResult:
    return GuardResult(False, reason)


def evaluate_guards(
    decision: Decision,
    state: SafetyState,
    config: EngineConfig,
    *,
    consolidation_link_status: str | None = None,
) -> GuardResult:
    """Reject uncertain or unsafe node operations."""

    if decision.action not in (
        Action.CONSOLIDATE,
        Action.RESTORE,
    ):
        return reject("unsupported_node_action")

    # During a verified consolidation the candidate is already cordoned.
    after_drain = consolidation_link_status is not None
    if after_drain and (
        decision.action != Action.CONSOLIDATE or consolidation_link_status not in {"up", "down"}
    ):
        return reject("invalid_consolidation_phase")

    target = decision.target
    guards = config.guards

    if (
        target not in guards.stoppable_nodes
        or target not in KNOWN_NODES
        or target in PROTECTED_NODES
    ):
        return reject("unauthorized_node")

    if state.action_in_progress:
        return reject("node_action_in_progress")

    if state.degraded:
        return reject("degraded_platform_state")

    if not state.prometheus_ok:
        return reject("prometheus_unavailable")

    if not state.metrics_valid:
        return reject("invalid_metrics")

    if (
        state.oldest_metric_timestamp is None
        or not math.isfinite(state.oldest_metric_timestamp)
        or not math.isfinite(state.timestamp)
    ):
        return reject("missing_metric_timestamp")

    age = state.timestamp - state.oldest_metric_timestamp

    if age < 0 or age > guards.stale_metric_s:
        return reject("stale_or_future_metrics")

    if not state.kubernetes_ok:
        return reject("kubernetes_unavailable")

    if not state.docker_ok:
        return reject("docker_state_unavailable")

    if not state.network_ok:
        return reject("network_api_unavailable")

    nodes = {node.name: node for node in state.nodes}

    if len(nodes) != len(state.nodes) or set(nodes) != KNOWN_NODES:
        return reject("invalid_node_inventory")

    node = nodes[target]

    if node.protected:
        return reject("protected_node")

    if not all(n.container_exists for n in nodes.values()):
        return reject("missing_node_container")

    for item in nodes.values():
        if item.ready != item.container_running:
            return reject("inconsistent_node_state")

        if item.ready and not item.schedulable and not (after_drain and item.name == target):
            return reject("unexpected_cordoned_node")

    if not all(nodes[name].ready for name in PROTECTED_NODES):
        return reject("protected_node_unavailable")

    links = {link.link_id: link for link in state.links}

    if len(links) != len(state.links) or set(links) != set(LINK_TOPOLOGY):
        return reject("invalid_link_inventory")

    for link_id, topology in LINK_TOPOLOGY.items():
        link = links[link_id]

        if (
            link.node,
            link.router,
            link.interface,
        ) != topology:
            return reject("inconsistent_link_topology")

        expected = "up" if nodes[link.node].container_running else "down"
        if after_drain and link.node == target:
            expected = consolidation_link_status

        if link.status != expected:
            return reject("inconsistent_node_link_state")

    if state.last_node_action_at is not None:
        elapsed = state.timestamp - state.last_node_action_at

        if not math.isfinite(elapsed) or elapsed < 0:
            return reject("invalid_action_timestamp")

        if decision.action == Action.CONSOLIDATE and elapsed < guards.action_cooldown_s:
            return reject("node_action_cooldown")

    if not state.journal_ok:
        return reject("journal_unavailable")

    if decision.action == Action.CONSOLIDATE:
        if not node.ready or node.schedulable == after_drain:
            return reject("candidate_not_available")

        active = sum(n.ready for n in nodes.values())

        if active - 1 < guards.min_active_nodes:
            return reject("minimum_active_nodes")

        for pod in state.pods:
            if pod.node != target or pod.terminal:
                continue

            if pod.critical:
                return reject("critical_pod_on_candidate")

            # DaemonSets are not evicted during drain.
            if pod.owner_kind == "DaemonSet":
                continue

            if pod.namespace in guards.protected_namespaces:
                return reject("protected_pod_on_candidate")

            if after_drain:
                return reject("application_pod_on_drained_node")

    elif decision.action == Action.RESTORE:
        if node.container_running:
            return reject("candidate_already_running")

    return GuardResult(True, "all_guards_satisfied")
