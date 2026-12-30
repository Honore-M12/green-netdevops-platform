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

    def instant(self, metric, *, now, **kwargs):
        assert metric == "green_node_cpu_utilization_fast"
        return [
            MetricSeries({"node": node.name}, (MetricSample(now, 0.2),))
            for node in self.state.nodes
            if node.ready
        ]

    def source_timestamps(self, metric, *, now, **kwargs):
        return {
            tuple(sorted(item.labels.items())): now - 15
            for item in self.instant(metric, now=now, **kwargs)
        }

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


class RightsizingPrometheus(HistoricalPrometheus):
    def __init__(
        self,
        state,
        *,
        usage=0.1,
        fault=None,
    ):
        super().__init__(state, fault)
        self.usage = usage

    def history(self, metric, start, end, step, **kwargs):
        if metric != "green_pod_cpu_usage_cores":
            return super().history(metric, start, end, step, **kwargs)

        times = [start + offset for offset in range(0, int(end - start) + 1, step)]

        if self.fault == "missing_usage":
            times.pop(5)

        return [
            MetricSeries(
                {
                    "namespace": pod.namespace,
                    "pod": pod.name,
                    "node": pod.node,
                },
                tuple(
                    MetricSample(
                        timestamp,
                        (self.usage(timestamp) if callable(self.usage) else self.usage),
                    )
                    for timestamp in times
                ),
            )
            for pod in self.state.pods
            if pod.node is not None
        ]


@pytest.mark.parametrize(
    ("usage", "expected_request"),
    [
        (0.10, 150),
        (0.1001, 151),
        (0.02, 50),
    ],
)
def test_rightsizing_request_calculation(config, state, usage, expected_request):
    from optimizer.rightsizing import detect_rightsizing

    report = detect_rightsizing(
        RightsizingPrometheus(state, usage=usage),
        state,
        config,
    )

    assert len(report.candidates) == 1

    candidate = report.candidates[0]

    assert candidate.current_request_m == 1000
    assert candidate.new_request_m == expected_request
    assert candidate.saved_cpu_m == 1000 - expected_request


@pytest.mark.parametrize(
    "usage",
    [
        0.30,
        lambda timestamp: 0.31 if timestamp == NOW - 150 else 0.1,
    ],
)
def test_rightsizing_requires_continuous_underutilization(config, state, usage):
    from optimizer.rightsizing import detect_rightsizing

    report = detect_rightsizing(
        RightsizingPrometheus(state, usage=usage),
        state,
        config,
    )

    assert report.candidates == ()

    assert report.rejected["default/web"] == "underutilization_condition_not_satisfied"


def test_rightsizing_historical_peak_prevents_reduction(config, state):
    from optimizer.rightsizing import detect_rightsizing

    prometheus = RightsizingPrometheus(
        state,
        usage=lambda timestamp: 0.9 if timestamp < NOW - 300 else 0.1,
    )

    report = detect_rightsizing(prometheus, state, config)

    assert report.candidates == ()

    assert report.rejected["default/web"] == "no_cpu_reduction_possible"


@pytest.mark.parametrize(
    "changes",
    [
        {"critical": True},
        {"namespace": "monitoring"},
        {"owner_kind": "DaemonSet"},
        {"owner_kind": "Job"},
    ],
)
def test_rightsizing_excluded_pods(config, state, changes):
    from optimizer.rightsizing import detect_rightsizing

    state = replace(
        state,
        pods=(replace(state.pods[0], **changes),),
    )

    report = detect_rightsizing(
        RightsizingPrometheus(state),
        state,
        config,
    )

    assert report.candidates == ()


@pytest.mark.parametrize(
    ("elapsed", "allowed"),
    [
        (599, False),
        (600, True),
    ],
)
def test_rightsizing_cooldown(config, state, elapsed, allowed):
    from optimizer.rightsizing import detect_rightsizing

    report = detect_rightsizing(
        RightsizingPrometheus(state),
        state,
        config,
        last_actions={
            "default/web": NOW - elapsed,
        },
    )

    assert bool(report.candidates) is allowed


def test_rightsizing_missing_history(config, state):
    from optimizer.rightsizing import detect_rightsizing

    report = detect_rightsizing(
        RightsizingPrometheus(state, fault="missing_usage"),
        state,
        config,
    )

    assert report.candidates == ()

    assert report.rejected["default/web"] == "incomplete_pod_history"


def test_rightsizing_stale_history(config, state):
    from optimizer.rightsizing import detect_rightsizing

    with pytest.raises(InvalidMetricError):
        detect_rightsizing(
            RightsizingPrometheus(state, fault="stale"),
            state,
            config,
        )


def test_rightsizing_unavailable_journal(config, state):
    from optimizer.rightsizing import detect_rightsizing

    state = replace(state, journal_ok=False)

    with pytest.raises(InvalidMetricError):
        detect_rightsizing(
            RightsizingPrometheus(state),
            state,
            config,
        )


@pytest.mark.parametrize("dry_run", [True, False])
def test_runtime_rightsizing(runtime_factory, state, dry_run):
    from unittest.mock import Mock

    pods = (
        replace(
            state.pods[0],
            cpu_request=1.0,
        ),
        replace(
            state.pods[0],
            name="web-second",
            cpu_request=0.9,
        ),
    )

    runtime = runtime_factory(
        dry_run=dry_run,
        platform_state=replace(state, pods=pods),
    )

    plan = Mock()

    plan.target = "default/deployment/web"

    plan.observed.return_value = {
        "old_request_m": 1000,
        "new_request_m": 150,
        "affected_pods": ["default/web"],
    }

    executor = Mock()
    executor.propose.return_value = (plan, {})

    transactional = FakeTransactionalExecutor(
        runtime.transactions,
        Action.RIGHTSIZE,
    )

    executor.execute.side_effect = lambda selected: transactional.execute(selected.target)

    runtime.rightsizing_executor = executor

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.decision.action == Action.RIGHTSIZE
    assert result.journaled
    assert runtime.transactions.read() is None

    if dry_run:
        assert result.result == "skipped"
        executor.execute.assert_not_called()
    else:
        assert result.result == "success"
        executor.execute.assert_called_once_with(plan)

        assert runtime.journal.last_rightsize(plan.target) is not None


def test_rightsizing_failed_patch_preserves_transaction(runtime_factory, monkeypatch):
    from unittest.mock import Mock

    from optimizer.actions.rightsizing import RightsizingExecutor
    from optimizer.actions.workloads import WorkloadPlan

    runtime = runtime_factory(dry_run=False)

    plan = WorkloadPlan(
        namespace="default",
        kind="Deployment",
        name="web",
        uid="dep-001",
        resource_version="100",
        generation=1,
        container="web",
        raw_request="500m",
        current_request_m=500,
        new_request_m=150,
        replicas=1,
        affected_pods=("default/web",),
        limits={"cpu": "1"},
        other_requests={"memory": "128Mi"},
    )

    workloads = Mock()

    workloads.patch_and_verify.side_effect = InvalidMetricError("Simulated rollout failure")

    executor = RightsizingExecutor(
        collector=runtime.collector,
        workloads=workloads,
        journal=runtime.journal,
        transactions=runtime.transactions,
        config=runtime.config,
    )

    monkeypatch.setattr(
        executor,
        "propose",
        lambda state: (plan, {}),
    )
    monkeypatch.setattr("optimizer.actions.rightsizing.time.time", lambda: NOW)

    with runtime.transactions.exclusive():
        result = executor.execute(plan)

    assert result.result == "failed"
    assert result.degraded

    pending = runtime.transactions.read()

    assert pending.action == Action.RIGHTSIZE.value
    assert pending.target == plan.target
    assert pending.step == "recovery_required"


def test_runtime_resolves_recorded_rightsize_transaction(runtime_factory):
    from optimizer.journal import make_entry
    from optimizer.runtime import transaction_identity

    runtime = runtime_factory(dry_run=False)
    target = "default/deployment/web"
    runtime.transactions.begin(Action.RIGHTSIZE, target, NOW - 10)
    runtime.transactions.advance("final_state_verified")
    pending = runtime.transactions.read()

    runtime.journal.append(
        make_entry(
            run_id="previous",
            action=Action.RIGHTSIZE,
            target=target,
            observed={"transaction": transaction_identity(pending)},
            dry_run=False,
            result="success",
            detail="completed",
            timestamp=NOW - 5,
        )
    )

    result = runtime.cycle(NOW)
    assert result.detail == "recorded_transaction_resolved"
    assert runtime.transactions.read() is None
    assert sum(entry.result == "success" for entry in runtime.journal.read()) == 1


def test_rightsizing_fallback_on_candidate_guard(runtime_factory, state):
    from unittest.mock import Mock

    pods = (replace(state.pods[0], critical=True),)
    runtime = runtime_factory(platform_state=replace(state, pods=pods))
    plan = Mock()
    plan.target = "default/deployment/api"
    plan.observed.return_value = {"old_request_m": 500, "new_request_m": 150}
    runtime.rightsizing_executor = Mock()
    runtime.rightsizing_executor.propose.return_value = (plan, {})

    result = runtime.cycle(NOW)
    assert result.decision.action == Action.RIGHTSIZE
    assert result.result == "skipped"
    assert runtime.journal.read()[-1].observed["blocked_node_action"]["reason"] == (
        "critical_pod_on_candidate"
    )
    runtime.rightsizing_executor.execute.assert_not_called()


def test_rightsizing_not_attempted_on_actual_cpu_saturation(runtime_factory):
    from unittest.mock import Mock

    runtime = runtime_factory()
    original_collect = runtime.collector.collect
    runtime.collector.collect = lambda now: (original_collect(now)[0], 3.5)
    runtime.rightsizing_executor = Mock()

    result = runtime.cycle(NOW)

    assert result.decision.action == Action.NONE
    runtime.rightsizing_executor.propose.assert_not_called()


def test_runtime_journal_contains_capacity_evidence(runtime_factory):
    runtime = runtime_factory()
    runtime.cycle(NOW)
    observed = runtime.journal.read()[-1].observed
    assert observed["requested_cpu"] == 1.0
    assert observed["projected_request_utilization"] == pytest.approx(1 / 3)
    assert observed["projected_actual_utilization"] == pytest.approx(0.8 / 3)


def test_metric_freshness_expires_after_collection(config, state):
    from optimizer.collector import require_fresh_metrics

    state = replace(state, oldest_metric_timestamp=NOW - 59)
    require_fresh_metrics(state, config, NOW)
    with pytest.raises(InvalidMetricError, match="expired"):
        require_fresh_metrics(state, config, NOW + 2)


def test_actual_cpu_restoration_uses_sixty_second_history(config, state):
    nodes = tuple(
        replace(n, ready=False, schedulable=False, container_running=False)
        if not n.protected
        else n
        for n in state.nodes
    )
    links = tuple(
        replace(link, status="down") if link.link_id in {"LINK-A1", "LINK-A2"} else link
        for link in state.links
    )
    pods = (replace(state.pods[0], node="k3d-green-agent-0", cpu_request=0.8),)
    state = replace(state, nodes=nodes, links=links, pods=pods)

    class SaturatedPrometheus(HistoricalPrometheus):
        def history(self, metric, start, end, step, **kwargs):
            series = super().history(metric, start, end, step, **kwargs)
            if metric == "green_node_cpu_utilization":
                assert end - start == 60
                return [
                    replace(item, samples=tuple(replace(s, value=0.95) for s in item.samples))
                    for item in series
                ]
            return series

    result = evaluate_state(SaturatedPrometheus(state), state, 1.9, config)
    assert result.decision.action == Action.RESTORE
    assert result.decision.target == "k3d-green-agent-1"
    assert result.decision.reason == "sustained_high_actual_cpu_usage"
    assert result.guard.allowed


def fast_cpu(runtime, values, *, stale=False):
    """Use actual per-node observations instead of the historical test defaults."""

    def instant(metric, *, now, **kwargs):
        assert metric == "green_node_cpu_utilization_fast"
        return [
            MetricSeries({"node": node}, (MetricSample(now, value),))
            for node, value in values.items()
        ]

    def timestamps(metric, *, now, **kwargs):
        return {(("node", node),): now - (45 if stale else 10) for node in values}

    runtime.collector.prometheus.instant = instant
    runtime.collector.prometheus.source_timestamps = timestamps


@pytest.mark.parametrize("fault", ["high_pressure", "missing", "stale"])
def test_fast_observation_vetoes_consolidation(runtime_factory, state, fault):
    runtime = runtime_factory()
    values = {node.name: 0.65 if fault == "high_pressure" else 0.1 for node in state.nodes}
    if fault == "missing":
        values.pop(TARGET)
    fast_cpu(runtime, values, stale=fault == "stale")

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.decision.action == Action.CONSOLIDATE
    assert result.result == "skipped"
    assert result.detail in {
        "Fast CPU pressure prevents consolidation",
        "fast_pressure_unavailable",
    }


@pytest.mark.parametrize(
    ("usage", "reason"),
    [
        ((0.83, 0.82, 0.81), "fast_high_cluster_cpu"),
        ((0.95, 0.2, 0.1), "fast_hot_node"),
    ],
)
def test_fast_restoration_without_pod_history_or_wait(runtime_factory, state, usage, reason):
    state = replace(
        state,
        nodes=tuple(
            replace(node, ready=False, schedulable=False, container_running=False)
            if node.name == TARGET
            else node
            for node in state.nodes
        ),
        links=tuple(
            replace(link, status="down") if link.node == TARGET else link for link in state.links
        ),
        pods=(),
    )
    runtime = runtime_factory(platform_state=state)
    runtime.startup_checked = True

    # A new replacement pod has no recording rule yet.
    def failing_collection(now):
        raise InvalidMetricError("Missing application metrics")

    runtime.collector.collect = failing_collection
    fast_cpu(runtime, dict(zip((n.name for n in state.nodes if n.ready), usage, strict=True)))
    runtime.journal.last_node_action = lambda: NOW - 10

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.decision.action == Action.RESTORE
    assert result.decision.target == TARGET
    assert result.detail == f"dry_run: {reason}"
    entry = runtime.journal.read()[-1]
    assert entry.observed["pressure_signal"] == "fast"
    assert entry.observed["fast_cpu_max"] == max(usage)


def test_fast_restore_still_blocks_inconsistent_network(runtime_factory, state):
    state = replace(
        state,
        nodes=tuple(
            replace(node, ready=False, schedulable=False, container_running=False)
            if node.name == TARGET
            else node
            for node in state.nodes
        ),
        pods=(),
        # The link erroneously remains up.
    )
    runtime = runtime_factory(platform_state=state)
    runtime.startup_checked = True
    fast_cpu(runtime, {n.name: 0.95 for n in state.nodes if n.ready})

    with runtime.transactions.exclusive():
        result = runtime.cycle(NOW)

    assert result.detail == "inconsistent_node_link_state"


def test_runtime_records_redistribution_evidence(runtime_factory):
    from optimizer.actions.interfaces import ActionOutcome
    from optimizer.decisions import Decision

    runtime = runtime_factory(dry_run=False)
    evidence = {
        "status": "verified",
        "before": {"api-a": "agent-0", "api-b": "agent-0"},
        "after": {"api-c": "agent-1", "api-b": "agent-0"},
    }
    with runtime.transactions.exclusive():
        runtime.transactions.begin(Action.RESTORE, TARGET, NOW)
        runtime.transactions.advance("final_state_verified")
        result = runtime._finish_action(
            Decision(Action.RESTORE, TARGET, "test"),
            ActionOutcome(
                "success", "node_restored", ("final_state_verified",), redistribution=evidence
            ),
            {},
        )
    assert result.journaled
    assert runtime.journal.read()[-1].observed["redistribution"] == evidence
    assert runtime.transactions.read() is None
