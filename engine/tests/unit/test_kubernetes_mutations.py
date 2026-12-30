"""Tests for Kubernetes mutations and eviction safety."""

from unittest.mock import Mock

import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from optimizer.actions.kubernetes_mutations import KubernetesMutations
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.models import ExternalServiceError

TARGET = "k3d-green-agent-2"
OTHER = "k3d-green-agent-1"


def make_pod(
    name="web-old",
    *,
    node=TARGET,
    namespace="default",
    kind="ReplicaSet",
    owner_uid="rs-001",
    ready=True,
    critical=False,
):
    owners = (
        [
            client.V1OwnerReference(
                api_version="apps/v1",
                kind=kind,
                name="web",
                uid=owner_uid,
                controller=True,
            )
        ]
        if kind is not None
        else []
    )

    return client.V1Pod(
        metadata=client.V1ObjectMeta(
            name=name,
            namespace=namespace,
            uid=f"uid-{name}",
            resource_version="100",
            labels={"green/critical": str(critical).lower()},
            owner_references=owners,
        ),
        spec=client.V1PodSpec(
            node_name=node,
            containers=[
                client.V1Container(
                    name="web",
                    image="nginx",
                )
            ],
        ),
        status=client.V1PodStatus(
            phase="Running",
            conditions=[
                client.V1PodCondition(
                    type="Ready",
                    status="True" if ready else "False",
                )
            ],
        ),
    )


@pytest.fixture
def config():
    return load_rules(PROJECT_ROOT / "engine/config/rules.yaml")


@pytest.fixture
def platform(config):
    api = Mock()

    node = client.V1Node(
        metadata=client.V1ObjectMeta(
            name=TARGET,
            labels={},
        ),
        spec=client.V1NodeSpec(unschedulable=True),
        status=client.V1NodeStatus(
            conditions=[
                client.V1NodeCondition(
                    type="Ready",
                    status="True",
                )
            ]
        ),
    )

    api.read_node.return_value = node

    api.list_pod_for_all_namespaces.return_value = client.V1PodList(items=[])

    operations = KubernetesMutations(
        api,
        config,
        dry_run=False,
        poll_interval=0,
    )

    return operations, api, node


def test_cordon(platform):
    operations, api, _ = platform

    operations.cordon(TARGET)

    api.patch_node.assert_called_once_with(
        TARGET,
        {"spec": {"unschedulable": True}},
        _request_timeout=5,
    )


def test_uncordon(platform):
    operations, api, _ = platform

    operations.uncordon(TARGET)

    api.patch_node.assert_called_once_with(
        TARGET,
        {"spec": {"unschedulable": False}},
        _request_timeout=5,
    )


def test_uncordon_not_ready(platform):
    operations, api, node = platform

    node.status.conditions[0].status = "False"

    with pytest.raises(ExternalServiceError):
        operations.uncordon(TARGET)

    api.patch_node.assert_not_called()


@pytest.mark.parametrize(
    "name",
    [
        "k3d-green-server-0",
        "k3d-green-agent-0",
        "unknown",
    ],
)
def test_unauthorized_node(platform, name):
    operations, api, _ = platform

    with pytest.raises(ExternalServiceError):
        operations.cordon(name)

    api.patch_node.assert_not_called()


def test_protected_label(platform):
    operations, api, node = platform

    node.metadata.labels["green/protected"] = "true"

    with pytest.raises(ExternalServiceError):
        operations.cordon(TARGET)

    api.patch_node.assert_not_called()


def test_dry_run_blocks_mutation(platform):
    operations, api, _ = platform

    operations.dry_run = True

    with pytest.raises(ExternalServiceError):
        operations.cordon(TARGET)

    with pytest.raises(ExternalServiceError):
        operations.drain(TARGET)

    api.patch_node.assert_not_called()
    api.create_namespaced_pod_eviction.assert_not_called()


def test_drain_requires_cordon(platform):
    operations, api, node = platform

    node.spec.unschedulable = False

    with pytest.raises(ExternalServiceError):
        operations.drain(TARGET)

    api.create_namespaced_pod_eviction.assert_not_called()


@pytest.mark.parametrize(
    "options",
    [
        {"critical": True},
        {"namespace": "monitoring"},
        {"namespace": "kube-system"},
        {"kind": None},
        {"kind": "Job"},
        {"ready": False},
    ],
)
def test_unsafe_pods_block_drain(platform, options):
    operations, api, _ = platform

    api.list_pod_for_all_namespaces.return_value = client.V1PodList(items=[make_pod(**options)])

    with pytest.raises(ExternalServiceError):
        operations.drain(TARGET)

    api.create_namespaced_pod_eviction.assert_not_called()


def test_daemonset_is_not_evicted(platform):
    operations, api, _ = platform

    api.list_pod_for_all_namespaces.return_value = client.V1PodList(
        items=[
            make_pod(
                kind="DaemonSet",
                namespace="kube-system",
            )
        ]
    )

    operations.drain(TARGET)

    api.create_namespaced_pod_eviction.assert_not_called()

    assert operations.verify_evacuated_workloads(TARGET)


def test_successful_eviction(platform):
    operations, api, _ = platform

    original = make_pod()

    replacement = make_pod(
        "web-new",
        node=OTHER,
    )

    api.list_pod_for_all_namespaces.side_effect = [
        client.V1PodList(items=[original]),
        client.V1PodList(items=[replacement]),
        client.V1PodList(items=[replacement]),
    ]

    operations.drain(TARGET)

    assert operations.verify_evacuated_workloads(TARGET)

    call = api.create_namespaced_pod_eviction.call_args

    assert call.kwargs["name"] == original.metadata.name

    preconditions = call.kwargs["body"].delete_options.preconditions

    assert preconditions.uid == original.metadata.uid
    assert preconditions.resource_version == "100"


def test_pdb_respected(platform):
    operations, api, _ = platform

    original = make_pod()

    replacement = make_pod(
        "web-new",
        node=OTHER,
    )

    api.create_namespaced_pod_eviction.side_effect = [
        ApiException(status=429),
        None,
    ]

    api.list_pod_for_all_namespaces.side_effect = [
        client.V1PodList(items=[original]),
        client.V1PodList(items=[replacement]),
    ]

    operations.drain(TARGET)

    assert api.create_namespaced_pod_eviction.call_count == 2
    api.delete_namespaced_pod.assert_not_called()


def test_eviction_api_failure(platform):
    operations, api, _ = platform

    api.list_pod_for_all_namespaces.return_value = client.V1PodList(items=[make_pod()])

    api.create_namespaced_pod_eviction.side_effect = ApiException(status=500)

    with pytest.raises(ExternalServiceError):
        operations.drain(TARGET)


@pytest.mark.parametrize(
    "replacement_options",
    [
        {"ready": False},
        {"owner_uid": "different-controller"},
        {"node": TARGET},
    ],
)
def test_invalid_replacement(platform, replacement_options):
    operations, _, _ = platform

    original = make_pod()

    _, snapshot = operations._snapshot(TARGET, [original])

    options = {"node": OTHER}
    options.update(replacement_options)

    replacement = make_pod("web-new", **options)

    assert not operations._evacuation_confirmed(TARGET, snapshot, [replacement])


def test_protected_pod_displacement(platform):
    operations, _, _ = platform

    protected = make_pod(
        "protected",
        node=OTHER,
        critical=True,
    )

    _, snapshot = operations._snapshot(TARGET, [make_pod(), protected])

    with pytest.raises(ExternalServiceError):
        operations._evacuation_confirmed(
            TARGET,
            snapshot,
            [make_pod("web-new", node=OTHER)],
        )


def test_missing_drain_snapshot(platform):
    operations, _, _ = platform

    assert not operations.verify_evacuated_workloads(TARGET)


def test_critical_daemonset_appearing_after_drain_blocks_verification(platform):
    operations, api, _ = platform
    operations.drain(TARGET)
    api.list_pod_for_all_namespaces.return_value = client.V1PodList(
        items=[make_pod("critical-agent", kind="DaemonSet", critical=True)]
    )
    assert not operations.verify_evacuated_workloads(TARGET)


def test_protection_label_added_after_drain_blocks_verification(platform):
    operations, _, node = platform
    operations.drain(TARGET)
    node.metadata.labels["green/protected"] = "true"

    with pytest.raises(ExternalServiceError, match="Protected node"):
        operations.verify_evacuated_workloads(TARGET)


def test_pressure_blocks_eviction_before_node_stop(platform):
    operations, api, _ = platform
    api.list_pod_for_all_namespaces.return_value = client.V1PodList(items=[make_pod()])

    def rising_pressure():
        raise ExternalServiceError("Fast CPU pressure prevents consolidation")

    with pytest.raises(ExternalServiceError, match="Fast CPU pressure"):
        operations.drain(TARGET, check_pressure=rising_pressure)
    api.create_namespaced_pod_eviction.assert_not_called()
