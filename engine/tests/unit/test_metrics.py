"""Prometheus client contract tests."""

import pytest
import requests
import responses

from optimizer.metrics import PrometheusClient
from optimizer.models import (
    ExternalServiceError,
    InvalidMetricError,
)

METRIC = "green_node_cpu_utilization"
LABELS = {"node": "k3d-green-agent-2"}


def test_valid_instant(http_mock, prom_url, now, vector_response):
    http_mock.get(
        f"{prom_url}/api/v1/query",
        json=vector_response(METRIC, {**LABELS, "job": "monitoring"}, 0.25),
        match=[responses.matchers.query_param_matcher({"query": METRIC, "time": str(now)})],
    )

    result = PrometheusClient(prom_url).instant(METRIC, now=now)

    assert result[0].labels == LABELS
    assert result[0].samples[0].value == 0.25


@pytest.mark.parametrize(
    ("value", "age"),
    [
        ("NaN", 0),
        ("+Inf", 0),
        (-0.1, 0),
        (1.1, 0),
        (0.25, 61),
        (0.25, -1),
    ],
)
def test_invalid_samples(http_mock, prom_url, now, vector_response, value, age):
    http_mock.get(
        f"{prom_url}/api/v1/query",
        json=vector_response(METRIC, LABELS, value, now - age),
    )

    with pytest.raises(InvalidMetricError):
        PrometheusClient(prom_url).instant(METRIC, now=now)


def test_missing_required_metric(http_mock, prom_url, now):
    http_mock.get(
        f"{prom_url}/api/v1/query",
        json={
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [],
            },
        },
    )

    with pytest.raises(InvalidMetricError, match="Missing"):
        PrometheusClient(prom_url).instant(METRIC, now=now)


def test_optional_rapl_metric(http_mock, prom_url, now):
    http_mock.get(
        f"{prom_url}/api/v1/query",
        json={
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [],
            },
        },
    )

    result = PrometheusClient(prom_url).instant(
        "green_host_rapl_watts",
        required=False,
        now=now,
    )

    assert result == []


def test_duplicate_series(http_mock, prom_url, now, vector_response):
    payload = vector_response(METRIC, LABELS, 0.25)
    payload["data"]["result"] *= 2

    http_mock.get(
        f"{prom_url}/api/v1/query",
        json=payload,
    )

    with pytest.raises(InvalidMetricError, match="Duplicate"):
        PrometheusClient(prom_url).instant(METRIC, now=now)


def test_missing_label(http_mock, prom_url, now, vector_response):
    http_mock.get(
        f"{prom_url}/api/v1/query",
        json=vector_response(METRIC, {}, 0.25),
    )

    with pytest.raises(InvalidMetricError):
        PrometheusClient(prom_url).instant(METRIC, now=now)


def test_prometheus_timeout(http_mock, prom_url, now):
    http_mock.get(
        f"{prom_url}/api/v1/query",
        body=requests.Timeout("Prometheus unavailable"),
    )

    with pytest.raises(ExternalServiceError):
        PrometheusClient(prom_url).instant(METRIC, now=now)


def test_range_query(http_mock, prom_url, now):
    start = now - 120

    http_mock.get(
        f"{prom_url}/api/v1/query_range",
        json={
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [
                    {
                        "metric": LABELS,
                        "values": [[timestamp, "0.25"] for timestamp in range(start, now + 1, 15)],
                    }
                ],
            },
        },
        match=[
            responses.matchers.query_param_matcher(
                {
                    "query": METRIC,
                    "start": str(start),
                    "end": str(now),
                    "step": "15",
                }
            )
        ],
    )

    result = PrometheusClient(prom_url).history(METRIC, start, now)

    assert len(result[0].samples) == 9
    assert result[0].samples[-1].timestamp == now
