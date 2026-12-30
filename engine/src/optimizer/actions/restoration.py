"""Verified node restoration."""

import logging
import time
from collections.abc import Callable

from optimizer.actions.interfaces import ActionOutcome, NodeOperations
from optimizer.config import ALLOWED_STOPPABLE_NODES
from optimizer.decisions import Action
from optimizer.journal import JournalError
from optimizer.models import ExternalServiceError

LOGGER = logging.getLogger(__name__)


class RestorationExecutor:
    def __init__(
        self,
        operations: NodeOperations,
        transactions,
        *,
        revalidate: Callable[[str], None],
        redistribute: Callable[[str], dict] | None = None,
        dry_run: bool = True,
        ready_timeout: float = 120,
        poll_interval: float = 2,
    ):
        if ready_timeout <= 0 or poll_interval <= 0:
            raise ValueError("Invalid restoration timeout")

        self.operations = operations
        self.transactions = transactions
        self.revalidate = revalidate
        self.redistribute = redistribute
        self.dry_run = dry_run
        self.ready_timeout = ready_timeout
        self.poll_interval = poll_interval

    @staticmethod
    def _require(condition, message):
        if not condition:
            raise ExternalServiceError(message)

    def _wait_ready(self, node):
        deadline = time.monotonic() + self.ready_timeout

        while time.monotonic() < deadline:
            self._require(
                self.operations.container_running(node),
                "Container stopped while waiting for Ready",
            )

            if self.operations.node_ready(node):
                return

            remaining = deadline - time.monotonic()

            if remaining > 0:
                time.sleep(min(self.poll_interval, remaining))

        raise ExternalServiceError("Node Ready timeout")

    def execute(self, node: str, *, resume: bool = False) -> ActionOutcome:
        steps = []

        if node not in ALLOWED_STOPPABLE_NODES:
            return ActionOutcome(
                "skipped",
                "unauthorized_node",
                (),
            )

        if self.dry_run:
            return ActionOutcome(
                "skipped",
                "dry_run",
                (),
            )

        try:
            self.revalidate(node)

        except ExternalServiceError as exc:
            return ActionOutcome(
                "skipped",
                f"revalidation_failed: {exc}",
                (),
            )

        try:
            if resume:
                pending = self.transactions.read()

                if (
                    pending is None
                    or pending.target != node
                    or pending.action
                    not in {
                        Action.CONSOLIDATE.value,
                        Action.RESTORE.value,
                    }
                ):
                    raise JournalError("Invalid transaction recovery target")

                self.transactions.advance("recovery_started")
            else:
                self.transactions.begin(
                    Action.RESTORE,
                    node,
                    time.time(),
                )

        except JournalError as exc:
            return ActionOutcome(
                "skipped",
                f"transaction_unavailable: {exc}",
                (),
                degraded=True,
            )

        redistribution = None
        try:
            # Keep the node unschedulable until recovery.
            self.transactions.advance("cordon_pending")

            if not self.operations.is_cordoned(node):
                self.operations.cordon(node)

            self._require(
                self.operations.is_cordoned(node),
                "Cordon not confirmed",
            )

            steps.append("cordon_verified")
            self.transactions.advance("cordon_verified")

            self.transactions.advance("link_enable_pending")

            if self.operations.link_status(node) != "up":
                self.operations.enable_link(node)

            self._require(
                self.operations.link_status(node) == "up",
                "Link up not confirmed",
            )

            steps.append("link_up_verified")
            self.transactions.advance("link_up_verified")

            self.transactions.advance("docker_start_pending")

            if not self.operations.container_running(node):
                self.operations.start_node(node)

            self._require(
                self.operations.container_running(node),
                "Docker start not confirmed",
            )

            steps.append("docker_start_verified")
            self.transactions.advance("docker_start_verified")

            self.transactions.advance("ready_pending")

            self._wait_ready(node)

            steps.append("node_ready_verified")
            self.transactions.advance("node_ready_verified")

            self.transactions.advance("uncordon_pending")

            self.operations.uncordon(node)

            self._require(
                not self.operations.is_cordoned(node),
                "Uncordon not confirmed",
            )

            steps.append("uncordon_verified")
            self.transactions.advance("uncordon_verified")

            self._require(
                self.operations.container_running(node)
                and self.operations.node_ready(node)
                and self.operations.link_status(node) == "up"
                and not self.operations.is_cordoned(node),
                "Final restoration state inconsistent",
            )

            if self.redistribute is not None and not resume:
                # Crash recovery never replays an optional pod eviction.
                self.transactions.advance("redistribution_pending")
                try:
                    redistribution = self.redistribute(node)
                except ExternalServiceError as exc:
                    redistribution = {"status": "unconfirmed", "reason": str(exc)}
                steps.append(f"redistribution_{redistribution['status']}")
                LOGGER.info("Post-restoration redistribution: %s", redistribution)

                self._require(
                    self.operations.container_running(node)
                    and self.operations.node_ready(node)
                    and self.operations.link_status(node) == "up"
                    and not self.operations.is_cordoned(node),
                    "Node changed during redistribution",
                )

            steps.append("final_state_verified")
            self.transactions.advance("final_state_verified")

            return ActionOutcome(
                "success",
                "node_restored",
                tuple(steps),
                redistribution=redistribution,
            )

        except Exception as exc:
            LOGGER.error(
                "Restoration failed for %s: %s",
                node,
                exc,
            )

            # Never stop the container or disable its link
            # as compensation for a failed restoration.
            try:
                healthy = (
                    self.operations.container_running(node)
                    and self.operations.node_ready(node)
                    and self.operations.link_status(node) == "up"
                )

                if not healthy and not self.operations.is_cordoned(node):
                    self.operations.cordon(node)

                    self._require(
                        self.operations.is_cordoned(node),
                        "Recovery cordon not confirmed",
                    )

                    steps.append("recovery_cordon_verified")

            except Exception as recovery_exc:
                steps.append(f"recovery_cordon_failed: {recovery_exc}")

            try:
                self.transactions.advance("recovery_required")

            except JournalError as journal_exc:
                steps.append(f"transaction_update_failed: {journal_exc}")

            return ActionOutcome(
                "failed",
                f"restoration_failed: {exc}",
                tuple(steps),
                degraded=True,
                redistribution=redistribution,
            )
