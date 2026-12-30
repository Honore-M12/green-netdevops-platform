"""Workload rightsizing planning and patch tests."""

from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from optimizer.actions.workloads import WorkloadOperations
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.models import ExternalServiceError
from optimizer.rightsizing import (
    RightsizeCandidate,
    RightsizingReport,
)

NOW = 1_800_000_000


def resource_spec():
    return NS(
        containers=[
            NS(
                name="web",
                resources=NS(
                    requests={
                        "cpu": "500m",
                        "memory": "128Mi",
                    },
                    limits={
                        "cpu": "1",
                        "memory": "256Mi",
                    },
                ),
            )
        ],
        init_containers=[],
        ephemeral_containers=[],
        overhead=None,
        resources=None,
    )


def metadata(name, uid, owners=()):
    return NS(
        name=name,
        uid=uid,
        labels={},
        owner_references=list(owners),
        resource_version="100",
        generation=1,
        creation_timestamp=datetime.fromtimestamp(NOW - 900, UTC),
        deletion_timestamp=None,
    )


def owner(kind, name, uid):
    return NS(
        kind=kind,
        name=name,
        uid=uid,
        controller=True,
    )


@pytest.fixture
def platform():
    config = load_rules(PROJECT_ROOT / "engine/config/rules.yaml").model_copy(
        update={"dry_run": False}
    )

    core = Mock()
    apps = Mock()
    autoscaling = Mock()

    workload = NS(
        metadata=metadata("web", "dep-001"),
        spec=NS(
            replicas=2,
            paused=False,
            strategy=NS(type="RollingUpdate"),
            template=NS(
                metadata=metadata("web-template", "template-001"),
                spec=resource_spec(),
            ),
        ),
        status=NS(
            observed_generation=1,
            replicas=2,
            ready_replicas=2,
            updated_replicas=2,
            available_replicas=2,
        ),
    )

    replica_set = NS(
        metadata=metadata(
            "web-rs",
            "rs-001",
            [owner("Deployment", "web", "dep-001")],
        ),
    )

    pods = []

    for index in (1, 2):
        spec = resource_spec()
        spec.node_name = "k3d-green-agent-1"

        pods.append(
            NS(
                metadata=metadata(
                    f"web-{index}",
                    f"pod-{index}",
                    [owner("ReplicaSet", "web-rs", "rs-001")],
                ),
                spec=spec,
                status=NS(
                    phase="Running",
                    conditions=[NS(type="Ready", status="True")],
                ),
            )
        )

    core.list_namespaced_pod.return_value = NS(items=pods)

    apps.list_namespaced_replica_set.return_value = NS(items=[replica_set])

    apps.read_namespaced_deployment.return_value = workload

    autoscaling.list_namespaced_horizontal_pod_autoscaler.return_value = NS(items=[])

    operations = WorkloadOperations(
        core,
        apps,
        autoscaling,
        config,
        poll_interval=0,
    )

    candidates = tuple(
        RightsizeCandidate(
            namespace="default",
            pod=f"web-{index}",
            node="k3d-green-agent-1",
            current_request_m=500,
            new_request_m=value,
            p95_cpu_cores=value / 1500,
            max_usage_ratio=0.2,
        )
        for index, value in [(1, 100), (2, 150)]
    )

    report = RightsizingReport(
        candidates,
        {},
    )

    return operations, workload, pods, report


def test_workload_uses_largest_replica_request(platform):
    operations, _, _, report = platform

    plan, _ = operations.select(report, NOW, {})

    assert plan is not None
    assert plan.target == "default/deployment/web"
    assert plan.new_request_m == 150
    assert plan.saved_cpu_m == 700
    assert plan.replicas == 2


def test_workload_requires_all_replicas(platform):
    operations, _, _, report = platform

    report = RightsizingReport(
        report.candidates[:1],
        {},
    )

    plan, rejected = operations.select(report, NOW, {})

    assert plan is None
    assert "replica_not_eligible" in rejected["default/deployment/web"]


def test_hpa_blocks_rightsizing(platform):
    operations, _, _, report = platform

    operations.autoscaling.list_namespaced_horizontal_pod_autoscaler.return_value = NS(
        items=[
            NS(
                spec=NS(
                    scale_target_ref=NS(
                        kind="Deployment",
                        name="web",
                    )
                )
            )
        ]
    )

    plan, rejected = operations.select(report, NOW, {})

    assert plan is None
    assert rejected["default/deployment/web"] == "hpa_controls_workload"


def test_workload_cooldown_survives_pod_replacement(platform):
    operations, _, _, report = platform

    plan, rejected = operations.select(
        report,
        NOW,
        {
            "default/deployment/web": NOW - 599,
        },
    )

    assert plan is None

    assert rejected["default/deployment/web"] == "workload_rightsize_cooldown"


@pytest.mark.parametrize(
    "fault",
    ["critical", "multi_container", "new_pod", "not_ready"],
)
def test_unsafe_replica_blocks_workload(platform, fault):
    operations, _, pods, report = platform

    if fault == "critical":
        pods[0].metadata.labels["green/critical"] = "true"
    elif fault == "multi_container":
        pods[0].spec.containers.append(deepcopy(pods[0].spec.containers[0]))
    elif fault == "new_pod":
        pods[0].metadata.creation_timestamp = datetime.fromtimestamp(NOW - 100, UTC)
    else:
        pods[0].status.conditions[0].status = "False"

    plan, _ = operations.select(report, NOW, {})

    assert plan is None


def test_patch_only_changes_cpu_request(platform):
    operations, workload, pods, report = platform

    plan, _ = operations.select(report, NOW, {})

    def apply_patch(*args, **kwargs):
        workload.metadata.generation = 2
        workload.status.observed_generation = 2

        resource = workload.spec.template.spec.containers[0].resources

        resource.requests["cpu"] = "150m"

        for pod in pods:
            pod.spec.containers[0].resources.requests["cpu"] = "150m"

        return workload

    from kubernetes.client import ApiClient, AppsV1Api

    with ApiClient() as api_client:
        api_client.call_api = Mock(side_effect=apply_patch)

        operations.apps.patch_namespaced_deployment = Mock(
            wraps=AppsV1Api(api_client).patch_namespaced_deployment
        )

        operations.patch_and_verify(plan)
        api_client.call_api.assert_called_once()

    call = operations.apps.patch_namespaced_deployment.call_args

    patch = call.args[2]

    mutations = [item for item in patch if item["op"] != "test"]

    assert mutations == [
        {
            "op": "replace",
            "path": "/spec/template/spec/containers/0/resources/requests/cpu",
            "value": "150m",
        }
    ]

    assert any(
        item["op"] == "test"
        and item["path"] == "/metadata/resourceVersion"
        and item["value"] == "100"
        for item in patch
    )

    resources = workload.spec.template.spec.containers[0].resources

    assert resources.limits["cpu"] == "1"
    assert resources.requests["memory"] == "128Mi"


def test_dry_run_blocks_workload_patch(platform):
    operations, _, _, report = platform

    plan, _ = operations.select(report, NOW, {})

    operations.config = operations.config.model_copy(update={"dry_run": True})

    with pytest.raises(ExternalServiceError):
        operations.patch_and_verify(plan)

    operations.apps.patch_namespaced_deployment.assert_not_called()


def test_statefulset_rightsizing_rollout(platform):
    operations, workload, pods, report = platform

    workload.spec.update_strategy = NS(type="RollingUpdate", rolling_update=NS(partition=0))
    workload.status.current_revision = "web-revision-1"
    workload.status.update_revision = "web-revision-1"
    for pod in pods:
        pod.metadata.owner_references = [
            owner("StatefulSet", workload.metadata.name, workload.metadata.uid)
        ]
    operations.apps.list_namespaced_replica_set.return_value = NS(items=[])
    operations.apps.read_namespaced_stateful_set.return_value = workload

    plan, _ = operations.select(report, NOW, {})
    assert plan is not None
    assert plan.kind == "StatefulSet"
    assert plan.new_request_m == 150

    def apply_patch(*args, **kwargs):
        workload.metadata.generation = 2
        workload.status.observed_generation = 2
        workload.status.current_revision = workload.status.update_revision = "web-revision-2"
        workload.spec.template.spec.containers[0].resources.requests["cpu"] = "150m"
        for pod in pods:
            pod.spec.containers[0].resources.requests["cpu"] = "150m"
        return workload

    operations.apps.patch_namespaced_stateful_set.side_effect = apply_patch
    operations.patch_and_verify(plan)
    operations.apps.patch_namespaced_stateful_set.assert_called_once()
    operations.apps.patch_namespaced_deployment.assert_not_called()
    assert workload.spec.template.spec.containers[0].resources.limits["cpu"] == "1"
