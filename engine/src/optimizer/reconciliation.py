"""Read-only startup reconciliation planning."""

from dataclasses import dataclass

from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.detectors import KNOWN_NODES, PROTECTED_NODES
from optimizer.models import NetworkLink, NodeState


@dataclass(frozen=True, slots=True)
class RecoveryPlan:
    restore_nodes: tuple[str, ...]
    blocked: bool
    reason: str


def blocked(reason: str) -> RecoveryPlan:
    return RecoveryPlan((), True, reason)


def plan_reconciliation(
    nodes: tuple[NodeState, ...],
    links: tuple[NetworkLink, ...],
    config,
) -> RecoveryPlan:
    """Identify required recovery without mutating services."""

    inventory = {node.name: node for node in nodes}

    if len(inventory) != len(nodes) or set(inventory) != KNOWN_NODES:
        return blocked("invalid_node_inventory")

    network = {link.link_id: link for link in links}

    if len(network) != len(links) or set(network) != set(LINK_TOPOLOGY):
        return blocked("invalid_link_inventory")

    by_node = {}

    for link_id, topology in LINK_TOPOLOGY.items():
        link = network[link_id]

        if (
            link.node,
            link.router,
            link.interface,
        ) != topology:
            return blocked("invalid_link_topology")

        if link.status not in {"up", "down"}:
            return blocked("unknown_link_state")

        by_node[link.node] = link

    for node in nodes:
        if not node.container_exists:
            return blocked(f"missing_container:{node.name}")

        if node.ready and not node.container_running and node.schedulable:
            return blocked(f"inconsistent_ready_state:{node.name}")

    for name in PROTECTED_NODES:
        node = inventory[name]

        if (
            not node.ready
            or not node.container_running
            or not node.schedulable
            or by_node[name].status != "up"
        ):
            return blocked(f"protected_node_unavailable:{name}")

    recovery = []

    for name in reversed(config.guards.stoppable_nodes):
        node = inventory[name]

        requires_recovery = (
            not node.container_running
            or not node.ready
            or not node.schedulable
            or by_node[name].status == "down"
        )

        if requires_recovery:
            if node.protected:
                return blocked(f"protected_recovery_target:{name}")

            recovery.append(name)

    for node in nodes:
        if (
            node.name not in config.guards.stoppable_nodes
            and node.name not in PROTECTED_NODES
            and (
                not node.ready
                or not node.container_running
                or not node.schedulable
                or by_node[node.name].status != "up"
            )
        ):
            return blocked(f"unauthorized_recovery_target:{node.name}")

    return RecoveryPlan(
        restore_nodes=tuple(recovery),
        blocked=False,
        reason=("recovery_required" if recovery else "consistent_platform_state"),
    )
