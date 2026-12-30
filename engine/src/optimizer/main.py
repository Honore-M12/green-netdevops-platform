"""Green NetDevOps optimizer entry point."""

import argparse
import logging
import signal
import threading
import time
from importlib import import_module
from uuid import uuid4

from kubernetes import client

from optimizer.actions.consolidation import ConsolidationExecutor
from optimizer.actions.docker_state import DockerStateClient
from optimizer.actions.kubernetes import KubernetesClient
from optimizer.actions.kubernetes_mutations import KubernetesMutations
from optimizer.actions.network import NetworkClient
from optimizer.actions.platform import PlatformNodeOperations
from optimizer.actions.redistribution import ApiRedistributor
from optimizer.actions.restoration import RestorationExecutor
from optimizer.actions.rightsizing import RightsizingExecutor
from optimizer.actions.workloads import WorkloadOperations
from optimizer.collector import PlatformCollector
from optimizer.config import ConfigurationError, load_config
from optimizer.journal import DecisionJournal, JournalError
from optimizer.metrics import PrometheusClient
from optimizer.models import ExternalServiceError
from optimizer.observability import OptimizerMetrics
from optimizer.runtime import OptimizerRuntime
from optimizer.transactions import TransactionStore

LOGGER = logging.getLogger(__name__)


def load_node_callbacks():
    """Resolve R1's driver only when live actions are explicitly enabled."""

    try:
        driver = import_module("optimizer.actions.nodes")
        stop_node = driver.stop_node
        start_node = driver.start_node
    except (ImportError, AttributeError) as exc:
        raise ExternalServiceError(
            "Live mode requires R1's optimizer.actions.nodes with stop_node and start_node"
        ) from exc

    if not callable(stop_node) or not callable(start_node):
        raise ExternalServiceError("R1 node driver callbacks must be callable")

    return stop_node, start_node


def build_runtime(config, settings, metrics, *, transactions=None):
    """Assemble the engine without performing a platform mutation."""

    # Fail before opening any external clients when R1's driver is missing.
    node_callbacks = None if config.dry_run else load_node_callbacks()

    prometheus = PrometheusClient(str(settings.prometheus_url))
    kubernetes = KubernetesClient(settings.kubeconfig)
    docker = DockerStateClient()
    network = NetworkClient(
        str(settings.network_api_url),
        dry_run=config.dry_run,
    )

    collector = PlatformCollector(prometheus, kubernetes, docker, network, config)

    journal = DecisionJournal(settings.decision_log)
    if transactions is None:
        transactions = TransactionStore(settings.decision_log.parent)

    # Read-only workload discovery is required even in dry-run. The executor
    # and the runtime both prevent CPU request changes when dry-run is active.
    workloads = WorkloadOperations(
        kubernetes.api,
        client.AppsV1Api(kubernetes.api_client),
        client.AutoscalingV2Api(kubernetes.api_client),
        config,
    )
    rightsizing = RightsizingExecutor(
        collector=collector,
        workloads=workloads,
        journal=journal,
        transactions=transactions,
        config=config,
    )

    consolidation = None
    restoration = None
    recovery = None

    if node_callbacks is not None:
        stop_node, start_node = node_callbacks

        mutations = KubernetesMutations(
            kubernetes.api,
            config,
            dry_run=config.dry_run,
        )
        operations = PlatformNodeOperations(
            collector=collector,
            kubernetes=mutations,
            docker=docker,
            network=network,
            journal=journal,
            transactions=transactions,
            config=config,
            stop_node=stop_node,
            start_node=start_node,
        )

        consolidation = ConsolidationExecutor(operations, transactions, dry_run=config.dry_run)
        restoration = RestorationExecutor(
            operations,
            transactions,
            revalidate=operations.revalidate_restoration,
            redistribute=ApiRedistributor(workloads, client.PolicyV1Api(kubernetes.api_client)),
            dry_run=config.dry_run,
            ready_timeout=config.guards.drain_timeout_s,
        )
        recovery = RestorationExecutor(
            operations,
            transactions,
            revalidate=operations.revalidate_recovery,
            dry_run=config.dry_run,
            ready_timeout=config.guards.drain_timeout_s,
        )
        LOGGER.info("Live node executors connected; platform state still requires validation")
    else:
        LOGGER.info("Dry-run: node mutation driver is not loaded")

    return OptimizerRuntime(
        collector=collector,
        config=config,
        journal=journal,
        transactions=transactions,
        metrics=metrics,
        run_id=settings.run_id.strip() or f"engine-{uuid4().hex}",
        consolidation_executor=consolidation,
        restoration_executor=restoration,
        recovery_executor=recovery,
        rightsizing_executor=rightsizing,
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
            runtime = build_runtime(config, settings, metrics, transactions=transactions)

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
