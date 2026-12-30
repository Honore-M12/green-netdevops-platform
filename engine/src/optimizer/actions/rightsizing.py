"""Transactional workload CPU rightsizing."""

import time
from dataclasses import asdict, replace

from optimizer.actions.interfaces import ActionOutcome
from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.collector import build_snapshot, require_fresh_metrics
from optimizer.decisions import Action
from optimizer.detectors import KNOWN_NODES, PROTECTED_NODES
from optimizer.journal import JournalError
from optimizer.models import ExternalServiceError
from optimizer.rightsizing import detect_rightsizing
from optimizer.safety import hydrate_safety_state


class RightsizingExecutor:
    def __init__(
        self,
        *,
        collector,
        workloads,
        journal,
        transactions,
        config,
    ):
        self.collector = collector
        self.workloads = workloads
        self.journal = journal
        self.transactions = transactions
        self.config = config

    def _last_actions(self):
        """Restore per-pod and stable workload cooldowns."""
        actions = {}

        for entry in self.journal.read():
            if (
                entry.dry_run
                or entry.action != Action.RIGHTSIZE.value
                or entry.result not in {"success", "failed"}
            ):
                continue

            targets = [entry.target]

            affected = entry.observed.get("affected_pods", [])

            if isinstance(affected, list):
                targets.extend(target for target in affected if isinstance(target, str))

            for target in targets:
                if target:
                    actions[target] = max(
                        actions.get(target, 0),
                        entry.epoch,
                    )

        return actions

    @staticmethod
    def _validate_inventory(state):
        nodes = {node.name: node for node in state.nodes}

        if len(nodes) != len(state.nodes) or set(nodes) != KNOWN_NODES:
            raise ExternalServiceError("invalid_rightsizing_node_inventory")

        for node in nodes.values():
            if (
                not node.container_exists
                or node.ready != node.container_running
                or (node.ready and not node.schedulable)
            ):
                raise ExternalServiceError("inconsistent_rightsizing_node_state")

        if not all(nodes[name].ready for name in PROTECTED_NODES):
            raise ExternalServiceError("protected_node_unavailable")

        links = {link.link_id: link for link in state.links}

        if len(links) != len(state.links) or set(links) != set(LINK_TOPOLOGY):
            raise ExternalServiceError("invalid_rightsizing_link_inventory")

        for link_id, topology in LINK_TOPOLOGY.items():
            link = links[link_id]

            if (
                link.node,
                link.router,
                link.interface,
            ) != topology:
                raise ExternalServiceError("invalid_rightsizing_link_topology")

            expected = "up" if nodes[link.node].container_running else "down"

            if link.status != expected:
                raise ExternalServiceError("inconsistent_rightsizing_network_state")

    def propose(self, state):
        self._validate_inventory(state)

        last_actions = self._last_actions()

        report = detect_rightsizing(
            self.collector.prometheus,
            state,
            self.config,
            last_actions=last_actions,
        )

        return self.workloads.select(
            report,
            state.timestamp,
            last_actions,
        )

    def execute(self, plan):
        if self.config.dry_run:
            return ActionOutcome(
                "skipped",
                "dry_run",
                (),
            )

        try:
            state, used_cpu = self.collector.collect(time.time())

            state = hydrate_safety_state(
                state,
                self.journal,
                self.transactions,
            )

            snapshot = build_snapshot(state, used_cpu, self.config)
            capacity = len(snapshot.ready_nodes) * self.config.node_cpu_capacity
            if (
                not capacity
                or snapshot.cpu_unschedulable
                or snapshot.used_cpu / capacity > self.config.rules.restore_node.utilization_above
            ):
                raise ExternalServiceError("Rightsizing blocked by CPU pressure")

            fresh, _ = self.propose(state)

            if (
                fresh is None
                or replace(
                    fresh,
                    resource_version=plan.resource_version,
                )
                != plan
            ):
                raise ExternalServiceError("rightsizing_plan_changed")

            require_fresh_metrics(state, self.config, time.time())

        except (ExternalServiceError, JournalError) as exc:
            return ActionOutcome(
                "skipped",
                f"revalidation_failed: {exc}",
                (),
            )

        try:
            self.transactions.begin(
                Action.RIGHTSIZE,
                fresh.target,
                time.time(),
                intent=asdict(fresh),
            )

        except JournalError as exc:
            return ActionOutcome(
                "skipped",
                f"transaction_unavailable: {exc}",
                (),
                degraded=True,
            )

        steps = []

        try:
            self.transactions.advance("request_patch_pending")

            try:
                require_fresh_metrics(state, self.config, time.time())
            except ExternalServiceError as exc:
                self.transactions.advance("rollback_verified")
                return ActionOutcome("failed", f"rightsizing_not_started: {exc}", ())

            self.workloads.patch_and_verify(fresh)

            steps.append("request_and_rollout_verified")

            self.transactions.advance("final_state_verified")

            return ActionOutcome(
                "success",
                "workload_rightsized",
                tuple(steps),
            )

        except Exception as exc:
            try:
                self.transactions.advance("recovery_required")

            except JournalError as journal_exc:
                steps.append(f"transaction_update_failed:{journal_exc}")

            return ActionOutcome(
                "failed",
                f"rightsizing_failed: {exc}",
                tuple(steps),
                degraded=True,
            )
