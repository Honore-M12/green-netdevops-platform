"""Host-only checks: no live Docker/Kubernetes mutations."""

import importlib.util
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


nodes = load("r1_nodes", "engine/src/optimizer/actions/nodes.py")
api = load("r1_api", "apps/api/server.py")


class NodeDriverTests(unittest.TestCase):
    def test_reject_protected_and_unknown(self):
        for action in (nodes.stop_node, nodes.start_node):
            for name in ("k3d-green-server-0", "k3d-green-agent-0", "other"):
                with patch.object(nodes, "_run") as run:
                    with self.assertRaises(nodes.NodeOperationError):
                        action(name)
                    run.assert_not_called()

    def test_stop_refuses_schedulable_node(self):
        with (
            patch.object(nodes, "_container", return_value={"Running": True}),
            patch.object(nodes, "_node", return_value={"spec": {}}),
            patch.object(nodes, "_run") as run,
        ):
            with self.assertRaises(nodes.NodeOperationError):
                nodes.stop_node("k3d-green-agent-2")
            run.assert_not_called()

    def test_stop_verified(self):
        with (
            patch.object(nodes, "_container", side_effect=[{"Running": True}, {"Running": False}]),
            patch.object(nodes, "_assert_drained") as drain,
            patch.object(nodes, "_run") as run,
        ):
            self.assertTrue(nodes.stop_node("k3d-green-agent-2"))
            drain.assert_called_once()
            self.assertEqual(run.call_args.args[:2], ("docker", "stop"))

    def test_failed_stop_not_reported_as_success(self):
        with (
            patch.object(nodes, "_container", return_value={"Running": True}),
            patch.object(nodes, "_assert_drained"),
            patch.object(nodes, "_run"),
        ):
            with self.assertRaises(nodes.NodeOperationError):
                nodes.stop_node("k3d-green-agent-2")

    def test_start_waits_for_fresh_lease(self):
        name = "k3d-green-agent-1"
        ready = {"status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        running = {"Running": True, "StartedAt": "2026-12-01T00:00:10Z"}
        stale = {"spec": {"renewTime": "2026-12-01T00:00:00Z"}}
        fresh = {"spec": {"renewTime": "2026-12-01T00:00:20Z"}}
        with (
            patch.object(nodes, "_container", side_effect=[{"Running": False}, running, running]),
            patch.object(nodes, "_node", return_value=ready),
            patch.object(nodes, "_kube", side_effect=[stale, fresh]) as kube,
            patch.object(nodes, "_run") as run,
            patch.object(nodes.time, "sleep"),
        ):
            self.assertTrue(nodes.start_node(name))
            self.assertEqual(kube.call_count, 2)
            self.assertEqual(run.call_args.args, ("docker", "start", name))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), api.WorkHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def get(self, path):
        with urlopen(self.base + path, timeout=5) as response:
            return json.load(response)

    def test_health_and_cpu_work(self):
        self.assertEqual(self.get("/health"), {"status": "ok"})
        work = self.get("/work?ms=20")
        self.assertGreaterEqual(work["cpu_ms"], 20)
        self.assertEqual(work["status"], "ok")

    def test_invalid_work_rejected(self):
        for path in ("/work?ms=0", "/work?ms=501", "/work?ms=bad", "/work?ms=1&ms=2"):
            with self.assertRaises(HTTPError) as ctx:
                self.get(path)
            self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
