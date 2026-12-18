"""Green NetDevOps optimizer entry point."""

import argparse
import logging
import signal
import threading
import time
from uuid import uuid4

from optimizer.actions.docker_state import DockerStateClient
from optimizer.actions.kubernetes import KubernetesClient
from optimizer.actions.network import NetworkClient
from optimizer.collector import PlatformCollector
from optimizer.config import ConfigurationError, load_config
from optimizer.journal import DecisionJournal, JournalError
from optimizer.metrics import PrometheusClient
from optimizer.models import ExternalServiceError
from optimizer.observability import OptimizerMetrics
from optimizer.runtime import OptimizerRuntime
from optimizer.transactions import TransactionStore

LOGGER = logging.getLogger(__name__)


def build_runtime(config, settings, metrics):
    prometheus = PrometheusClient(str(settings.prometheus_url))

    kubernetes = KubernetesClient(settings.kubeconfig)

    docker = DockerStateClient()

    network = NetworkClient(
        str(settings.network_api_url),
        dry_run=config.dry_run,
    )

    collector = PlatformCollector(
        prometheus,
        kubernetes,
        docker,
        network,
        config,
    )

    return OptimizerRuntime(
        collector=collector,
        config=config,
        journal=DecisionJournal(settings.decision_log),
        transactions=TransactionStore(settings.decision_log.parent),
        metrics=metrics,
        run_id=settings.run_id.strip() or f"engine-{uuid4().hex}",
    )


def run_loop(
    runtime,
    interval,
    stop_event,
    *,
    once=False,
):
    """Run non-overlapping optimizer cycles."""

    while not stop_event.is_set():
        started = time.monotonic()

        runtime.cycle(time.time())

        if once:
            break

        elapsed = time.monotonic() - started

        stop_event.wait(max(0.0, interval - elapsed))


def main() -> int:
    parser = argparse.ArgumentParser(description="Green NetDevOps optimization engine")

    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate configuration and exit",
    )

    parser.add_argument(
        "--once",
        action="store_true",
        help="Execute one evaluation cycle and exit",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        config, settings = load_config()

    except ConfigurationError as exc:
        LOGGER.error("Configuration error: %s", exc)
        return 1

    LOGGER.info("Cluster: %s", settings.cluster_name)

    LOGGER.info("Dry-run: %s", config.dry_run)

    LOGGER.info("Loop interval: %ss", config.loop_interval_s)

    LOGGER.info("Prometheus: %s", settings.prometheus_url)

    LOGGER.info("Network API: %s", settings.network_api_url)

    LOGGER.info("Decision journal: %s", settings.decision_log)

    LOGGER.info("Configuration validated")

    if args.check_config:
        return 0

    stop_event = threading.Event()

    def request_stop(signum, frame):
        stop_event.set()

    previous_sigint = signal.signal(signal.SIGINT, request_stop)

    previous_sigterm = signal.signal(signal.SIGTERM, request_stop)

    server = None
    server_thread = None

    try:
        metrics = OptimizerMetrics(config.dry_run)

        transactions = TransactionStore(settings.decision_log.parent)

        with transactions.exclusive():
            runtime = build_runtime(config, settings, metrics)

            server, server_thread = metrics.serve(port=8000)

            LOGGER.info("Optimizer metrics listening on port 8000")

            run_loop(
                runtime,
                config.loop_interval_s,
                stop_event,
                once=args.once,
            )

        return 0

    except (
        ExternalServiceError,
        JournalError,
        OSError,
    ) as exc:
        LOGGER.error("Optimizer stopped safely: %s", exc)
        return 1

    finally:
        if server is not None:
            server.shutdown()
            server.server_close()

        if server_thread is not None:
            server_thread.join(timeout=5)

        signal.signal(signal.SIGINT, previous_sigint)

        signal.signal(signal.SIGTERM, previous_sigterm)

        LOGGER.info("Optimizer stopped")


if __name__ == "__main__":
    raise SystemExit(main())
