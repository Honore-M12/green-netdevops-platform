import pytest
import httpx
import asyncio
from unittest.mock import patch

import main


def request(method, path):
    async def execute():
        transport = httpx.ASGITransport(app=main.app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8080",
            trust_env=False,
        ) as client:
            return await client.request(method, path)

    return asyncio.run(execute())


def test_health():
    response = request("GET", "/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_link_status():
    link = {
        "link_id": "LINK-A1",
        "node": "k3d-green-agent-1",
        "router": "r2",
        "interface": "eth1",
        "status": "up",
    }

    with patch("main.get_link_status", return_value=link):
        response = request("GET", "/links/LINK-A1")

    assert response.status_code == 200
    assert response.json() == link


def test_list_links():
    def fake_status(link_id):
        return {
            "link_id": link_id,
            "status": "up",
        }

    with patch("main.get_link_status", side_effect=fake_status):
        response = request("GET", "/links")

    assert response.status_code == 200
    links = response.json()["links"]
    assert len(links) == len(main.ACTIVE_LINKS)
    assert {x["link_id"] for x in links} == set(main.ACTIVE_LINKS)


def test_unknown_link():
    with patch("main.get_link_status", side_effect=KeyError()):
        response = request("GET", "/links/LINK-UNKNOWN")

    assert response.status_code == 404
    assert "error" in response.json()


@pytest.mark.parametrize(
    "action,status",
    [("disable", "down"), ("enable", "up")],
)
def test_manage_link(action, status):
    result = {
        "link_id": "LINK-A1",
        "status": status,
    }

    with patch("main.manage_link", return_value=result) as manage:
        response = request(
            "POST", f"/links/LINK-A1/{action}"
        )

    assert response.status_code == 200
    assert response.json() == result
    manage.assert_called_once_with("LINK-A1", action)


@pytest.mark.parametrize("link_id", ["LINK-S0", "LINK-A0"])
def test_protected_links(link_id):
    with patch(
        "ansible_service.subprocess.run",
        side_effect=AssertionError("Ansible must not run"),
    ) as run:
        response = request(
            "POST", f"/links/{link_id}/disable"
        )

    assert response.status_code == 403
    assert "error" in response.json()
    run.assert_not_called()


def test_reset():
    def fake_enable(link_id, action):
        assert action == "enable"
        return {"link_id": link_id, "status": "up"}

    with patch("main.manage_link", side_effect=fake_enable) as manage:
        response = request("POST", "/links/reset")

    assert response.status_code == 200
    assert response.json() == {
        "reset": True,
        "links": len(main.ACTIVE_LINKS),
    }
    assert manage.call_count == len(main.ACTIVE_LINKS)


def test_reset_failure():
    def fake_failure(link_id, action):
        if link_id == "LINK-A1":
            raise RuntimeError("Ansible execution failed")
        return {"link_id": link_id, "status": "up"}

    with patch("main.manage_link", side_effect=fake_failure):
        response = request("POST", "/links/reset")

    assert response.status_code == 500
    assert "LINK-A1" in response.json()["error"]


def test_ansible_failure():
    with patch(
        "main.get_link_status",
        side_effect=RuntimeError("Ansible execution failed"),
    ):
        response = request("GET", "/links/LINK-A1")

    assert response.status_code == 500
    assert "error" in response.json()


def test_openapi():
    response = request("GET", "/openapi.json")
    paths = response.json()["paths"]

    expected = [
        "/health",
        "/links",
        "/links/{link_id}",
        "/links/{link_id}/disable",
        "/links/{link_id}/enable",
        "/links/reset",
    ]

    for path in expected:
        assert path in paths
