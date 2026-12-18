"""Optimizer loop and HTTP metrics tests."""

import threading
from unittest.mock import Mock

import requests

from optimizer.main import run_loop
from optimizer.observability import OptimizerMetrics


def test_single_cycle():
    runtime = Mock()
    stop = threading.Event()

    run_loop(
        runtime,
        interval=30,
        stop_event=stop,
        once=True,
    )

    runtime.cycle.assert_called_once()


def test_stopped_loop_does_not_execute():
    runtime = Mock()
    stop = threading.Event()
    stop.set()

    run_loop(
        runtime,
        interval=30,
        stop_event=stop,
    )

    runtime.cycle.assert_not_called()


def test_stop_requested_during_cycle():
    runtime = Mock()
    stop = threading.Event()

    runtime.cycle.side_effect = lambda now: stop.set()

    run_loop(
        runtime,
        interval=30,
        stop_event=stop,
    )

    runtime.cycle.assert_called_once()


def test_http_metrics_endpoint():
    metrics = OptimizerMetrics(dry_run=True)

    server, thread = metrics.serve(port=0)

    try:
        port = server.server_port

        response = requests.get(
            f"http://127.0.0.1:{port}/metrics",
            timeout=5,
        )

        assert response.status_code == 200

        assert "optimizer_dry_run 1.0" in response.text

        assert "# TYPE optimizer_actions_total counter" in response.text

    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
