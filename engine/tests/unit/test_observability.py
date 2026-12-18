"""Prometheus instrumentation tests."""

import pytest
from prometheus_client import generate_latest

from optimizer.decisions import Action
from optimizer.observability import OptimizerMetrics


@pytest.mark.parametrize(
    ("dry_run", "expected"),
    [(True, 1), (False, 0)],
)
def test_dry_run_gauge(dry_run, expected):
    metrics = OptimizerMetrics(dry_run)

    assert metrics.registry.get_sample_value("optimizer_dry_run") == expected


def test_action_counter():
    metrics = OptimizerMetrics(True)

    metrics.record(Action.CONSOLIDATE, "skipped")

    assert (
        metrics.registry.get_sample_value(
            "optimizer_actions_total",
            {
                "action": "consolidate_node",
                "result": "skipped",
            },
        )
        == 1
    )

    assert (
        metrics.registry.get_sample_value(
            "optimizer_actions_total",
            {
                "action": "consolidate_node",
                "result": "success",
            },
        )
        == 0
    )


def test_prometheus_exposition():
    metrics = OptimizerMetrics(True)

    payload = generate_latest(metrics.registry).decode()

    assert "# TYPE optimizer_actions_total counter" in payload
    assert "# TYPE optimizer_dry_run gauge" in payload
    assert "optimizer_dry_run 1.0" in payload


def test_invalid_result():
    metrics = OptimizerMetrics(True)

    with pytest.raises(ValueError):
        metrics.record(Action.CONSOLIDATE, "pending")


def test_independent_registries():
    first = OptimizerMetrics(True)
    second = OptimizerMetrics(False)

    first.record(Action.RESTORE, "success")

    labels = {
        "action": "restore_node",
        "result": "success",
    }

    assert first.registry.get_sample_value("optimizer_actions_total", labels) == 1

    assert second.registry.get_sample_value("optimizer_actions_total", labels) == 0
