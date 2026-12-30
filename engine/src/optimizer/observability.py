"""Prometheus instrumentation for the optimization engine."""

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    start_http_server,
)

from optimizer.decisions import Action
from optimizer.journal import VALID_RESULTS


class OptimizerMetrics:
    def __init__(self, dry_run: bool):
        self.registry = CollectorRegistry()

        self.actions = Counter(
            "optimizer_actions_total",
            "Optimization decisions by action and result",
            ["action", "result"],
            registry=self.registry,
        )

        self.dry_run = Gauge(
            "optimizer_dry_run",
            "Whether optimizer dry-run mode is enabled",
            registry=self.registry,
        )

        self.dry_run.set(int(dry_run))

        for action in Action:
            if action == Action.NONE:
                continue

            for result in sorted(VALID_RESULTS):
                self.actions.labels(
                    action=action.value,
                    result=result,
                )

    def record(self, action: Action, result: str):
        if result not in VALID_RESULTS:
            raise ValueError("Invalid action result")

        self.actions.labels(
            action=action.value,
            result=result,
        ).inc()

    def serve(self, port: int = 8000):
        return start_http_server(
            port,
            registry=self.registry,
        )
