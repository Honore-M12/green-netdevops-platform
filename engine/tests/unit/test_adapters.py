"""Inventory adapter and source freshness tests."""

import json
import subprocess
from types import SimpleNamespace as NS

import pytest
from kubernetes import client

from optimizer.actions.docker_state import DockerStateClient
from optimizer.actions.kubernetes import (
    normalize_pod,
    pod_cpu_request,
)
from optimizer.detectors import KNOWN_NODES
from optimizer.metrics import PrometheusClient
from optimizer.models import (
    ExternalServiceError,
    InvalidMetricError,
)


def test_effective_cpu_request():
    def container(name, cpu):
        return client.V1Container(
            name=name,
            resources=client.V1ResourceRequirements(requests={"cpu": cpu}),
        )

    pod = client.V1Pod(
        spec=client.V1PodSpec(
            containers=[
                container("app", "500m"),
                container("sidecar", "100m"),
            ],
            init_containers=[
                container("init", "800m"),
            ],
            overhead={"cpu": "50m"},
        )
    )

    assert pod_cpu_request(pod) == pytest.approx(0.85)


def test_cpu_unschedulable_pod():
    pod = client.V1Pod(
        metadata=client.V1ObjectMeta(
            name="web",
            namespace="default",
        ),
        spec=client.V1PodSpec(containers=[client.V1Container(name="web")]),
        status=client.V1PodStatus(
            phase="Pending",
            conditions=[
                client.V1PodCondition(
                    type="PodScheduled",
                    status="False",
                    reason="Unschedulable",
                    message="0/2 nodes are available: Insufficient cpu.",
                )
            ],
        ),
    )

    assert normalize_pod(pod).cpu_unschedulable


def test_docker_inventory(monkeypatch):
    payload = [
        {
            "Name": f"/{node}",
            "State": {"Running": not node.endswith("agent-2")},
        }
        for node in KNOWN_NODES
    ]

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: NS(stdout=json.dumps(payload)),
    )

    states = DockerStateClient().inspect_nodes()

    assert len(states) == 4
    assert not states["k3d-green-agent-2"].running


def test_docker_unavailable(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired("docker", 5)

    monkeypatch.setattr(subprocess, "run", fail)

    with pytest.raises(ExternalServiceError):
        DockerStateClient().inspect_nodes()


@pytest.mark.parametrize(
    ("age", "valid"),
    [(60, True), (61, False)],
)
def test_source_timestamp(http_mock, prom_url, now, vector_response, age, valid):
    metric = "green_node_active"

    http_mock.get(
        f"{prom_url}/api/v1/query",
        json=vector_response(
            metric,
            {"node": "k3d-green-agent-2"},
            now - age,
            timestamp=now,
        ),
    )

    prometheus = PrometheusClient(prom_url)

    if valid:
        assert prometheus.source_timestamps(metric, now=now)
    else:
        with pytest.raises(InvalidMetricError):
            prometheus.source_timestamps(metric, now=now)
