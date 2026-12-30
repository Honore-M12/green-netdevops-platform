"""Safety guard and snapshot normalization tests."""

from dataclasses import replace

import pytest

from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.collector import build_snapshot
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.decisions import Action, Decision
from optimizer.guards import evaluate_guards
from optimizer.models import (
    InvalidMetricError,
    NetworkLink,
    NodeState,
    PodState,
    SafetyState,
)

NOW = 1_800_000_000
TARGET = "k3d-green-agent-2"


@pytest.fixture
def config():
    return load_rules(PROJECT_ROOT / "engine/config/rules.yaml")


@pytest.fixture
def decision():
    return Decision(Action.CONSOLIDATE, TARGET, "low_utilization")


@pytest.fixture
def state():
    nodes = tuple(
        NodeState(
            name=node,
            ready=True,
            schedulable=True,
            protected=link_id in {"LINK-S0", "LINK-A0"},
            container_exists=True,
            container_running=True,
        )
        for link_id, (node, _, _) in LINK_TOPOLOGY.items()
    )

    links = tuple(
        NetworkLink(link_id, node, router, interface, "up")
        for link_id, (node, router, interface) in LINK_TOPOLOGY.items()
    )

    return SafetyState(
        timestamp=NOW,
        nodes=nodes,
        pods=(),
        links=links,
        prometheus_ok=True,
        metrics_valid=True,
        oldest_metric_timestamp=NOW - 15,
        kubernetes_ok=True,
        docker_ok=True,
        network_ok=True,
        journal_ok=True,
    )


def test_nominal_consolidation(config, decision, state):
    result = evaluate_guards(decision, state, config)
    assert result.allowed


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("prometheus_ok", False, "prometheus_unavailable"),
        ("metrics_valid", False, "invalid_metrics"),
        ("oldest_metric_timestamp", None, "missing_metric_timestamp"),
        ("oldest_metric_timestamp", NOW - 61, "stale_or_future_metrics"),
        ("kubernetes_ok", False, "kubernetes_unavailable"),
        ("docker_ok", False, "docker_state_unavailable"),
        ("network_ok", False, "network_api_unavailable"),
        ("journal_ok", False, "journal_unavailable"),
        ("action_in_progress", True, "node_action_in_progress"),
        ("last_node_action_at", NOW - 119, "node_action_cooldown"),
        ("degraded", True, "degraded_platform_state"),
    ],
)
def test_blocking_conditions(config, decision, state, field, value, reason):
    state = replace(state, **{field: value})

    result = evaluate_guards(decision, state, config)

    assert not result.allowed
    assert result.reason == reason


@pytest.mark.parametrize(
    "target",
    [
        "k3d-green-server-0",
        "k3d-green-agent-0",
        "unknown",
    ],
)
def test_unauthorized_node(config, state, target):
    decision = Decision(Action.CONSOLIDATE, target, "test")

    assert not evaluate_guards(decision, state, config).allowed


def test_protected_candidate(config, decision, state):
    nodes = tuple(
        replace(node, protected=True) if node.name == TARGET else node for node in state.nodes
    )

    result = evaluate_guards(decision, replace(state, nodes=nodes), config)

    assert result.reason == "protected_node"


@pytest.mark.parametrize(
    ("namespace", "critical", "owner", "allowed"),
    [
        ("default", True, "ReplicaSet", False),
        ("monitoring", False, "Deployment", False),
        ("kube-system", False, "DaemonSet", True),
        ("default", False, "ReplicaSet", True),
    ],
)
def test_pod_protection(config, decision, state, namespace, critical, owner, allowed):
    pod = PodState(namespace, "test-pod", TARGET, owner, 0.1, critical)

    result = evaluate_guards(decision, replace(state, pods=(pod,)), config)

    assert result.allowed == allowed


def test_inconsistent_network_state(config, decision, state):
    links = tuple(
        replace(link, status="down") if link.node == TARGET else link for link in state.links
    )

    result = evaluate_guards(decision, replace(state, links=links), config)

    assert result.reason == "inconsistent_node_link_state"


def test_inconsistent_docker_state(config, decision, state):
    nodes = tuple(
        replace(node, container_running=False) if node.name == TARGET else node
        for node in state.nodes
    )

    result = evaluate_guards(decision, replace(state, nodes=nodes), config)

    assert result.reason == "inconsistent_node_state"


def test_exact_safety_boundaries(config, decision, state):
    state = replace(
        state,
        oldest_metric_timestamp=NOW - 60,
        last_node_action_at=NOW - 120,
    )

    assert evaluate_guards(decision, state, config).allowed


def test_application_cpu_demand(config, state):
    pods = (
        PodState("default", "web", TARGET, "ReplicaSet", 0.5),
        PodState("default", "db", TARGET, "StatefulSet", 0.5, True),
        PodState("default", "daemon", TARGET, "DaemonSet", 0.2),
        PodState("monitoring", "prom", TARGET, "Deployment", 0.4),
        PodState("kube-system", "dns", TARGET, "Deployment", 0.1),
        PodState("default", "pending", None, "ReplicaSet", 0.5, cpu_unschedulable=True),
        PodState("default", "completed", TARGET, "Job", 0.5, terminal=True),
    )

    snapshot = build_snapshot(replace(state, pods=pods), 0.7, config)

    assert snapshot.requested_cpu == pytest.approx(1.0)
    assert snapshot.used_cpu == 0.7
    assert snapshot.cpu_unschedulable
    assert len(snapshot.ready_nodes) == 4


def test_invalid_cpu_request(config, state):
    pod = PodState("default", "web", TARGET, "ReplicaSet", float("nan"))

    with pytest.raises(InvalidMetricError):
        build_snapshot(replace(state, pods=(pod,)), 0.5, config)


def test_minimum_capacity_guard(config, decision, state):
    config.guards.min_active_nodes = 4

    result = evaluate_guards(decision, state, config)

    assert result.reason == "minimum_active_nodes"


def test_nominal_restoration(config, state):
    nodes = tuple(
        replace(
            node,
            ready=False,
            schedulable=False,
            container_running=False,
        )
        if node.name == TARGET
        else node
        for node in state.nodes
    )

    links = tuple(
        replace(link, status="down") if link.node == TARGET else link for link in state.links
    )

    decision = Decision(Action.RESTORE, TARGET, "high_demand")

    result = evaluate_guards(
        decision,
        replace(state, nodes=nodes, links=links),
        config,
    )

    assert result.allowed
