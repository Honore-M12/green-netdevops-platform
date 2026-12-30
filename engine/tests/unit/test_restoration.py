"""Stateful restoration and failure handling tests."""

from unittest.mock import Mock

import pytest

from optimizer.actions.restoration import RestorationExecutor
from optimizer.decisions import Action
from optimizer.models import ExternalServiceError
from optimizer.transactions import TransactionStore

TARGET = "k3d-green-agent-2"


class FakeRestorationOperations:
    def __init__(self, faults=()):
        self.faults = set(faults)
        self.calls = []

        self.running = False
        self.ready = False
        self.cordoned = True
        self.link = "down"

    def _call(self, name):
        self.calls.append(name)

        if name in self.faults:
            raise ExternalServiceError(f"Injected failure: {name}")

    def is_cordoned(self, node):
        self._call("is_cordoned")
        return self.cordoned

    def cordon(self, node):
        self._call("cordon")
        self.cordoned = True

    def enable_link(self, node):
        self._call("enable_link")

        if "link_stays_down" not in self.faults:
            self.link = "up"

    def link_status(self, node):
        self._call("link_status")
        return self.link

    def start_node(self, node):
        self._call("start_node")

        if self.link != "up":
            raise AssertionError("Start before link up")

        if "docker_stays_stopped" not in self.faults:
            self.running = True

        if "node_stays_not_ready" not in self.faults:
            self.ready = self.running

        if "partial_start_failure" in self.faults:
            raise ExternalServiceError("Container started but response lost")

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

        if "uncordon_not_applied" not in self.faults:
            self.cordoned = False

    def stop_node(self, node):
        raise AssertionError("Restoration must never stop a node")

    def disable_link(self, node):
        raise AssertionError("Restoration must never disable a link")


@pytest.fixture
def execute(tmp_path):
    def run(
        faults=(),
        *,
        dry_run=False,
        node=TARGET,
        prepare=None,
        revalidation_failure=False,
        pending=False,
    ):
        operations = FakeRestorationOperations(faults)

        if prepare:
            prepare(operations)

        transactions = TransactionStore(tmp_path)
        revalidate = Mock()

        if revalidation_failure:
            revalidate.side_effect = ExternalServiceError("Decision no longer valid")

        executor = RestorationExecutor(
            operations,
            transactions,
            revalidate=revalidate,
            dry_run=dry_run,
            ready_timeout=0.02,
            poll_interval=0.001,
        )

        with transactions.exclusive():
            if pending:
                transactions.begin(
                    Action.CONSOLIDATE,
                    TARGET,
                    1800000000,
                )

            result = executor.execute(node)

        return (
            result,
            operations,
            transactions,
            revalidate,
        )

    return run


def test_successful_restoration(execute):
    result, ops, transactions, revalidate = execute()

    assert result.result == "success"
    assert not result.degraded

    assert ops.running
    assert ops.ready
    assert not ops.cordoned
    assert ops.link == "up"

    assert (
        ops.calls.index("enable_link") < ops.calls.index("start_node") < ops.calls.index("uncordon")
    )

    revalidate.assert_called_once_with(TARGET)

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
    result, ops, transactions, revalidate = execute(node=node)

    assert result.result == "skipped"
    assert ops.calls == []
    assert transactions.read() is None

    revalidate.assert_not_called()


def test_dry_run(execute):
    result, ops, transactions, revalidate = execute(dry_run=True)

    assert result.result == "skipped"
    assert result.detail == "dry_run"
    assert ops.calls == []
    assert transactions.read() is None

    revalidate.assert_not_called()


def test_revalidation_failure(execute):
    result, ops, transactions, _ = execute(revalidation_failure=True)

    assert result.result == "skipped"
    assert ops.calls == []
    assert transactions.read() is None


@pytest.mark.parametrize(
    "fault",
    [
        "enable_link",
        "link_stays_down",
    ],
)
def test_link_failure(execute, fault):
    result, ops, transactions, _ = execute([fault])

    assert result.result == "failed"
    assert result.degraded

    assert not ops.running
    assert ops.cordoned
    assert "start_node" not in ops.calls
    assert "uncordon" not in ops.calls

    assert transactions.read().step == "recovery_required"


@pytest.mark.parametrize(
    "fault",
    [
        "start_node",
        "docker_stays_stopped",
    ],
)
def test_start_failure(execute, fault):
    result, ops, _, _ = execute([fault])

    assert result.result == "failed"
    assert result.degraded

    assert ops.link == "up"
    assert not ops.running
    assert ops.cordoned

    assert "uncordon" not in ops.calls


def test_ready_timeout(execute):
    result, ops, transactions, _ = execute(["node_stays_not_ready"])

    assert result.result == "failed"
    assert result.degraded
    assert "Ready timeout" in result.detail

    assert ops.running
    assert ops.link == "up"
    assert ops.cordoned
    assert not ops.ready

    assert "uncordon" not in ops.calls

    assert transactions.read().step == "recovery_required"


@pytest.mark.parametrize(
    "fault",
    [
        "uncordon",
        "uncordon_not_applied",
    ],
)
def test_uncordon_failure(execute, fault):
    result, ops, _, _ = execute([fault])

    assert result.result == "failed"
    assert result.degraded

    assert ops.running
    assert ops.ready
    assert ops.link == "up"
    assert ops.cordoned


def test_partial_start_failure(execute):
    result, ops, transactions, _ = execute(["partial_start_failure"])

    assert result.result == "failed"
    assert result.degraded

    assert ops.running
    assert ops.link == "up"
    assert ops.cordoned

    assert transactions.read().step == "recovery_required"


def test_already_running_node(execute):
    def prepare(ops):
        ops.running = True
        ops.ready = True
        ops.link = "up"

    result, ops, _, _ = execute(prepare=prepare)

    assert result.result == "success"
    assert "enable_link" not in ops.calls
    assert "start_node" not in ops.calls
    assert not ops.cordoned


def test_initially_uncordoned_node(execute):
    def prepare(ops):
        ops.cordoned = False

    result, ops, _, _ = execute(prepare=prepare)

    assert result.result == "success"

    assert ops.calls.index("cordon") < ops.calls.index("start_node")


def test_pending_transaction_blocks_restoration(execute):
    result, ops, transactions, _ = execute(pending=True)

    assert result.result == "skipped"
    assert result.degraded
    assert ops.calls == []

    assert transactions.read().action == Action.CONSOLIDATE.value


def test_resume_interrupted_consolidation(tmp_path):
    operations = FakeRestorationOperations()
    transactions = TransactionStore(tmp_path)

    redistribution = Mock()
    executor = RestorationExecutor(
        operations,
        transactions,
        revalidate=Mock(),
        redistribute=redistribution,
        dry_run=False,
        ready_timeout=0.02,
        poll_interval=0.001,
    )

    with transactions.exclusive():
        transactions.begin(
            Action.CONSOLIDATE,
            TARGET,
            1800000000,
        )

        transactions.advance("docker_stop_verified")

        result = executor.execute(
            TARGET,
            resume=True,
        )

    assert result.result == "success"
    assert operations.running
    assert operations.ready
    assert operations.link == "up"
    assert not operations.cordoned

    pending = transactions.read()

    assert pending.action == Action.CONSOLIDATE.value
    assert pending.step == "final_state_verified"
    redistribution.assert_not_called()


@pytest.mark.parametrize("status", ["verified", "skipped", "not_improved", "unconfirmed"])
def test_redistribution_after_restoration_records_result_and_keeps_node(tmp_path, status):
    operations = FakeRestorationOperations()
    transactions = TransactionStore(tmp_path)

    def redistribute(node):
        assert node == TARGET
        assert operations.running and operations.ready and not operations.cordoned
        assert operations.link == "up"
        assert transactions.read().step == "redistribution_pending"
        return {"status": status, "reason": "test"}

    callback = Mock(side_effect=redistribute)
    executor = RestorationExecutor(
        operations,
        transactions,
        revalidate=Mock(),
        redistribute=callback,
        dry_run=False,
    )
    result = executor.execute(TARGET)
    callback.assert_called_once_with(TARGET)
    assert result.result == "success"
    assert result.redistribution["status"] == status
    assert f"redistribution_{status}" in result.steps
    assert operations.running and operations.ready and not operations.cordoned
    assert operations.link == "up"
    assert transactions.read().step == "final_state_verified"


def test_dry_run_never_redistributes(tmp_path):
    operations = FakeRestorationOperations()
    callback = Mock()
    executor = RestorationExecutor(
        operations,
        TransactionStore(tmp_path),
        revalidate=Mock(),
        redistribute=callback,
        dry_run=True,
    )
    assert executor.execute(TARGET).result == "skipped"
    callback.assert_not_called()
