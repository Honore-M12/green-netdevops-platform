"""Platform adapter for verified node operations."""

import time
from dataclasses import replace

from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.collector import build_snapshot, require_fresh_metrics
from optimizer.config import ALLOWED_STOPPABLE_NODES
from optimizer.decisions import Action, Decision
from optimizer.evaluation import evaluate_state
from optimizer.guards import evaluate_guards
from optimizer.journal import JournalError
from optimizer.models import ExternalServiceError
from optimizer.pressure import (
    read_pressure,
    require_consolidation_headroom,
    restoration_candidate,
)
from optimizer.safety import hydrate_safety_state

NODE_LINKS = {topology[0]: link_id for link_id, topology in LINK_TOPOLOGY.items()}


class PlatformNodeOperations:
    def __init__(
        self,
        *,
        collector,
        kubernetes,
        docker,
        network,
        journal,
        transactions,
        config,
        stop_node,
        start_node,
    ):
        self.collector = collector
        self.kubernetes = kubernetes
        self.docker = docker
        self.network = network
        self.journal = journal
        self.transactions = transactions
        self.config = config
        self._stop_node = stop_node
        self._start_node = start_node

    def _authorize(self, node):
        if node not in ALLOWED_STOPPABLE_NODES or node not in self.config.guards.stoppable_nodes:
            raise ExternalServiceError(f"Unauthorized node: {node}")

    def _authorize_mutation(self, node):
        self._authorize(node)

        if self.config.dry_run:
            raise ExternalServiceError("Platform mutation forbidden in dry-run")

    def revalidate_consolidation(self, node):
        self._authorize_mutation(node)

        state, used_cpu = self.collector.collect(time.time())

        state = hydrate_safety_state(
            state,
            self.journal,
            self.transactions,
        )

        evaluation = evaluate_state(
            self.collector.prometheus,
            state,
            used_cpu,
            self.config,
        )

        if evaluation.decision.action != Action.CONSOLIDATE or evaluation.decision.target != node:
            raise ExternalServiceError(
                f"Consolidation decision no longer valid: {evaluation.decision.reason}"
            )

        if evaluation.guard is None or not evaluation.guard.allowed:
            reason = (
                evaluation.guard.reason if evaluation.guard is not None else "missing_guard_result"
            )

            raise ExternalServiceError(f"Consolidation guard rejected: {reason}")

        require_fresh_metrics(state, self.config, time.time())
        self._require_fast_headroom()

    def _require_fast_headroom(self):
        current = self.collector.collect_inventory(time.time())
        pressure = read_pressure(
            self.collector.prometheus,
            current,
            self.config,
            reference_time=time.time(),
        )
        require_consolidation_headroom(pressure, self.config)

    def cordon(self, node):
        self._authorize_mutation(node)
        self.kubernetes.cordon(node)

    def is_cordoned(self, node):
        self._authorize(node)
        return self.kubernetes.is_cordoned(node)

    def drain(self, node):
        self._authorize_mutation(node)
        self.kubernetes.drain(node, check_pressure=self._require_fast_headroom)

    def verify_evacuated_workloads(self, node):
        self._authorize(node)

        return self.kubernetes.verify_evacuated_workloads(node)

    def _revalidate_drained_node(self, node, link_status):
        """Check live state again before an irreversible consolidation step."""
        pending = self.transactions.read()
        expected_step = "link_disable_pending" if link_status == "up" else "docker_stop_pending"
        if (
            pending is None
            or pending.action != Action.CONSOLIDATE.value
            or pending.target != node
            or pending.step != expected_step
        ):
            raise ExternalServiceError("No matching consolidation transaction")

        # Replacement pods may not have appeared in Prometheus yet.
        deadline = time.monotonic() + min(30, self.config.guards.drain_timeout_s)
        while True:
            # Check pressure even while new application metrics are missing.
            self._require_fast_headroom()
            try:
                state, used_cpu = self.collector.collect(time.time())
                break
            except ExternalServiceError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(2, remaining))

        state = hydrate_safety_state(state, self.journal, self.transactions)
        guard = evaluate_guards(
            Decision(Action.CONSOLIDATE, node, "post_drain_revalidation"),
            replace(state, action_in_progress=False),
            self.config,
            consolidation_link_status=link_status,
        )
        if not guard.allowed:
            raise ExternalServiceError(f"Post-drain guard rejected: {guard.reason}")

        snapshot = build_snapshot(state, used_cpu, self.config)
        remaining_capacity = (len(snapshot.ready_nodes) - 1) * self.config.node_cpu_capacity
        if (
            snapshot.cpu_unschedulable
            or snapshot.requested_cpu / remaining_capacity
            >= self.config.rules.consolidate_node.projected_utilization_below
            or snapshot.used_cpu / remaining_capacity > 0.75
        ):
            raise ExternalServiceError("Capacity changed during drain")

        if not self.verify_evacuated_workloads(node):
            raise ExternalServiceError("Workload evacuation no longer confirmed")

        require_fresh_metrics(state, self.config, time.time())
        self._require_fast_headroom()

    def disable_link(self, node):
        self._authorize_mutation(node)
        self._revalidate_drained_node(node, "up")
        self.network.disable(NODE_LINKS[node])

    def enable_link(self, node):
        self._authorize_mutation(node)
        self.network.enable(NODE_LINKS[node])

    def link_status(self, node):
        self._authorize(node)

        return self.network.get_link(NODE_LINKS[node]).status

    def container_running(self, node):
        self._authorize(node)

        containers = self.docker.inspect_nodes()

        if node not in containers:
            raise ExternalServiceError(f"Container missing: {node}")

        return containers[node].running

    def node_ready(self, node):
        self._authorize(node)
        return self.kubernetes.node_ready(node)

    def stop_node(self, node):
        self._authorize_mutation(node)

        if not self.is_cordoned(node):
            raise ExternalServiceError("Cannot stop an uncordoned node")

        if not self.verify_evacuated_workloads(node):
            raise ExternalServiceError("Workload evacuation no longer confirmed")

        if self.link_status(node) != "down":
            raise ExternalServiceError("Cannot stop node before link is down")

        self._revalidate_drained_node(node, "down")

        try:
            result = self._stop_node(node)

            if result is False:
                raise ExternalServiceError("Node stop reported failure")

        except Exception as exc:
            raise ExternalServiceError(f"Node stop failed: {exc}") from exc

        if self.container_running(node):
            raise ExternalServiceError("Container still running after stop")

    def start_node(self, node):
        self._authorize_mutation(node)

        if self.link_status(node) != "up":
            raise ExternalServiceError("Cannot start node before link is up")

        if self.container_running(node):
            return

        try:
            result = self._start_node(node)

            if result is False:
                raise ExternalServiceError("Node start reported failure")

        except Exception as exc:
            raise ExternalServiceError(f"Node start failed: {exc}") from exc

        if not self.container_running(node):
            raise ExternalServiceError("Container not running after start")

    def uncordon(self, node):
        self._authorize_mutation(node)

        if not self.container_running(node):
            raise ExternalServiceError("Cannot uncordon a stopped container")

        if not self.node_ready(node):
            raise ExternalServiceError("Cannot uncordon a NotReady node")

        if self.link_status(node) != "up":
            raise ExternalServiceError("Cannot uncordon before link is up")

        self.kubernetes.uncordon(node)

    def revalidate_restoration(self, node):
        self._authorize_mutation(node)

        inventory = hydrate_safety_state(
            self.collector.collect_inventory(time.time()),
            self.journal,
            self.transactions,
        )
        try:
            pressure = read_pressure(
                self.collector.prometheus,
                inventory,
                self.config,
                reference_time=time.time(),
            )
        except ExternalServiceError:
            # The original sustained-demand path remains available, but it
            # still requires independently validated, fresh slow metrics.
            pressure = None
        candidate = restoration_candidate(inventory, pressure, self.config) if pressure else None
        if candidate is not None:
            decision, guard = candidate
            if decision.target != node or not guard.allowed:
                raise ExternalServiceError(f"Fast restoration guard rejected: {guard.reason}")
            return

        state, used_cpu = self.collector.collect(time.time())

        state = hydrate_safety_state(
            state,
            self.journal,
            self.transactions,
        )

        evaluation = evaluate_state(
            self.collector.prometheus,
            state,
            used_cpu,
            self.config,
        )

        if evaluation.decision.action != Action.RESTORE or evaluation.decision.target != node:
            raise ExternalServiceError(
                f"Restoration decision no longer valid: {evaluation.decision.reason}"
            )

        if evaluation.guard is None or not evaluation.guard.allowed:
            reason = (
                evaluation.guard.reason if evaluation.guard is not None else "missing_guard_result"
            )

            raise ExternalServiceError(f"Restoration guard rejected: {reason}")

        require_fresh_metrics(state, self.config, time.time())

    def revalidate_recovery(self, node):
        """Validate a security recovery independently of Prometheus."""
        from optimizer.reconciliation import plan_reconciliation

        self._authorize_mutation(node)

        state = self.collector.collect_inventory(time.time())

        plan = plan_reconciliation(
            state.nodes,
            state.links,
            self.config,
        )

        if plan.blocked:
            raise ExternalServiceError(f"Recovery blocked: {plan.reason}")

        if node not in plan.restore_nodes:
            raise ExternalServiceError("Node no longer requires recovery")

        try:
            pending = self.transactions.read()
        except JournalError as exc:
            raise ExternalServiceError(f"Transaction unavailable: {exc}") from exc

        if pending is not None and (
            pending.target != node
            or pending.action
            not in {
                Action.CONSOLIDATE.value,
                Action.RESTORE.value,
            }
        ):
            raise ExternalServiceError("Conflicting unfinished transaction")
