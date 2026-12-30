"""Verified node consolidation and compensating operations."""

import logging
import time

from optimizer.actions.interfaces import ActionOutcome, NodeOperations
from optimizer.config import ALLOWED_STOPPABLE_NODES
from optimizer.decisions import Action
from optimizer.journal import JournalError
from optimizer.models import ExternalServiceError

LOGGER = logging.getLogger(__name__)


class ConsolidationExecutor:
    def __init__(
        self,
        operations: NodeOperations,
        transactions,
        *,
        dry_run: bool = True,
    ):
        self.operations = operations
        self.transactions = transactions
        self.dry_run = dry_run

    @staticmethod
    def _require(condition: bool, message: str):
        if not condition:
            raise ExternalServiceError(message)

    def execute(self, node: str) -> ActionOutcome:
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
            self.operations.revalidate_consolidation(node)

        except ExternalServiceError as exc:
            return ActionOutcome(
                "skipped",
                f"revalidation_failed: {exc}",
                (),
            )

        try:
            self.transactions.begin(
                Action.CONSOLIDATE,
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

        cordon_attempted = False
        link_attempted = False

        try:
            self.transactions.advance("cordon_pending")
            cordon_attempted = True

            self.operations.cordon(node)

            self._require(
                self.operations.is_cordoned(node),
                "Cordon not confirmed",
            )

            steps.append("cordon_verified")
            self.transactions.advance("cordon_verified")

            self.transactions.advance("drain_pending")

            self.operations.drain(node)
            steps.append("drain_completed")

            self._require(
                self.operations.verify_evacuated_workloads(node),
                "Workload evacuation not confirmed",
            )

            steps.append("workloads_verified")
            self.transactions.advance("workloads_verified")

            self.transactions.advance("link_disable_pending")
            link_attempted = True

            self.operations.disable_link(node)

            self._require(
                self.operations.link_status(node) == "down",
                "Link down not confirmed",
            )

            steps.append("link_down_verified")
            self.transactions.advance("link_down_verified")

            self.transactions.advance("docker_stop_pending")

            self.operations.stop_node(node)

            self._require(
                not self.operations.container_running(node),
                "Docker stop not confirmed",
            )

            steps.append("docker_stop_verified")
            self.transactions.advance("docker_stop_verified")

            self._require(
                self.operations.link_status(node) == "down",
                "Final link state inconsistent",
            )

            steps.append("final_state_verified")
            self.transactions.advance("final_state_verified")

            return ActionOutcome(
                "success",
                "node_consolidated",
                tuple(steps),
            )

        except Exception as exc:
            LOGGER.error(
                "Consolidation failed for %s: %s",
                node,
                exc,
            )

            recovered = self._rollback(
                node,
                steps,
                cordon_attempted=cordon_attempted,
                link_attempted=link_attempted,
            )

            try:
                self.transactions.advance("rollback_verified" if recovered else "recovery_required")

            except JournalError:
                recovered = False

            return ActionOutcome(
                "failed",
                f"consolidation_failed: {exc}",
                tuple(steps),
                degraded=not recovered,
            )

    def _rollback(
        self,
        node,
        steps,
        *,
        cordon_attempted,
        link_attempted,
    ) -> bool:
        """Attempt safe compensation and verify its result."""

        if link_attempted:
            try:
                self.operations.enable_link(node)

                self._require(
                    self.operations.link_status(node) == "up",
                    "Link recovery not confirmed",
                )

                steps.append("rollback_link_up_verified")

            except Exception as exc:
                steps.append(f"rollback_link_failed: {exc}")
                return False

        if cordon_attempted:
            try:
                self._require(
                    self.operations.container_running(node),
                    "Container is stopped",
                )

                self._require(
                    self.operations.node_ready(node),
                    "Node is not Ready",
                )

                self.operations.uncordon(node)

                self._require(
                    not self.operations.is_cordoned(node),
                    "Uncordon not confirmed",
                )

                steps.append("rollback_uncordon_verified")

            except Exception as exc:
                steps.append(f"rollback_uncordon_failed: {exc}")
                return False

        return True
