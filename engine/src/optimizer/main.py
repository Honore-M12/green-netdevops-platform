"""Entry point for the Green NetDevOps optimizer."""

import argparse
import logging

from optimizer.config import ConfigurationError, load_config

logger = logging.getLogger(__name__)


def main() -> int:
    """Initialize the optimizer and validate its configuration."""

    parser = argparse.ArgumentParser(
        description="Green NetDevOps optimization engine",
    )

    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate configuration and exit",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    try:
        engine, runtime = load_config()
    except ConfigurationError as exc:
        logger.error("Configuration error: %s", exc)
        return 1

    logger.info("Green NetDevOps Optimizer")
    logger.info("Cluster: %s", runtime.cluster_name)
    logger.info("Rules: %s", runtime.rules_file)
    logger.info("Dry-run: %s", runtime.dry_run)
    logger.info("Loop interval: %s seconds", engine.loop_interval_s)
    logger.info("Prometheus: %s", runtime.prometheus_url)
    logger.info("Network API: %s", runtime.network_api_url)
    logger.info("Decision log: %s", runtime.decision_log)
    logger.info("Configuration validated successfully")

    if args.check_config:
        return 0

    logger.info("Optimizer initialized")
    logger.info("Optimization loop is not implemented yet")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
