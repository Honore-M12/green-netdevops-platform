import pytest
import subprocess
from unittest.mock import patch

import network_metrics as nm


@pytest.fixture(autouse=True)
def reset_samples():
    nm.previous_samples.clear()
    yield
    nm.previous_samples.clear()


def test_health():
    result = nm.health()
    assert result["status"] == "ok"
    assert result["configured_links"] == 4


def test_network_mapping():
    assert set(nm.NETWORK_LINKS) == {
        "LINK-S0",
        "LINK-A0",
        "LINK-A1",
        "LINK-A2",
    }


def test_first_measurement():
    current = {"rx": 100, "tx": 200, "time": 10}
    assert nm.calculate_rate(None, current) is None


def test_throughput():
    previous = {"rx": 100, "tx": 200, "time": 10}
    current = {"rx": 500, "tx": 800, "time": 12}

    assert nm.calculate_rate(previous, current) == 500


def test_zero_traffic():
    previous = {"rx": 100, "tx": 200, "time": 10}
    current = {"rx": 100, "tx": 200, "time": 15}

    assert nm.calculate_rate(previous, current) == 0


def test_counter_reset():
    previous = {"rx": 900, "tx": 800, "time": 10}
    current = {"rx": 10, "tx": 20, "time": 15}

    assert nm.calculate_rate(previous, current) is None


def test_invalid_interval():
    previous = {"rx": 100, "tx": 200, "time": 10}
    current = {"rx": 200, "tx": 300, "time": 10}

    assert nm.calculate_rate(previous, current) is None


@pytest.mark.parametrize(
    "state,expected",
    [("up", 1), ("down", 0)],
)
def test_interface_status(state, expected):
    with patch("network_metrics.subprocess.run") as run:
        run.return_value.stdout = f"{state}\n100\n200\n"

        result = nm.read_interface(
            nm.NETWORK_LINKS["LINK-A2"]
        )

        assert result["status"] == expected
        assert result["rx"] == 100
        assert result["tx"] == 200


def test_invalid_state():
    with patch("network_metrics.subprocess.run") as run:
        run.return_value.stdout = "unknown\n100\n200\n"

        with pytest.raises(ValueError):
            nm.read_interface(nm.NETWORK_LINKS["LINK-A1"])


def test_prometheus_metrics():
    sample = {
        "status": 1,
        "rx": 100,
        "tx": 200,
        "time": 10,
    }

    with patch("network_metrics.read_interface",
               return_value=sample):

        data = nm.collect_metrics().decode()

        assert "network_interface_status" in data
        assert "network_interface_bytes_per_second" in data

        for link_id in nm.NETWORK_LINKS:
            assert f'link_id="{link_id}"' in data


def test_docker_failure():
    with patch(
        "network_metrics.read_interface",
        side_effect=subprocess.TimeoutExpired("docker", 3),
    ):
        with pytest.raises(nm.HTTPException) as exc:
            nm.metrics()

        assert exc.value.status_code == 503
