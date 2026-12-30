"""Platform adapter safety and delegation tests."""

import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.actions.platform import PlatformNodeOperations
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.decisions import Action, Decision
from optimizer.guards import GuardResult
from optimizer.models import (
    ExternalServiceError,
    MetricSample,
    MetricSeries,
    NetworkLink,
    NodeState,
    PodState,
    SafetyState,
)
from optimizer.transactions import PendingAction

TARGET = "k3d-green-agent-2"


@pytest.fixture
def operations():
    config = load_rules(PROJECT_ROOT / "engine/config/rules.yaml").model_copy(
        update={"dry_run": False}
    )

    kubernetes = Mock()
    kubernetes.is_cordoned.return_value = True
    kubernetes.node_ready.return_value = True
    kubernetes.verify_evacuated_workloads.return_value = True

    docker = Mock()
    docker.inspect_nodes.return_value = {TARGET: SimpleNamespace(running=True)}

    network = Mock()
    network.get_link.return_value = SimpleNamespace(status="up")

    adapter = PlatformNodeOperations(
        collector=Mock(),
        kubernetes=kubernetes,
        docker=docker,
        network=network,
        journal=Mock(),
        transactions=Mock(),
        config=config,
        stop_node=Mock(),
        start_node=Mock(),
    )
    set_drained_state(adapter, "up")
    adapter.journal.last_node_action.return_value = None
    return adapter


def set_drained_state(operations, link_status):
    now = time.time()
    nodes = tuple(
        NodeState(name, True, name != TARGET, link_id in {"LINK-S0", "LINK-A0"}, True, True)
        for link_id, (name, _, _) in LINK_TOPOLOGY.items()
    )
    links = tuple(
        NetworkLink(link_id, name, router, interface, link_status if name == TARGET else "up")
        for link_id, (name, router, interface) in LINK_TOPOLOGY.items()
    )
    state = SafetyState(
        timestamp=now,
        nodes=nodes,
        pods=(),
        links=links,
        prometheus_ok=True,
        metrics_valid=True,
        oldest_metric_timestamp=now - 1,
        kubernetes_ok=True,
        docker_ok=True,
        network_ok=True,
        journal_ok=True,
    )
    operations.collector.collect.return_value = (state, 0.8)
    operations.collector.collect_inventory.return_value = state
    operations.collector.prometheus.instant.return_value = [
        MetricSeries({"node": n.name}, (MetricSample(now, 0.2),)) for n in state.nodes
    ]
    operations.collector.prometheus.source_timestamps.return_value = {
        (("node", n.name),): now - 1 for n in state.nodes
    }
    operations.transactions.read.return_value = PendingAction(
        Action.CONSOLIDATE.value,
        TARGET,
        now,
        "link_disable_pending" if link_status == "up" else "docker_stop_pending",
    )
    operations.network.get_link.return_value.status = link_status
    return state


def test_link_mapping(operations):
    operations.disable_link(TARGET)
    operations.enable_link(TARGET)

    operations.network.disable.assert_called_once_with("LINK-A2")

    operations.network.enable.assert_called_once_with("LINK-A2")


@pytest.mark.parametrize(
    "method",
    [
        "cordon",
        "drain",
        "disable_link",
        "enable_link",
        "stop_node",
        "start_node",
        "uncordon",
    ],
)
def test_dry_run_blocks_mutations(operations, method):
    operations.config = operations.config.model_copy(update={"dry_run": True})

    with pytest.raises(ExternalServiceError):
        getattr(operations, method)(TARGET)

    assert not operations.kubernetes.mock_calls
    assert not operations.network.mock_calls
    assert not operations.docker.mock_calls

    operations._stop_node.assert_not_called()
    operations._start_node.assert_not_called()


def test_protected_node_rejected(operations):
    with pytest.raises(ExternalServiceError):
        operations.disable_link("k3d-green-agent-0")

    operations.network.disable.assert_not_called()


def test_stop_requires_cordon(operations):
    operations.kubernetes.is_cordoned.return_value = False

    with pytest.raises(ExternalServiceError):
        operations.stop_node(TARGET)

    operations._stop_node.assert_not_called()


def test_stop_requires_workload_verification(operations):
    operations.kubernetes.verify_evacuated_workloads.return_value = False

    with pytest.raises(ExternalServiceError):
        operations.stop_node(TARGET)

    operations._stop_node.assert_not_called()


def test_stop_requires_link_down(operations):
    with pytest.raises(ExternalServiceError):
        operations.stop_node(TARGET)

    operations._stop_node.assert_not_called()


def test_verified_stop(operations):
    set_drained_state(operations, "down")

    operations.docker.inspect_nodes.return_value[TARGET].running = False

    operations.stop_node(TARGET)

    operations._stop_node.assert_called_once_with(TARGET)


def test_unconfirmed_stop(operations):
    set_drained_state(operations, "down")

    with pytest.raises(ExternalServiceError):
        operations.stop_node(TARGET)


def test_start_requires_link_up(operations):
    operations.network.get_link.return_value.status = "down"

    with pytest.raises(ExternalServiceError):
        operations.start_node(TARGET)

    operations._start_node.assert_not_called()


def test_start_is_idempotent(operations):
    operations.start_node(TARGET)

    operations._start_node.assert_not_called()


def test_verified_start(operations):
    operations.docker.inspect_nodes.side_effect = [
        {TARGET: SimpleNamespace(running=False)},
        {TARGET: SimpleNamespace(running=True)},
    ]

    operations.start_node(TARGET)

    operations._start_node.assert_called_once_with(TARGET)


def test_uncordon_requires_running_container(operations):
    operations.docker.inspect_nodes.return_value[TARGET].running = False

    with pytest.raises(ExternalServiceError):
        operations.uncordon(TARGET)

    operations.kubernetes.uncordon.assert_not_called()


def test_uncordon_requires_ready(operations):
    operations.kubernetes.node_ready.return_value = False

    with pytest.raises(ExternalServiceError):
        operations.uncordon(TARGET)

    operations.kubernetes.uncordon.assert_not_called()


def test_uncordon_requires_link_up(operations):
    operations.network.get_link.return_value.status = "down"

    with pytest.raises(ExternalServiceError):
        operations.uncordon(TARGET)

    operations.kubernetes.uncordon.assert_not_called()


def test_verified_uncordon(operations):
    operations.uncordon(TARGET)

    operations.kubernetes.uncordon.assert_called_once_with(TARGET)


@pytest.mark.parametrize(
    ("action", "target", "allowed", "expected"),
    [
        (Action.CONSOLIDATE, TARGET, True, True),
        (Action.CONSOLIDATE, TARGET, False, False),
        (Action.NONE, None, False, False),
        (
            Action.CONSOLIDATE,
            "k3d-green-agent-1",
            True,
            False,
        ),
    ],
)
def test_revalidation(
    operations,
    monkeypatch,
    action,
    target,
    allowed,
    expected,
):
    operations.collector.collect.return_value = (
        SimpleNamespace(oldest_metric_timestamp=time.time() - 1),
        0.8,
    )

    monkeypatch.setattr(
        "optimizer.actions.platform.hydrate_safety_state",
        lambda state, journal, transactions: state,
    )

    monkeypatch.setattr(
        "optimizer.actions.platform.evaluate_state",
        lambda *args: SimpleNamespace(
            decision=Decision(action, target, "test decision"),
            guard=GuardResult(allowed, "test guard"),
        ),
    )

    if expected:
        operations.revalidate_consolidation(TARGET)
    else:
        with pytest.raises(ExternalServiceError):
            operations.revalidate_consolidation(TARGET)

    operations.collector.collect.assert_called_once()


@pytest.mark.parametrize(
    ("action", "target", "allowed", "expected"),
    [
        (Action.RESTORE, TARGET, True, True),
        (Action.RESTORE, TARGET, False, False),
        (Action.NONE, None, False, False),
        (
            Action.RESTORE,
            "k3d-green-agent-1",
            True,
            False,
        ),
    ],
)
def test_restoration_revalidation(
    operations,
    monkeypatch,
    action,
    target,
    allowed,
    expected,
):
    operations.collector.collect.return_value = (
        SimpleNamespace(oldest_metric_timestamp=time.time() - 1),
        2.4,
    )

    monkeypatch.setattr(
        "optimizer.actions.platform.hydrate_safety_state",
        lambda state, journal, transactions: state,
    )

    monkeypatch.setattr(
        "optimizer.actions.platform.evaluate_state",
        lambda *args: SimpleNamespace(
            decision=Decision(action, target, "test restoration"),
            guard=GuardResult(allowed, "test guard"),
        ),
    )

    if expected:
        operations.revalidate_restoration(TARGET)
    else:
        with pytest.raises(ExternalServiceError):
            operations.revalidate_restoration(TARGET)

    operations.collector.collect.assert_called_once()


@pytest.mark.parametrize("fault", ["protected", "lost_node", "new_pod", "cpu_pressure"])
def test_post_drain_change_blocks_stop(operations, fault):
    state = set_drained_state(operations, "down")
    used = 0.8
    if fault == "protected":
        state = replace(
            state,
            nodes=tuple(replace(n, protected=True) if n.name == TARGET else n for n in state.nodes),
        )
    elif fault == "lost_node":
        state = replace(
            state,
            nodes=tuple(
                replace(n, ready=False) if n.name == "k3d-green-agent-0" else n for n in state.nodes
            ),
        )
    elif fault == "new_pod":
        state = replace(
            state, pods=(PodState("default", "critical", TARGET, "DaemonSet", 0.1, True),)
        )
    else:
        used = 2.3

    operations.collector.collect.return_value = (state, used)
    with pytest.raises(ExternalServiceError):
        operations.stop_node(TARGET)
    operations._stop_node.assert_not_called()


def test_stale_post_drain_metrics_block_link_disable(operations):
    state = set_drained_state(operations, "up")
    state = replace(state, oldest_metric_timestamp=state.timestamp - 61)
    operations.collector.collect.return_value = (state, 0.8)

    with pytest.raises(ExternalServiceError, match="stale"):
        operations.disable_link(TARGET)

    operations.network.disable.assert_not_called()


@pytest.mark.parametrize("method", ["disable_link", "stop_node"])
def test_new_fast_pressure_blocks_irreversible_step(operations, method):
    state = set_drained_state(operations, "down" if method == "stop_node" else "up")
    operations.collector.prometheus.instant.return_value = [
        MetricSeries({"node": n.name}, (MetricSample(state.timestamp, 0.8),)) for n in state.nodes
    ]

    with pytest.raises(ExternalServiceError, match="Fast CPU pressure"):
        getattr(operations, method)(TARGET)

    operations.network.disable.assert_not_called()
    operations._stop_node.assert_not_called()


def test_fast_restoration_revalidation_does_not_require_pod_metrics(operations):
    state = set_drained_state(operations, "down")
    state = replace(
        state,
        nodes=tuple(
            replace(n, ready=False, schedulable=False, container_running=False)
            if n.name == TARGET
            else n
            for n in state.nodes
        ),
    )
    operations.transactions.read.return_value = None
    operations.journal.last_node_action.return_value = state.timestamp - 10
    operations.collector.collect_inventory.return_value = state
    operations.collector.prometheus.instant.return_value = [
        MetricSeries({"node": n.name}, (MetricSample(state.timestamp, 0.95),))
        for n in state.nodes
        if n.ready
    ]
    operations.collector.prometheus.source_timestamps.return_value = {
        (("node", n.name),): state.timestamp - 1 for n in state.nodes if n.ready
    }
    operations.collector.collect.side_effect = ExternalServiceError("Missing app metrics")
    operations.revalidate_restoration(TARGET)
    operations.collector.collect.assert_not_called()
