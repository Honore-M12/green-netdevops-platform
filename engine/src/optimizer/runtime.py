"""Optimizer decision cycle and transactional execution."""

import logging
import time
from dataclasses import dataclass

from optimizer.collector import require_fresh_metrics
from optimizer.decisions import Action, Decision
from optimizer.evaluation import evaluate_state
from optimizer.journal import JournalError, make_entry
from optimizer.models import ExternalServiceError
from optimizer.pressure import (
    read_pressure,
    require_consolidation_headroom,
    require_pressure_freshness,
    restoration_candidate,
    rightsizing_safe,
)
from optimizer.reconciliation import plan_reconciliation
from optimizer.safety import hydrate_safety_state

LOGGER = logging.getLogger(__name__)

TERMINAL_TRANSACTION_STEPS = {
    "final_state_verified",
    "rollback_verified",
}


@dataclass(frozen=True, slots=True)
class CycleResult:
    decision: Decision
    result: str
    detail: str
    journaled: bool


def transaction_identity(pending):
    return {
        "action": pending.action,
        "target": pending.target,
        "started_at": pending.started_at,
    }


class OptimizerRuntime:
    def __init__(
        self,
        *,
        collector,
        config,
        journal,
        transactions,
        metrics,
        run_id,
        consolidation_executor=None,
        restoration_executor=None,
        recovery_executor=None,
        rightsizing_executor=None,
    ):
        self.collector = collector
        self.config = config
        self.journal = journal
        self.transactions = transactions
        self.metrics = metrics
        self.run_id = run_id

        self.consolidation_executor = consolidation_executor
        self.restoration_executor = restoration_executor
        self.recovery_executor = recovery_executor
        self.rightsizing_executor = rightsizing_executor

        self.startup_checked = False
        self.halted = False

    def _finish(self, decision, result, detail, observed):
        journaled = False

        try:
            self.journal.read()

            self.journal.append(
                make_entry(
                    run_id=self.run_id,
                    action=decision.action,
                    target=decision.target,
                    observed=observed,
                    dry_run=self.config.dry_run,
                    result=result,
                    detail=detail,
                )
            )

            journaled = True

        except (JournalError, ValueError) as exc:
            LOGGER.error(
                "Decision could not be journaled: %s",
                exc,
            )

        self.metrics.record(decision.action, result)

        LOGGER.info(
            "action=%s target=%s result=%s detail=%s",
            decision.action,
            decision.target,
            result,
            detail,
        )

        return CycleResult(
            decision,
            result,
            detail,
            journaled,
        )

    def _skip(self, reason, observed=None):
        return self._finish(
            Decision(Action.NONE, None, reason),
            "skipped",
            reason,
            observed or {},
        )

    def _clear_transaction(self):
        try:
            self.transactions.clear()

        except JournalError as exc:
            self.halted = True

            LOGGER.error("Transaction cleanup failed: %s", exc)

    def _finish_action(self, decision, outcome, observed):
        try:
            pending = self.transactions.read()

        except JournalError as exc:
            self.halted = True

            return self._finish(
                decision,
                "failed",
                f"transaction_unavailable: {exc}",
                observed,
            )

        details = {
            **observed,
            "steps": list(outcome.steps),
            "degraded": outcome.degraded,
        }

        if outcome.redistribution is not None:
            details["redistribution"] = outcome.redistribution

        if pending is not None:
            details["transaction"] = transaction_identity(pending)

        result = self._finish(
            decision,
            outcome.result,
            outcome.detail,
            details,
        )

        if outcome.degraded:
            self.halted = True
            return result

        # A skipped action must not clear an existing transaction.
        if outcome.result == "skipped":
            return result

        if (
            not result.journaled
            or pending is None
            or pending.target != decision.target
            or pending.step not in TERMINAL_TRANSACTION_STEPS
        ):
            self.halted = True
            return result

        self._clear_transaction()

        return result

    def _resolve_healthy_transaction(self, pending):
        """Resolve an interrupted action whose target is now healthy."""

        identity = transaction_identity(pending)

        try:
            entries = self.journal.read()

        except JournalError:
            return self._skip("journal_unavailable")

        recorded = any(
            not entry.dry_run
            and entry.result in {"success", "failed"}
            and entry.observed.get("transaction") == identity
            for entry in entries
        )

        if recorded:
            # Crash between durable logging and marker cleanup.
            self._clear_transaction()

            return self._skip(
                "recorded_transaction_resolved",
                {"transaction": identity},
            )

        decision = Decision(
            Action(pending.action),
            pending.target,
            "interrupted_action",
        )

        result = self._finish(
            decision,
            "failed",
            "interrupted_action_target_verified_healthy",
            {
                "transaction": identity,
                "recovered": True,
            },
        )

        if result.journaled:
            self._clear_transaction()
        else:
            self.halted = True

        return result

    def _startup(self, now):
        try:
            state = self.collector.collect_inventory(now)
            pending = self.transactions.read()

        except (ExternalServiceError, JournalError) as exc:
            return self._skip(f"startup_inventory_unavailable: {exc}")

        observed = {
            "active_nodes": sum(node.ready and node.container_running for node in state.nodes),
        }

        plan = plan_reconciliation(
            state.nodes,
            state.links,
            self.config,
        )

        if plan.blocked:
            return self._skip(
                f"reconciliation_blocked: {plan.reason}",
                observed,
            )

        if pending is not None:
            if pending.action == Action.RIGHTSIZE.value:
                identity = transaction_identity(pending)
                details = {
                    **observed,
                    "transaction": identity,
                    "intent": pending.intent,
                    "transaction_step": pending.step,
                }

                # No replay. Only remove a terminal marker after verifying that
                # the successful action was already durably journaled.
                if not self.config.dry_run and pending.step == "final_state_verified":
                    try:
                        recorded = any(
                            not entry.dry_run
                            and entry.action == Action.RIGHTSIZE.value
                            and entry.result == "success"
                            and entry.target == pending.target
                            and entry.observed.get("transaction") == identity
                            for entry in self.journal.read()
                        )
                    except JournalError:
                        return self._skip("journal_unavailable", details)

                    if recorded:
                        self._clear_transaction()
                        return self._skip(
                            (
                                "transaction_cleanup_failed"
                                if self.halted
                                else "recorded_transaction_resolved"
                            ),
                            details,
                        )

                return self._skip("unfinished_rightsize_transaction", details)

            if pending.target not in self.config.guards.stoppable_nodes:
                return self._skip(
                    "unauthorized_transaction_target",
                    observed,
                )

            if self.config.dry_run or self.recovery_executor is None:
                return self._skip(
                    "unfinished_transaction",
                    observed,
                )

            if pending.target not in plan.restore_nodes:
                return self._resolve_healthy_transaction(pending)

            target = pending.target

        elif plan.restore_nodes:
            target = plan.restore_nodes[0]

            if self.config.dry_run or self.recovery_executor is None:
                return self._skip(
                    "startup_recovery_required",
                    {
                        **observed,
                        "restore_nodes": list(plan.restore_nodes),
                    },
                )
        else:
            try:
                self.journal.read()

            except JournalError:
                return self._skip(
                    "journal_unavailable",
                    observed,
                )

            self.startup_checked = True

            return None

        decision = Decision(
            Action.RESTORE,
            target,
            "startup_recovery",
        )

        outcome = self.recovery_executor.execute(
            target,
            resume=pending is not None,
        )

        return self._finish_action(
            decision,
            outcome,
            {
                **observed,
                "recovery": True,
            },
        )

    def _evaluate_rightsizing(self, state, observed, now, started):
        if self.rightsizing_executor is None:
            return None

        try:
            plan, rejected = self.rightsizing_executor.propose(state)
            require_fresh_metrics(state, self.config, now + time.monotonic() - started)

        except (ExternalServiceError, JournalError) as exc:
            return self._skip(
                f"rightsizing_observations_unavailable: {exc}",
                observed,
            )

        observed["rightsizing_rejections"] = rejected

        if plan is None:
            return None

        decision = Decision(
            Action.RIGHTSIZE,
            plan.target,
            "sustained_cpu_underutilization",
        )

        details = {
            **observed,
            **plan.observed(),
        }

        if self.config.dry_run:
            return self._finish(
                decision,
                "skipped",
                "dry_run: sustained_cpu_underutilization",
                details,
            )

        outcome = self.rightsizing_executor.execute(plan)

        return self._finish_action(
            decision,
            outcome,
            details,
        )

    def _execute_node(self, decision, observed):
        if self.config.dry_run:
            return self._finish(decision, "skipped", f"dry_run: {decision.reason}", observed)

        executor = {
            Action.CONSOLIDATE: self.consolidation_executor,
            Action.RESTORE: self.restoration_executor,
        }.get(decision.action)
        if executor is None:
            return self._finish(decision, "skipped", "action_executor_not_available", observed)

        return self._finish_action(decision, executor.execute(decision.target), observed)

    def _fast_restoration(self, state, pressure, observed):
        candidate = restoration_candidate(state, pressure, self.config)
        if candidate is None:
            return None
        decision, guard = candidate
        observed.update(
            ready_nodes=sorted(pressure.utilization),
            stopped_nodes=sorted(n.name for n in state.nodes if not n.container_running),
            current_actual_utilization=pressure.mean,
            used_cpu=sum(pressure.utilization.values()) * self.config.node_cpu_capacity,
            restoration_threshold=self.config.rules.restore_node.utilization_above,
            pressure_signal="fast",
        )
        if not guard.allowed:
            return self._finish(decision, "skipped", guard.reason, observed)
        return self._execute_node(decision, observed)

    def cycle(self, now: float) -> CycleResult:
        started = time.monotonic()
        if self.halted:
            return self._skip("engine_halted_reconciliation_required")

        if not self.startup_checked:
            startup_result = self._startup(now)

            if startup_result is not None:
                return startup_result

        collection_error = None
        try:
            state, used_cpu = self.collector.collect(now)
        except ExternalServiceError as exc:
            # A replacement pod may not yet have metrics. Restoration only
            # requires fresh node pressure and verified current inventory.
            collection_error = str(exc)
            try:
                state = self.collector.collect_inventory(now + time.monotonic() - started)
            except ExternalServiceError:
                return self._skip(f"collection_failed: {collection_error}")
            used_cpu = None

        state = hydrate_safety_state(
            state,
            self.journal,
            self.transactions,
        )

        observed = {
            "active_nodes": sum(node.ready for node in state.nodes),
            "used_cpu": used_cpu,
        }

        if not state.journal_ok or state.degraded:
            return self._skip(
                "persistent_state_unavailable",
                observed,
            )

        if state.action_in_progress:
            return self._skip(
                "unfinished_transaction",
                observed,
            )

        pressure = None
        try:
            pressure = read_pressure(
                self.collector.prometheus,
                state,
                self.config,
                reference_time=now + time.monotonic() - started,
            )
        except ExternalServiceError as exc:
            observed["fast_pressure_unavailable"] = str(exc)
        if pressure is not None:
            observed.update(pressure.observed())
            restored = self._fast_restoration(state, pressure, observed)
            if restored is not None:
                return restored

        if collection_error is not None:
            return self._skip(f"collection_failed: {collection_error}", observed)

        evaluation = evaluate_state(
            self.collector.prometheus,
            state,
            used_cpu,
            self.config,
        )

        decision = evaluation.decision
        snapshot = evaluation.snapshot

        if snapshot is not None:
            active = len(snapshot.ready_nodes)
            capacity = active * self.config.node_cpu_capacity
            observed.update(
                requested_cpu=snapshot.requested_cpu,
                ready_nodes=sorted(snapshot.ready_nodes),
                stopped_nodes=sorted(snapshot.stopped_nodes),
                cpu_unschedulable=snapshot.cpu_unschedulable,
                current_request_utilization=snapshot.requested_cpu / capacity if capacity else None,
                current_actual_utilization=snapshot.used_cpu / capacity if capacity else None,
                projected_request_utilization=(
                    snapshot.requested_cpu / ((active - 1) * self.config.node_cpu_capacity)
                    if active > 1
                    else None
                ),
                projected_actual_utilization=(
                    snapshot.used_cpu / ((active - 1) * self.config.node_cpu_capacity)
                    if active > 1
                    else None
                ),
                consolidation_threshold=(
                    self.config.rules.consolidate_node.projected_utilization_below
                ),
                restoration_threshold=self.config.rules.restore_node.utilization_above,
                metric_timestamp=state.oldest_metric_timestamp,
            )

        try:
            require_fresh_metrics(state, self.config, now + time.monotonic() - started)
        except ExternalServiceError as exc:
            return self._skip(f"invalid_observations: {exc}", observed)

        if pressure is not None:
            try:
                require_pressure_freshness(pressure, self.config, now + time.monotonic() - started)
            except ExternalServiceError as exc:
                observed["fast_pressure_unavailable"] = str(exc)
                pressure = None

        # Do not restart workloads to reduce requests while CPU is saturated,
        # while a pod is CPU-unschedulable, or when the observations are invalid.
        rightsizing_available = (
            pressure is not None
            and rightsizing_safe(pressure, self.config)
            and snapshot is not None
            and bool(snapshot.ready_nodes)
            and not snapshot.cpu_unschedulable
            and snapshot.used_cpu / (len(snapshot.ready_nodes) * self.config.node_cpu_capacity)
            <= self.config.rules.restore_node.utilization_above
            and not decision.reason.startswith(("invalid_", "collection_failed"))
        )

        if not decision.actionable:
            if rightsizing_available:
                rightsizing = self._evaluate_rightsizing(state, observed, now, started)

                if rightsizing is not None:
                    return rightsizing

            return self._finish(
                decision,
                "skipped",
                decision.reason,
                observed,
            )

        if evaluation.guard is None or not evaluation.guard.allowed:
            reason = (
                evaluation.guard.reason if evaluation.guard is not None else "missing_guard_result"
            )

            # These blockers affect the node action rather than the entire
            # platform. Rightsizing still performs its own full validation.
            if (
                rightsizing_available
                and decision.action == Action.CONSOLIDATE
                and reason
                in {
                    "protected_node",
                    "critical_pod_on_candidate",
                    "protected_pod_on_candidate",
                    "node_action_cooldown",
                }
            ):
                observed["blocked_node_action"] = {
                    "action": decision.action.value,
                    "target": decision.target,
                    "reason": reason,
                }
                rightsizing = self._evaluate_rightsizing(state, observed, now, started)
                if rightsizing is not None:
                    return rightsizing

            return self._finish(decision, "skipped", reason, observed)

        if decision.action == Action.CONSOLIDATE:
            if pressure is None:
                return self._finish(decision, "skipped", "fast_pressure_unavailable", observed)
            try:
                require_consolidation_headroom(pressure, self.config)
            except ExternalServiceError as exc:
                return self._finish(decision, "skipped", str(exc), observed)

        return self._execute_node(decision, observed)
