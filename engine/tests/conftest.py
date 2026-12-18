"""Contract-compatible HTTP fixtures."""

import pytest
import responses

NOW = 1_800_000_000

PROM_URL = "http://localhost:9090"
NETWORK_URL = "http://127.0.0.1:8080"


@pytest.fixture
def http_mock():
    with responses.RequestsMock() as mock:
        yield mock


@pytest.fixture
def now():
    return NOW


@pytest.fixture
def prom_url():
    return PROM_URL


@pytest.fixture
def network_url():
    return NETWORK_URL


@pytest.fixture
def vector_response():
    def build(metric, labels, value, timestamp=NOW):
        return {
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [
                    {
                        "metric": {
                            "__name__": metric,
                            **labels,
                        },
                        "value": [timestamp, str(value)],
                    }
                ],
            },
        }

    return build


@pytest.fixture
def network_links():
    return [
        {
            "link_id": "LINK-S0",
            "node": "k3d-green-server-0",
            "router": "r1",
            "interface": "eth1",
            "status": "up",
        },
        {
            "link_id": "LINK-A0",
            "node": "k3d-green-agent-0",
            "router": "r1",
            "interface": "eth2",
            "status": "up",
        },
        {
            "link_id": "LINK-A1",
            "node": "k3d-green-agent-1",
            "router": "r2",
            "interface": "eth1",
            "status": "up",
        },
        {
            "link_id": "LINK-A2",
            "node": "k3d-green-agent-2",
            "router": "r3",
            "interface": "eth1",
            "status": "up",
        },
    ]
