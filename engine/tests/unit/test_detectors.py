"""Contractual optimization rule tests."""

from dataclasses import replace

import pytest

from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.decisions import Action
from optimizer.detectors import detect
from optimizer.models import CapacityPoint, ClusterSnapshot

NOW = 1_800_000_000

NODES = (
    "k3d-green-server-0",
    "k3d-green-agent-0",
    "k3d-green-agent-1",
    "k3d-green-agent-2",
)


@pytest.fixture
def config():
    return load_rules(PROJECT_ROOT / "engine/config/rules.yaml")


def snapshot(n=4, requested=1.0, used=0.5, pending=False):
    return ClusterSnapshot(
        timestamp=NOW,
        ready_nodes=frozenset(NODES[:n]),
        stopped_nodes=frozenset(NODES[n:]),
        requested_cpu=requested,
        used_cpu=used,
        cpu_unschedulable=pending,
    )


def history(state, duration=120):
    return [
        CapacityPoint(
            timestamp=timestamp,
            active_nodes=len(state.ready_nodes),
            requested_cpu=state.requested_cpu,
            used_cpu=state.used_cpu,
        )
        for timestamp in range(NOW - duration, NOW + 1, 15)
    ]


@pytest.mark.parametrize(
    ("n", "target"),
    [
        (4, NODES[3]),
        (3, NODES[2]),
    ],
)
def test_consolidation_order(config, n, target):
    state = snapshot(n=n)

    decision = detect(state, history(state), config)

    assert decision.action == Action.CONSOLIDATE
    assert decision.target == target


@pytest.mark.parametrize(
    ("requested", "used", "expected"),
    [
        (1.79, 1.0, Action.CONSOLIDATE),
        (1.80, 1.0, Action.NONE),
        (1.81, 1.0, Action.NONE),
        (1.0, 2.25, Action.CONSOLIDATE),
        (1.0, 2.26, Action.NONE),
    ],
)
def test_consolidation_thresholds(config, requested, used, expected):
    state = snapshot(requested=requested, used=used)

    assert detect(state, history(state), config).action == expected


def test_minimum_active_nodes(config):
    state = snapshot(n=2, requested=0.1)

    decision = detect(state, history(state), config)

    assert decision.action == Action.NONE
    assert decision.reason == "minimum_active_nodes"


def test_incomplete_history(config):
    state = snapshot()
    points = history(state)

    del points[3]

    decision = detect(state, points, config)

    assert decision.action == Action.NONE


def test_insufficient_duration(config):
    state = snapshot()

    decision = detect(state, history(state, duration=105), config)

    assert decision.action == Action.NONE


def test_interrupted_low_utilization(config):
    state = snapshot()
    points = history(state)

    points[4] = replace(points[4], requested_cpu=2.0)

    assert detect(state, points, config).action == Action.NONE


def test_capacity_change_in_history(config):
    state = snapshot(n=3)
    points = history(state)

    points[0] = replace(points[0], active_nodes=4)

    assert detect(state, points, config).action == Action.NONE


@pytest.mark.parametrize(
    ("n", "target"),
    [
        (2, NODES[2]),
        (3, NODES[3]),
    ],
)
def test_restoration_order(config, n, target):
    state = snapshot(n=n, requested=n * 0.80)

    decision = detect(state, history(state, duration=60), config)

    assert decision.action == Action.RESTORE
    assert decision.target == target


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (1.49, Action.NONE),
        (1.50, Action.NONE),
        (1.51, Action.RESTORE),
    ],
)
def test_restoration_threshold(config, requested, expected):
    state = snapshot(n=2, requested=requested)

    assert detect(state, history(state, duration=60), config).action == expected


def test_restoration_requires_duration(config):
    state = snapshot(n=2, requested=1.8)

    assert detect(state, history(state, duration=45), config).action == Action.NONE


def test_pending_pod_triggers_restoration(config):
    state = snapshot(n=2, pending=True)

    decision = detect(state, [], config)

    assert decision.action == Action.RESTORE
    assert decision.target == NODES[2]


def test_pending_pod_without_stopped_nodes(config):
    state = snapshot(n=4, pending=True)

    decision = detect(state, history(state), config)

    assert decision.action == Action.NONE


def test_invalid_cluster_state(config):
    state = snapshot()

    state = replace(
        state,
        ready_nodes=frozenset({NODES[1], NODES[2], NODES[3], "unknown"}),
    )

    assert detect(state, history(state), config).action == Action.NONE


def test_non_finite_metric(config):
    state = snapshot(requested=float("nan"))

    assert detect(state, history(state), config).action == Action.NONE


@pytest.mark.parametrize(
    ("used", "expected"),
    [(1.50, Action.NONE), (1.51, Action.RESTORE), (1.95, Action.RESTORE)],
)
def test_actual_cpu_restoration(config, used, expected):
    state = snapshot(n=2, requested=0.8, used=used)
    decision = detect(state, history(state, duration=60), config)
    assert decision.action == expected
    if expected == Action.RESTORE:
        assert decision.target == NODES[2]
        assert decision.reason == "sustained_high_actual_cpu_usage"


def test_actual_cpu_restoration_requires_continuous_duration(config):
    state = snapshot(n=2, requested=0.8, used=1.95)
    points = history(state, duration=60)
    points[2] = replace(points[2], used_cpu=1.5, requested_cpu=1.8)
    assert detect(state, points, config).action == Action.NONE
