"""Read-only evaluation of node optimization candidates."""

from dataclasses import dataclass

from optimizer.collector import build_snapshot
from optimizer.decisions import Action, Decision
from optimizer.detectors import detect
from optimizer.guards import GuardResult, evaluate_guards
from optimizer.history import reconstruct_history
from optimizer.models import ClusterSnapshot, ExternalServiceError, SafetyState


@dataclass(frozen=True, slots=True)
class Evaluation:
    decision: Decision
    guard: GuardResult | None
    snapshot: ClusterSnapshot | None = None


def evaluate_state(
    prometheus,
    state: SafetyState,
    used_cpu: float,
    config,
) -> Evaluation:
    """Evaluate current state without performing any mutation."""

    try:
        snapshot = build_snapshot(state, used_cpu, config)

        history = []

        if not snapshot.cpu_unschedulable:
            active = len(snapshot.ready_nodes)

            if active == 0:
                raise ExternalServiceError("No active nodes")

            current = snapshot.requested_cpu / (active * config.node_cpu_capacity)

            actual = snapshot.used_cpu / (active * config.node_cpu_capacity)

            if max(current, actual) > config.rules.restore_node.utilization_above:
                duration = config.rules.restore_node.for_s

            elif active > config.guards.min_active_nodes:
                duration = config.rules.consolidate_node.for_s

            else:
                duration = None

            if duration is not None:
                history = reconstruct_history(
                    prometheus,
                    state,
                    config,
                    duration,
                )

        decision = detect(snapshot, history, config)

    except ExternalServiceError as exc:
        return Evaluation(
            Decision(
                Action.NONE,
                None,
                f"invalid_observations: {exc}",
            ),
            None,
        )

    if not decision.actionable:
        return Evaluation(decision, None, snapshot)

    guard = evaluate_guards(decision, state, config)

    return Evaluation(decision, guard, snapshot)


def evaluate_platform(
    collector,
    now,
    config,
) -> Evaluation:
    """Collect current observations and evaluate node rules."""

    try:
        state, used_cpu = collector.collect(now)

    except ExternalServiceError as exc:
        return Evaluation(
            Decision(
                Action.NONE,
                None,
                f"collection_failed: {exc}",
            ),
            None,
        )

    return evaluate_state(
        collector.prometheus,
        state,
        used_cpu,
        config,
    )
