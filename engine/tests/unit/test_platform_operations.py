"""Platform adapter safety and delegation tests."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from optimizer.actions.platform import PlatformNodeOperations
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.decisions import Action, Decision
from optimizer.guards import GuardResult
from optimizer.models import ExternalServiceError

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

    return PlatformNodeOperations(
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
    operations.network.get_link.return_value.status = "down"

    operations.docker.inspect_nodes.return_value[TARGET].running = False

    operations.stop_node(TARGET)

    operations._stop_node.assert_called_once_with(TARGET)


def test_unconfirmed_stop(operations):
    operations.network.get_link.return_value.status = "down"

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
    operations.collector.collect.return_value = (Mock(), 0.8)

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
    operations.collector.collect.return_value = (Mock(), 2.4)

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
