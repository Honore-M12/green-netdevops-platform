"""Client for the contractual network control API."""

import requests

from optimizer.models import ExternalServiceError, NetworkLink

LINK_TOPOLOGY = {
    "LINK-S0": ("k3d-green-server-0", "r1", "eth1"),
    "LINK-A0": ("k3d-green-agent-0", "r1", "eth2"),
    "LINK-A1": ("k3d-green-agent-1", "r2", "eth1"),
    "LINK-A2": ("k3d-green-agent-2", "r3", "eth1"),
}

PROTECTED_LINKS = {"LINK-S0", "LINK-A0"}


class NetworkClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 5,
        *,
        dry_run: bool = True,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.dry_run = dry_run
        self.session = requests.Session()

    def _request(self, method, path):
        if method != "GET" and self.dry_run:
            raise ExternalServiceError("Network mutation blocked in dry-run")

        try:
            response = self.session.request(
                method,
                f"{self.base_url}{path}",
                timeout=self.timeout,
            )

            if response.status_code != 200:
                raise ExternalServiceError(f"Network API HTTP {response.status_code}")

            payload = response.json()

            if not isinstance(payload, dict):
                raise ExternalServiceError("Invalid network API response")

            return payload

        except (requests.RequestException, ValueError) as exc:
            raise ExternalServiceError(f"Network API request failed: {exc}") from exc

    @staticmethod
    def _validate_id(link_id):
        if link_id not in LINK_TOPOLOGY:
            raise ExternalServiceError(f"Unknown link: {link_id}")

    def _parse_link(self, payload):
        try:
            link = NetworkLink(
                link_id=payload["link_id"],
                node=payload["node"],
                router=payload["router"],
                interface=payload["interface"],
                status=payload["status"],
            )

            self._validate_id(link.link_id)

            if (
                link.node,
                link.router,
                link.interface,
            ) != LINK_TOPOLOGY[link.link_id]:
                raise ExternalServiceError(f"Inconsistent topology: {link.link_id}")

            if link.status not in ("up", "down"):
                raise ExternalServiceError(f"Invalid link status: {link.status}")

            return link

        except (KeyError, TypeError) as exc:
            raise ExternalServiceError("Malformed network link") from exc

    def health(self):
        payload = self._request("GET", "/health")

        if payload.get("status") != "ok":
            raise ExternalServiceError("Network API is unhealthy")

        return True

    def list_links(self):
        payload = self._request("GET", "/links")
        rows = payload.get("links")

        if not isinstance(rows, list):
            raise ExternalServiceError("Missing links collection")

        links = [self._parse_link(row) for row in rows]

        if len(links) != len(LINK_TOPOLOGY) or {link.link_id for link in links} != set(
            LINK_TOPOLOGY
        ):
            raise ExternalServiceError("Missing or duplicate network links")

        return links

    def get_link(self, link_id):
        self._validate_id(link_id)

        link = self._parse_link(self._request("GET", f"/links/{link_id}"))

        if link.link_id != link_id:
            raise ExternalServiceError("Unexpected link identifier")

        return link

    def _change_link(self, link_id, action, expected):
        self._validate_id(link_id)

        payload = self._request("POST", f"/links/{link_id}/{action}")

        if payload.get("link_id") != link_id or payload.get("status") != expected:
            raise ExternalServiceError(f"Unexpected result for {action} {link_id}")

        return expected

    def disable(self, link_id):
        if link_id in PROTECTED_LINKS:
            raise ExternalServiceError(f"Protected link: {link_id}")

        return self._change_link(link_id, "disable", "down")

    def enable(self, link_id):
        return self._change_link(link_id, "enable", "up")

    def reset(self):
        payload = self._request("POST", "/links/reset")

        if payload.get("reset") is not True or payload.get("links") != 4:
            raise ExternalServiceError("Invalid network reset response")

        return True
