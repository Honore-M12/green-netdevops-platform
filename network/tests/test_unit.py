"""Deterministic safeguards, API result and counter-delta checks."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from backend import DockerBackend, InterfaceState, LINKS, NetworkFailure, parse_interface
from server import MetricsSampler, NetworkService


class FakeBackend:
    def __init__(self):
        self.states = {key: InterfaceState("up", i, 100, 200) for i, key in enumerate(LINKS, 1)}

    def inventory(self):
        return dict(self.states)

    def observe(self, key):
        return self.states[key]


class FakeDriver:
    def __init__(self, backend):
        self.backend = backend
        self.calls = []
        self.fail = False

    def run(self, action, key):
        self.calls.append((action, key))
        if self.fail:
            raise NetworkFailure("Execution fault")
        keys = LINKS if key == "ALL" else [key]
        for item in keys:
            previous = self.backend.states[item]
            if action != "verify":
                self.backend.states[item] = InterfaceState(
                    "down" if action == "disable" else "up", previous.ifindex, 100, 200)


class Tests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.driver = FakeDriver(self.backend)
        self.service = NetworkService(self.backend, self.driver)

    def test_topology(self):
        code, response = self.service.handle("GET", "/links")
        self.assertEqual(code, 200)
        self.assertEqual({r["link_id"] for r in response["links"]}, set(LINKS))

    def test_protected(self):
        for key in ("LINK-S0", "LINK-A0"):
            self.assertEqual(self.service.handle("POST", f"/links/{key}/disable")[0], 500)
        self.assertEqual(self.driver.calls, [])
        with self.assertRaises(NetworkFailure):
            DockerBackend().change("LINK-S0", "down")

    def test_failure(self):
        self.driver.fail = True
        code, result = self.service.handle("POST", "/links/LINK-A2/disable")
        self.assertEqual(code, 500)
        self.assertIn("error", result)

    def test_idempotence_reset(self):
        for _ in range(2):
            self.assertEqual(self.service.handle("POST", "/links/LINK-A1/disable"),
                             (200, {"link_id": "LINK-A1", "status": "down"}))
        self.assertEqual(self.service.handle("POST", "/links/reset"), (200, {"reset": True, "links": 4}))
        self.assertTrue(all(state.status == "up" for state in self.backend.states.values()))

    def test_unknown(self):
        self.assertEqual(self.service.handle("GET", "/links/INVALID")[0], 404)
        self.assertEqual(self.service.handle("POST", "/links/INVALID/disable")[0], 404)

    def test_parse_operational_flags(self):
        row = {"flags": ["UP", "LOWER_UP"], "ifindex": 12, "stats64": {"rx": {"bytes": 100}, "tx": {"bytes": 300}}}
        self.assertEqual(parse_interface(row), InterfaceState("up", 12, 100, 300))
        row["flags"] = ["UP"]
        self.assertEqual(parse_interface(row).status, "down")

    def test_rate_and_invalid_counter(self):
        sampler = MetricsSampler(self.backend)
        with patch("server.time.monotonic", return_value=10):
            sampler.once()
        self.backend.states["LINK-A0"] = InterfaceState("up", 2, 300, 400)
        self.backend.states["LINK-A1"] = InterfaceState("up", 3, 10, 20)
        with patch("server.time.monotonic", return_value=12):
            sampler.once()
            body = sampler.render().decode()
        self.assertIn('network_interface_bytes_per_second{link_id="LINK-A0",router="r1",interface="eth2",node="k3d-green-agent-0"} 200', body)
        self.assertNotIn('network_interface_bytes_per_second{link_id="LINK-A1"', body)


if __name__ == "__main__":
    unittest.main()
