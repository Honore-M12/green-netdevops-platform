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
