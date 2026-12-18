"""Integration tests for historical node decision evaluation."""

from dataclasses import replace

import pytest

from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.decisions import Action
from optimizer.evaluation import evaluate_state
from optimizer.history import reconstruct_history
from optimizer.models import (
    InvalidMetricError,
    MetricSample,
    MetricSeries,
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
        pods=(
            PodState(
                "default",
                "web",
                TARGET,
                "ReplicaSet",
                1.0,
            ),
        ),
        links=links,
        prometheus_ok=True,
        metrics_valid=True,
        oldest_metric_timestamp=NOW - 15,
        kubernetes_ok=True,
        docker_ok=True,
        network_ok=True,
        journal_ok=True,
    )


class HistoricalPrometheus:
    """Deterministic historical observations."""

    def __init__(self, state, fault=None):
        self.state = state
        self.fault = fault

    def history(self, metric, start, end, step, **kwargs):
        times = [start + offset for offset in range(0, int(end - start) + 1, step)]

        if metric == "green_node_active":
            rows = [({"node": node.name}, int(node.ready)) for node in self.state.nodes]

        elif metric == "green_node_cpu_utilization":
            rows = [({"node": node.name}, 0.2) for node in self.state.nodes if node.ready]

        elif metric == "green_pod_cpu_request_cores":
            rows = [
                (
                    {
                        "namespace": pod.namespace,
                        "pod": pod.name,
                        "node": pod.node,
                    },
                    pod.cpu_request,
                )
                for pod in self.state.pods
                if pod.node is not None
            ]

        else:
            raise AssertionError(metric)

        if self.fault == "missing" and metric == "green_node_active":
            times.pop(2)

        if self.fault == "unknown_pod" and metric == "green_pod_cpu_request_cores":
            rows.append(
                (
                    {
                        "namespace": "default",
                        "pod": "old-pod",
                        "node": TARGET,
                    },
                    0.5,
                )
            )

        return [
            MetricSeries(
                labels,
                tuple(MetricSample(timestamp, value) for timestamp in times),
            )
            for labels, value in rows
        ]

    def history_source_timestamps(self, metric, start, end, step, **kwargs):
        series = self.history(metric, start, end, step, **kwargs)

        age = 61 if self.fault == "stale" else 15

        return [
            MetricSeries(
                item.labels,
                tuple(
                    MetricSample(
                        sample.timestamp,
                        sample.timestamp - age,
                    )
                    for sample in item.samples
                ),
            )
            for item in series
        ]


def test_complete_history(config, state):
    points = reconstruct_history(
        HistoricalPrometheus(state),
        state,
        config,
        120,
    )

    assert len(points) == 9
    assert points[0].timestamp == NOW - 120
    assert points[-1].timestamp == NOW

    assert all(point.active_nodes == 4 and point.requested_cpu == 1.0 for point in points)


@pytest.mark.parametrize("fault", ["missing", "stale", "unknown_pod"])
def test_invalid_history(config, state, fault):
    with pytest.raises(InvalidMetricError):
        reconstruct_history(
            HistoricalPrometheus(state, fault),
            state,
            config,
            120,
        )


def test_consolidation_evaluation(config, state):
    result = evaluate_state(
        HistoricalPrometheus(state),
        state,
        0.8,
        config,
    )

    assert result.decision.action == Action.CONSOLIDATE
    assert result.decision.target == TARGET
    assert result.guard.allowed


def test_candidate_blocked_by_guard(config, state):
    state = replace(state, journal_ok=False)

    result = evaluate_state(
        HistoricalPrometheus(state),
        state,
        0.8,
        config,
    )

    assert result.decision.action == Action.CONSOLIDATE
    assert not result.guard.allowed
    assert result.guard.reason == "journal_unavailable"


def test_invalid_history_blocks_evaluation(config, state):
    result = evaluate_state(
        HistoricalPrometheus(state, "stale"),
        state,
        0.8,
        config,
    )

    assert result.decision.action == Action.NONE
    assert result.guard is None
    assert "invalid_observations" in result.decision.reason


def test_restoration_evaluation(config, state):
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

    pods = (
        PodState(
            "default",
            "web",
            "k3d-green-agent-1",
            "ReplicaSet",
            2.4,
        ),
    )

    state = replace(state, nodes=nodes, links=links, pods=pods)

    result = evaluate_state(
        HistoricalPrometheus(state),
        state,
        0.6,
        config,
    )

    assert result.decision.action == Action.RESTORE
    assert result.decision.target == TARGET
    assert result.guard.allowed


class ReadOnlyCollector:
    def __init__(self, state, fault=None):
        self.state = state
        self.prometheus = HistoricalPrometheus(state, fault)

    def collect_inventory(self, now):
        return replace(self.state, timestamp=now)

    def collect(self, now):
        return replace(self.state, timestamp=now), 0.8


@pytest.fixture
def runtime_factory(tmp_path, config, state):
    from optimizer.journal import DecisionJournal
    from optimizer.observability import OptimizerMetrics
    from optimizer.runtime import OptimizerRuntime
    from optimizer.transactions import TransactionStore

    def create(
        *,
        dry_run=True,
        initialize=True,
        fault=None,
        platform_state=None,
    ):
        journal = DecisionJournal(tmp_path / "decisions.jsonl")

        if initialize:
            journal.initialize()

        settings = config.model_copy(update={"dry_run": dry_run})

        return OptimizerRuntime(
            collector=ReadOnlyCollector(platform_state or state, fault),
            config=settings,
            journal=journal,
            transactions=TransactionStore(tmp_path),
            metrics=OptimizerMetrics(dry_run),
            run_id="integration-test",
        )

    return create


def test_runtime_dry_run(runtime_factory):
    runtime = runtime_factory()

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.decision.action == Action.CONSOLIDATE
    assert result.result == "skipped"
    assert result.detail.startswith("dry_run:")
    assert result.journaled

    entries = runtime.journal.read()

    assert len(entries) == 1
    assert entries[0].dry_run
    assert entries[0].result == "skipped"
    assert runtime.journal.last_node_action() is None
    assert runtime.transactions.read() is None


def test_runtime_missing_journal(runtime_factory):
    runtime = runtime_factory(initialize=False)

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.result == "skipped"
    assert result.detail == "journal_unavailable"
    assert not result.journaled
    assert not runtime.journal.path.exists()


def test_runtime_corrupted_journal(runtime_factory):
    runtime = runtime_factory()

    runtime.journal.path.write_text("invalid\n")

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.result == "skipped"
    assert not result.journaled

    assert runtime.journal.path.read_text() == "invalid\n"


def test_runtime_pending_transaction(runtime_factory):
    runtime = runtime_factory()

    with runtime.transactions.exclusive():
        runtime.transactions.begin(
            Action.CONSOLIDATE,
            TARGET,
            NOW - 30,
        )

        result = runtime.cycle(NOW)

    assert result.detail == "unfinished_transaction"
    assert runtime.transactions.read() is not None


def test_runtime_persistent_cooldown(runtime_factory):
    from optimizer.journal import make_entry

    runtime = runtime_factory()

    runtime.journal.append(
        make_entry(
            run_id="previous-run",
            action=Action.CONSOLIDATE,
            target=TARGET,
            observed={},
            dry_run=False,
            result="success",
            detail="previous action",
            timestamp=NOW - 60,
        )
    )

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.result == "skipped"
    assert result.detail == "node_action_cooldown"


def test_runtime_real_execution_disabled(runtime_factory):
    runtime = runtime_factory(dry_run=False)

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.result == "skipped"
    assert result.detail == "action_executor_not_available"
    assert runtime.transactions.read() is None


def test_runtime_invalid_history(runtime_factory):
    runtime = runtime_factory(fault="stale")

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.result == "skipped"
    assert "invalid_observations" in result.detail
    assert result.journaled


def test_runtime_startup_recovery(runtime_factory, state):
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

    runtime = runtime_factory(platform_state=replace(state, nodes=nodes, links=links))

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.detail == "startup_recovery_required"
    assert not runtime.startup_checked

    entry = runtime.journal.read()[-1]

    assert entry.observed["restore_nodes"] == [TARGET]


class FakeTransactionalExecutor:
    def __init__(
        self,
        transactions,
        action,
        *,
        degraded=False,
    ):
        self.transactions = transactions
        self.action = action
        self.degraded = degraded
        self.calls = []

    def execute(self, node, *, resume=False):
        from optimizer.actions.interfaces import ActionOutcome

        self.calls.append((node, resume))

        if not resume:
            self.transactions.begin(
                self.action,
                node,
                NOW,
            )

        if self.degraded:
            self.transactions.advance("recovery_required")

            return ActionOutcome(
                "failed",
                "simulated_recovery_required",
                ("cordon_verified",),
                degraded=True,
            )

        self.transactions.advance("final_state_verified")

        return ActionOutcome(
            "success",
            "simulated_action_completed",
            ("final_state_verified",),
        )


def test_runtime_commits_successful_action(runtime_factory):
    runtime = runtime_factory(dry_run=False)

    executor = FakeTransactionalExecutor(
        runtime.transactions,
        Action.CONSOLIDATE,
    )

    runtime.consolidation_executor = executor

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.result == "success"
    assert result.journaled
    assert executor.calls == [(TARGET, False)]

    assert runtime.transactions.read() is None

    entry = runtime.journal.read()[-1]

    assert entry.result == "success"
    assert entry.observed["transaction"]["target"] == TARGET


def test_runtime_keeps_failed_transaction(runtime_factory):
    runtime = runtime_factory(dry_run=False)

    executor = FakeTransactionalExecutor(
        runtime.transactions,
        Action.CONSOLIDATE,
        degraded=True,
    )

    runtime.consolidation_executor = executor

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)
        next_result = runtime.cycle(NOW + 30)

    assert result.result == "failed"
    assert runtime.halted

    assert runtime.transactions.read() is not None

    assert next_result.detail == ("engine_halted_reconciliation_required")

    assert len(executor.calls) == 1


def test_runtime_preserves_transaction_on_journal_failure(runtime_factory, monkeypatch):
    from optimizer.journal import JournalError

    runtime = runtime_factory(dry_run=False)

    runtime.consolidation_executor = FakeTransactionalExecutor(
        runtime.transactions,
        Action.CONSOLIDATE,
    )

    def fail_append(entry):
        raise JournalError("Injected write failure")

    monkeypatch.setattr(
        runtime.journal,
        "append",
        fail_append,
    )

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert not result.journaled
    assert runtime.halted
    assert runtime.transactions.read() is not None


def test_runtime_dry_run_never_calls_executor(runtime_factory):
    runtime = runtime_factory()

    executor = FakeTransactionalExecutor(
        runtime.transactions,
        Action.CONSOLIDATE,
    )

    runtime.consolidation_executor = executor

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.result == "skipped"
    assert executor.calls == []
    assert runtime.transactions.read() is None


def test_recovery_does_not_require_prometheus(runtime_factory, state, monkeypatch):
    from optimizer.models import ExternalServiceError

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

    runtime = runtime_factory(
        dry_run=False,
        platform_state=replace(state, nodes=nodes, links=links),
    )

    def prometheus_unavailable(now):
        raise ExternalServiceError("Prometheus unavailable")

    monkeypatch.setattr(
        runtime.collector,
        "collect",
        prometheus_unavailable,
    )

    executor = FakeTransactionalExecutor(
        runtime.transactions,
        Action.RESTORE,
    )

    runtime.recovery_executor = executor

    with runtime.transactions.exclusive():
        runtime.transactions.begin(
            Action.CONSOLIDATE,
            TARGET,
            NOW - 30,
        )

        result = runtime.cycle(NOW)

    assert result.result == "success"
    assert result.decision.action == Action.RESTORE
    assert executor.calls == [(TARGET, True)]
    assert runtime.transactions.read() is None


def test_already_recorded_transaction_is_not_replayed(
    runtime_factory,
):
    from optimizer.journal import make_entry
    from optimizer.runtime import transaction_identity

    runtime = runtime_factory(dry_run=False)

    executor = FakeTransactionalExecutor(
        runtime.transactions,
        Action.RESTORE,
    )

    runtime.recovery_executor = executor

    with runtime.transactions.exclusive():
        runtime.transactions.begin(
            Action.RESTORE,
            TARGET,
            NOW - 30,
        )

        runtime.transactions.advance("final_state_verified")

        pending = runtime.transactions.read()

        runtime.journal.append(
            make_entry(
                run_id="previous-run",
                action=Action.RESTORE,
                target=TARGET,
                observed={
                    "transaction": transaction_identity(pending),
                },
                dry_run=False,
                result="success",
                detail="previous restoration",
            )
        )

        result = runtime.cycle(NOW)

    assert result.detail == "recorded_transaction_resolved"
    assert executor.calls == []
    assert runtime.transactions.read() is None

    successful_actions = [entry for entry in runtime.journal.read() if entry.result == "success"]

    assert len(successful_actions) == 1
