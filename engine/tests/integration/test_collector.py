"""Collect contractual HTTP metrics together with normalized platform state."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import responses

from optimizer.actions.docker_state import ContainerState
from optimizer.actions.network import NetworkClient
from optimizer.collector import PlatformCollector, build_snapshot
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.metrics import PrometheusClient
from optimizer.models import InvalidMetricError, PodState

TARGET = "k3d-green-agent-2"


def vector(rows, now):
    return {
        "status": "success",
        "data": {
            "resultType": "vector",
            "result": [{"metric": labels, "value": [now, str(value)]} for labels, value in rows],
        },
    }


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        (None, None),
        ("missing_usage", "Missing application metrics"),
        ("request_mismatch", "Inconsistent CPU request"),
        ("stale", "Stale source sample"),
        ("ready_mismatch", "Inconsistent Ready state"),
    ],
)
def test_platform_collection(
    http_mock,
    prom_url,
    network_url,
    network_links,
    now,
    fault,
    reason,
):
    config = load_rules(PROJECT_ROOT / "engine/config/rules.yaml")
    nodes = [link["node"] for link in network_links]
    kube = Mock()
    kube.list_nodes.return_value = [
        NS(
            metadata=NS(
                name=node,
                labels={"green/protected": "true"} if index < 2 else {},
            ),
            spec=NS(unschedulable=False),
            status=NS(conditions=[NS(type="Ready", status="True")]),
        )
        for index, node in enumerate(nodes)
    ]
    kube.list_pods.return_value = (PodState("default", "web-1", TARGET, "ReplicaSet", 0.5),)
    docker = Mock()
    docker.inspect_nodes.return_value = {
        node: ContainerState(name=node, running=True) for node in nodes
    }

    http_mock.get(f"{network_url}/health", json={"status": "ok"})
    http_mock.get(f"{network_url}/links", json={"links": network_links})

    pod_labels = {"namespace": "default", "pod": "web-1", "node": TARGET}
    rows = {
        "green_node_active": [
            ({"node": node}, 0 if fault == "ready_mismatch" and node == TARGET else 1)
            for node in nodes
        ],
        "green_node_cpu_utilization": [({"node": node}, 0.2) for node in nodes],
        "green_pod_cpu_usage_cores": ([] if fault == "missing_usage" else [(pod_labels, 0.08)]),
        "green_pod_cpu_request_cores": [(pod_labels, 0.6 if fault == "request_mismatch" else 0.5)],
    }

    for metric, samples in rows.items():
        source_time = now - (61 if fault == "stale" else 15)
        for query, payload in (
            (metric, vector(samples, now)),
            (
                f"timestamp({metric})",
                vector([(labels, source_time) for labels, _ in samples], now),
            ),
        ):
            http_mock.get(
                f"{prom_url}/api/v1/query",
                json=payload,
                match=[responses.matchers.query_param_matcher({"query": query, "time": str(now)})],
            )

    collector = PlatformCollector(
        PrometheusClient(prom_url),
        kube,
        docker,
        NetworkClient(network_url, dry_run=True),
        config,
    )

    if reason is not None:
        # A fail-closed collection may stop before issuing later queries.
        http_mock.assert_all_requests_are_fired = False
        with pytest.raises(InvalidMetricError, match=reason):
            collector.collect(now)
        return

    state, used_cpu = collector.collect(now)
    snapshot = build_snapshot(state, used_cpu, config)

    assert state.metrics_valid
    assert state.oldest_metric_timestamp == now - 15
    assert len(snapshot.ready_nodes) == 4
    assert snapshot.requested_cpu == 0.5
    assert snapshot.used_cpu == pytest.approx(0.8)
    assert not snapshot.cpu_unschedulable
    assert all(call.request.method == "GET" for call in http_mock.calls)
