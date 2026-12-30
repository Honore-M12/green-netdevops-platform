"""Regression tests for the placement defect observed during scenario D."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from kubernetes.client.exceptions import ApiException

from optimizer.actions.redistribution import ApiRedistributor
from optimizer.actions.workloads import WorkloadOperations
from optimizer.config import PROJECT_ROOT, load_rules

A0 = "k3d-green-agent-0"
A1 = "k3d-green-agent-1"
A2 = "k3d-green-agent-2"
S0 = "k3d-green-server-0"


def meta(name, uid, owner=None, labels=None):
    return NS(
        name=name,
        uid=uid,
        labels=labels or {},
        annotations={},
        owner_references=[owner] if owner else [],
        deletion_timestamp=None,
        resource_version="42",
        generation=1,
    )


def owner(kind, name, uid):
    return NS(kind=kind, name=name, uid=uid, controller=True)


def pod(name, node):
    return NS(
        metadata=meta(name, name, owner("ReplicaSet", "api-rs", "rs"), {"app": "api"}),
        spec=NS(node_name=node),
        status=NS(phase="Running", conditions=[NS(type="Ready", status="True")]),
    )


@pytest.fixture
def lab():
    config = load_rules(PROJECT_ROOT / "engine/config/rules.yaml").model_copy(
        update={"dry_run": False}
    )
    core, apps, hpa, policy = Mock(), Mock(), Mock(), Mock()
    core.list_node.return_value = NS(
        items=[
            NS(
                metadata=meta(n, n),
                spec=NS(unschedulable=False),
                status=NS(conditions=[NS(type="Ready", status="True")]),
            )
            for n in (A0, A1, S0)
        ]
    )
    deployment = NS(
        metadata=meta("api", "deployment"),
        spec=NS(replicas=3, paused=False, template=NS(metadata=meta("template", "template"))),
        status=NS(
            observed_generation=1,
            replicas=3,
            ready_replicas=3,
            updated_replicas=3,
            available_replicas=3,
        ),
    )
    apps.read_namespaced_deployment.return_value = deployment
    apps.list_namespaced_replica_set.return_value = NS(
        items=[NS(metadata=meta("api-rs", "rs", owner("Deployment", "api", "deployment")))]
    )
    hpa.list_namespaced_horizontal_pod_autoscaler.return_value = NS(items=[])
    old = [pod("api-a", A0), pod("api-b", A0), pod("api-c", S0)]
    new = [pod("api-d", A1), old[1], old[2]]
    core.list_namespaced_pod.return_value = NS(items=old)
    core.read_namespaced_pod.return_value = old[0]
    core.create_namespaced_pod_eviction.side_effect = lambda **_: setattr(
        core.list_namespaced_pod, "return_value", NS(items=new)
    )
    pdb = NS(
        metadata=meta("api", "pdb"),
        spec=NS(selector=NS(match_labels={"app": "api"}, match_expressions=[])),
        status=NS(observed_generation=1, disruptions_allowed=1),
    )
    policy.read_namespaced_pod_disruption_budget.return_value = pdb
    w = WorkloadOperations(core, apps, hpa, config, poll_interval=0)
    return NS(
        run=ApiRedistributor(w, policy),
        w=w,
        core=core,
        apps=apps,
        hpa=hpa,
        pdb=pdb,
        deployment=deployment,
        old=old,
        new=new,
    )


def test_one_eviction_uses_restored_capacity(lab):
    result = lab.run(A1)
    assert result["status"] == "verified"
    assert result["eviction_accepted"] is True
    assert result["before"] == {"api-a": A0, "api-b": A0, "api-c": S0}
    assert result["after"] == {"api-d": A1, "api-b": A0, "api-c": S0}
    call = lab.core.create_namespaced_pod_eviction.call_args
    assert call.kwargs["name"] == "api-a"
    assert call.kwargs["body"].delete_options.preconditions.uid == "api-a"
    assert call.kwargs["body"].delete_options.preconditions.resource_version == "42"
    lab.core.create_namespaced_pod_eviction.assert_called_once()
    lab.apps.patch_namespaced_deployment.assert_not_called()
    lab.core.delete_namespaced_pod.assert_not_called()


@pytest.mark.parametrize(
    "case, reason",
    [
        ("pdb", "pdb_disruption_not_allowed"),
        ("unready", "api_replicas_not_stable"),
        ("critical", "api_replicas_not_stable"),
        ("hpa", "deployment_not_eligible"),
        ("already_spread", "restored_node_already_serves_api"),
        ("target_not_ready", "node_not_ready_or_schedulable"),
        ("changed_uid", "api_eviction_candidate_changed"),
        ("dry_run", "redistribution_not_authorized"),
    ],
)
def test_unsafe_or_unnecessary_eviction_skipped(lab, case, reason):
    if case == "pdb":
        lab.pdb.status.disruptions_allowed = 0
    elif case == "unready":
        lab.old[0].status.conditions[0].status = "False"
    elif case == "critical":
        lab.old[0].metadata.labels["green/critical"] = "true"
    elif case == "hpa":
        lab.hpa.list_namespaced_horizontal_pod_autoscaler.return_value = NS(
            items=[NS(spec=NS(scale_target_ref=NS(kind="Deployment", name="api")))]
        )
    elif case == "already_spread":
        lab.old[0].spec.node_name = A1
    elif case == "target_not_ready":
        lab.core.list_node.return_value.items[1].spec.unschedulable = True
    elif case == "changed_uid":
        lab.core.read_namespaced_pod.return_value = pod("api-changed", A0)
    elif case == "dry_run":
        lab.w.config = lab.w.config.model_copy(update={"dry_run": True})
    assert lab.run(A1)["reason"] == reason
    lab.core.create_namespaced_pod_eviction.assert_not_called()


@pytest.mark.parametrize("status", [409, 429, 500])
def test_eviction_never_retried(lab, status):
    lab.core.create_namespaced_pod_eviction.side_effect = ApiException(status=status)
    result = lab.run(A1)
    assert result["status"] == ("unconfirmed" if status == 500 else "skipped")
    lab.core.create_namespaced_pod_eviction.assert_called_once()


def test_replacement_on_same_node_does_not_count_as_success(lab):
    lab.new[0].spec.node_name = A0
    result = lab.run(A1)
    assert result["status"] == "not_improved"
    assert result["eviction_accepted"]
    lab.core.create_namespaced_pod_eviction.assert_called_once()


def test_replacement_timeout_never_triggers_second_eviction(lab, monkeypatch):
    lab.core.create_namespaced_pod_eviction.side_effect = None
    # Advance the clock across the bounded waiting period.
    ticks = iter([0, 1, 46])
    monkeypatch.setattr("optimizer.actions.redistribution.time.monotonic", lambda: next(ticks, 46))
    result = lab.run(A1)
    assert result["status"] == "unconfirmed"
    assert result["reason"] == "replacement_timeout"
    lab.core.create_namespaced_pod_eviction.assert_called_once()
