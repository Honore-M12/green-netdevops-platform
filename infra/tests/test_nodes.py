import pathlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "engine/src"))
from optimizer.actions import nodes  # noqa: E402


class NodeTests(unittest.TestCase):
    def test_protected_and_unknown_nodes_are_rejected(self):
        for action in (nodes.stop_node, nodes.start_node):
            for name in ("k3d-green-server-0", "k3d-green-agent-0", "unknown"):
                with self.subTest(action=action.__name__, name=name):
                    with patch.object(nodes, "_run") as run:
                        with self.assertRaises(nodes.NodeOperationError):
                            action(name)
                        run.assert_not_called()

    def test_stop_requires_drained_node(self):
        with (
            patch.object(nodes, "_container", return_value={"Running": True}),
            patch.object(nodes, "_node", return_value={"spec": {}}),
            patch.object(nodes, "_run") as run,
        ):
            with self.assertRaises(nodes.NodeOperationError):
                nodes.stop_node("k3d-green-agent-2")
            run.assert_not_called()

    def test_stop_verifies_docker_state(self):
        with (
            patch.object(
                nodes, "_container", side_effect=[{"Running": True}, {"Running": False}]
            ),
            patch.object(nodes, "_assert_drained"),
            patch.object(nodes, "_run") as run,
        ):
            self.assertTrue(nodes.stop_node("k3d-green-agent-2"))
            self.assertEqual(run.call_args.args[:2], ("docker", "stop"))

    def test_docker_failure_is_reported(self):
        with (
            patch.object(nodes, "_container", return_value={"Running": True}),
            patch.object(nodes, "_assert_drained"),
            patch.object(
                nodes, "_run", side_effect=nodes.NodeOperationError("Docker failed")
            ),
        ):
            with self.assertRaises(nodes.NodeOperationError):
                nodes.stop_node("k3d-green-agent-1")

    def test_stop_rejects_running_container_after_stop(self):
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
            patch.object(
                nodes, "_container", side_effect=[{"Running": False}, running, running]
            ),
            patch.object(nodes, "_node", return_value=ready),
            patch.object(nodes, "_kube", side_effect=[stale, fresh]),
            patch.object(nodes, "_run") as run,
            patch.object(nodes.time, "sleep"),
        ):
            self.assertTrue(nodes.start_node(name))
            run.assert_called_once_with("docker", "start", name, timeout=45)


if __name__ == "__main__":
    unittest.main()
