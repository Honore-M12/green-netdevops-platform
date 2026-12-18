"""Network API contract and protection tests."""

import pytest

from optimizer.actions.network import NetworkClient
from optimizer.models import ExternalServiceError


def test_health_and_topology(http_mock, network_url, network_links):
    http_mock.get(
        f"{network_url}/health",
        json={"status": "ok"},
    )

    http_mock.get(
        f"{network_url}/links",
        json={"links": network_links},
    )

    client = NetworkClient(network_url)

    assert client.health()
    assert len(client.list_links()) == 4


def test_link_lookup(http_mock, network_url, network_links):
    http_mock.get(
        f"{network_url}/links/LINK-A2",
        json=network_links[-1],
    )

    link = NetworkClient(network_url).get_link("LINK-A2")

    assert link.node == "k3d-green-agent-2"
    assert link.status == "up"


def test_link_actions(http_mock, network_url):
    for action, status in [
        ("disable", "down"),
        ("enable", "up"),
    ]:
        http_mock.post(
            f"{network_url}/links/LINK-A2/{action}",
            json={"link_id": "LINK-A2", "status": status},
        )

    client = NetworkClient(network_url, dry_run=False)

    assert client.disable("LINK-A2") == "down"
    assert client.enable("LINK-A2") == "up"


def test_reset(http_mock, network_url):
    http_mock.post(
        f"{network_url}/links/reset",
        json={"reset": True, "links": 4},
    )

    assert NetworkClient(network_url, dry_run=False).reset()


@pytest.mark.parametrize("link_id", ["LINK-S0", "LINK-A0", "UNKNOWN"])
def test_forbidden_links(http_mock, network_url, link_id):
    client = NetworkClient(network_url, dry_run=False)

    with pytest.raises(ExternalServiceError):
        client.disable(link_id)

    assert len(http_mock.calls) == 0


@pytest.mark.parametrize("action", ["disable", "enable", "reset"])
def test_dry_run_blocks_mutations(http_mock, network_url, action):
    client = NetworkClient(network_url)

    with pytest.raises(ExternalServiceError, match="dry-run"):
        if action == "reset":
            client.reset()
        else:
            getattr(client, action)("LINK-A2")

    assert len(http_mock.calls) == 0


@pytest.mark.parametrize("status", [404, 500])
def test_network_api_errors(http_mock, network_url, status):
    http_mock.post(
        f"{network_url}/links/LINK-A2/disable",
        json={"error": "Execution failed"},
        status=status,
    )

    with pytest.raises(ExternalServiceError):
        NetworkClient(network_url, dry_run=False).disable("LINK-A2")


def test_inconsistent_topology(http_mock, network_url, network_links):
    network_links[-1]["node"] = "k3d-green-server-0"

    http_mock.get(
        f"{network_url}/links",
        json={"links": network_links},
    )

    with pytest.raises(ExternalServiceError, match="Inconsistent"):
        NetworkClient(network_url).list_links()


def test_missing_link(http_mock, network_url, network_links):
    http_mock.get(
        f"{network_url}/links",
        json={"links": network_links[:-1]},
    )

    with pytest.raises(ExternalServiceError):
        NetworkClient(network_url).list_links()


def test_unexpected_action_result(http_mock, network_url):
    http_mock.post(
        f"{network_url}/links/LINK-A2/disable",
        json={"link_id": "LINK-A2", "status": "up"},
    )

    with pytest.raises(ExternalServiceError):
        NetworkClient(network_url, dry_run=False).disable("LINK-A2")
