"""Stateful consolidation and rollback tests."""

import pytest

from optimizer.actions.consolidation import ConsolidationExecutor
from optimizer.models import ExternalServiceError
from optimizer.transactions import TransactionStore

TARGET = "k3d-green-agent-2"


class FakeOperations:
    def __init__(self, faults=()):
        self.faults = set(faults)
        self.calls = []

        self.running = True
        self.ready = True
        self.cordoned = False
        self.evacuated = False
        self.link = "up"

    def _call(self, name):
        self.calls.append(name)

        if name in self.faults:
            raise ExternalServiceError(f"Injected failure: {name}")

    def revalidate_consolidation(self, node):
        self._call("revalidate")

    def cordon(self, node):
        self._call("cordon")
        self.cordoned = True

    def is_cordoned(self, node):
        self._call("is_cordoned")
        return self.cordoned

    def drain(self, node):
        self._call("drain")

        if not self.cordoned:
            raise AssertionError("Drain before cordon")

        self.evacuated = True

    def verify_evacuated_workloads(self, node):
        self._call("verify_workloads")

        return self.evacuated and "workloads_not_ready" not in self.faults

    def disable_link(self, node):
        self._call("disable_link")

        if not self.evacuated:
            raise AssertionError("Link disabled before drain")

        if "link_stays_up" not in self.faults:
            self.link = "down"

        if "disable_partial_failure" in self.faults:
            raise ExternalServiceError("Link disabled but response lost")

    def enable_link(self, node):
        self._call("enable_link")
        self.link = "up"

    def link_status(self, node):
        self._call("link_status")
        return self.link

    def stop_node(self, node):
        self._call("stop_node")

        if self.link != "down":
            raise AssertionError("Docker stopped before link")

        if "docker_stays_running" not in self.faults:
            self.running = False
            self.ready = False

        if "stop_partial_failure" in self.faults:
            raise ExternalServiceError("Container stopped but response lost")

    def container_running(self, node):
        self._call("container_running")
        return self.running

    def node_ready(self, node):
        self._call("node_ready")
        return self.ready

    def uncordon(self, node):
        self._call("uncordon")

        if not self.ready or not self.running:
            raise AssertionError("Unsafe uncordon")

        self.cordoned = False


@pytest.fixture
def execute(tmp_path):
    def run(
        faults=(),
        *,
        dry_run=False,
        node=TARGET,
    ):
        operations = FakeOperations(faults)
        transactions = TransactionStore(tmp_path)

        executor = ConsolidationExecutor(
            operations,
            transactions,
            dry_run=dry_run,
        )

        with transactions.exclusive():
            result = executor.execute(node)

        return result, operations, transactions

    return run


def test_successful_consolidation(execute):
    result, ops, transactions = execute()

    assert result.result == "success"
    assert not result.degraded

    assert ops.cordoned
    assert ops.evacuated
    assert ops.link == "down"
    assert not ops.running

    assert ops.calls == [
        "revalidate",
        "cordon",
        "is_cordoned",
        "drain",
        "verify_workloads",
        "disable_link",
        "link_status",
        "stop_node",
        "container_running",
        "link_status",
    ]

    assert transactions.read().step == "final_state_verified"


@pytest.mark.parametrize(
    "node",
    [
        "k3d-green-server-0",
        "k3d-green-agent-0",
        "unknown-node",
    ],
)
def test_unauthorized_node(execute, node):
    result, ops, transactions = execute(node=node)

    assert result.result == "skipped"
    assert ops.calls == []
    assert transactions.read() is None


def test_dry_run_has_no_side_effect(execute):
    result, ops, transactions = execute(dry_run=True)

    assert result.result == "skipped"
    assert result.detail == "dry_run"

    assert ops.calls == []
    assert ops.running
    assert not ops.cordoned
    assert ops.link == "up"
    assert transactions.read() is None


def test_revalidation_failure(execute):
    result, ops, transactions = execute(["revalidate"])

    assert result.result == "skipped"
    assert ops.calls == ["revalidate"]
    assert transactions.read() is None


@pytest.mark.parametrize(
    "fault",
    [
        "cordon",
        "drain",
        "workloads_not_ready",
    ],
)
def test_failure_before_link_disable(execute, fault):
    result, ops, transactions = execute([fault])

    assert result.result == "failed"
    assert not result.degraded

    assert "disable_link" not in ops.calls
    assert "stop_node" not in ops.calls

    assert ops.running
    assert ops.link == "up"
    assert not ops.cordoned

    assert transactions.read().step == "rollback_verified"


@pytest.mark.parametrize(
    "fault",
    [
        "disable_link",
        "link_stays_up",
        "disable_partial_failure",
    ],
)
def test_link_failure(execute, fault):
    result, ops, _ = execute([fault])

    assert result.result == "failed"
    assert not result.degraded

    assert "stop_node" not in ops.calls
    assert ops.running
    assert ops.link == "up"
    assert not ops.cordoned


@pytest.mark.parametrize(
    "fault",
    [
        "stop_node",
        "docker_stays_running",
    ],
)
def test_docker_failure(execute, fault):
    result, ops, _ = execute([fault])

    assert result.result == "failed"
    assert not result.degraded

    assert ops.running
    assert ops.link == "up"
    assert not ops.cordoned

    assert ops.calls.index("enable_link") < ops.calls.index("uncordon")


def test_partial_docker_stop(execute):
    result, ops, transactions = execute(["stop_partial_failure"])

    assert result.result == "failed"
    assert result.degraded

    assert not ops.running
    assert ops.link == "up"
    assert ops.cordoned

    assert "uncordon" not in ops.calls

    assert transactions.read().step == "recovery_required"


def test_failed_link_rollback(execute):
    result, ops, transactions = execute(["stop_node", "enable_link"])

    assert result.result == "failed"
    assert result.degraded

    assert ops.link == "down"
    assert ops.cordoned
    assert "uncordon" not in ops.calls

    assert transactions.read().step == "recovery_required"


def test_failed_uncordon_rollback(execute):
    result, ops, transactions = execute(["drain", "uncordon"])

    assert result.result == "failed"
    assert result.degraded

    assert ops.running
    assert ops.cordoned

    assert transactions.read().step == "recovery_required"
