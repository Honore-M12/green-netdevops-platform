"""R1-owned driver for existing, explicitly authorized k3d nodes."""

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

ALLOWED_NODES = frozenset({"k3d-green-agent-1", "k3d-green-agent-2"})


class NodeOperationError(RuntimeError):
    """A node operation could not be verified."""


def _authorize(name):
    if name not in ALLOWED_NODES:
        raise NodeOperationError(f"Unauthorized node: {name}")


def _run(*args, timeout=15):
    try:
        command = subprocess.run(
            args, check=True, capture_output=True, text=True, timeout=timeout
        )
        return command.stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise NodeOperationError(f"{args[0]} operation failed: {exc}") from exc


def _kube(*args):
    config = Path(
        os.environ.get("KUBECONFIG", "~/.kube/green-netdevops.yaml")
    ).expanduser()
    return json.loads(
        _run(
            "kubectl",
            "--kubeconfig",
            str(config),
            "--context",
            "k3d-green",
            *args,
            "-o",
            "json",
        )
    )


def _node(name):
    obj = _kube("get", "node", name)
    if obj["metadata"]["name"] != name:
        raise NodeOperationError("Unexpected Kubernetes node identity")
    if obj["metadata"].get("labels", {}).get("green/protected") == "true":
        raise NodeOperationError(f"Protected node: {name}")
    return obj


def _container(name):
    obj = json.loads(_run("docker", "inspect", "--type", "container", name))[0]
    if (
        obj["Name"] != f"/{name}"
        or obj["Config"]["Labels"].get("k3d.cluster") != "green"
    ):
        raise NodeOperationError(f"Invalid k3d container identity: {name}")
    if obj["HostConfig"]["NanoCpus"] != 1_000_000_000:
        raise NodeOperationError(f"Invalid CPU limit: {name}")
    if obj["HostConfig"]["Memory"] != 2_147_483_648:
        raise NodeOperationError(f"Invalid memory limit: {name}")
    return obj["State"]


def _assert_drained(name):
    obj = _node(name)
    if not obj["spec"].get("unschedulable"):
        raise NodeOperationError("Refusing to stop a schedulable node")
    pods = _kube("get", "pods", "-A", "--field-selector", f"spec.nodeName={name}")[
        "items"
    ]
    for pod in pods:
        if pod["status"].get("phase") in {"Succeeded", "Failed"}:
            continue
        meta = pod["metadata"]
        daemonset = any(
            owner.get("kind") == "DaemonSet" and owner.get("controller")
            for owner in meta.get("ownerReferences", [])
        )
        if not daemonset or meta.get("labels", {}).get("green/critical") == "true":
            raise NodeOperationError(
                f"Node not fully drained: {meta['namespace']}/{meta['name']}"
            )


def stop_node(node_name: str) -> bool:
    """Stop a cordoned, drained node and verify actual Docker state."""
    _authorize(node_name)
    state = _container(node_name)
    _assert_drained(node_name)
    if state["Running"]:
        _run("docker", "stop", "--time", "20", node_name, timeout=45)
    if _container(node_name)["Running"]:
        raise NodeOperationError("Docker still reports node running")
    return True


def _timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def start_node(node_name: str) -> bool:
    """Start an existing authorized container; wait for Ready and a fresh lease."""
    _authorize(node_name)
    _node(node_name)
    if not _container(node_name)["Running"]:
        _run("docker", "start", node_name, timeout=45)
    state = _container(node_name)
    if not state["Running"]:
        raise NodeOperationError("Container did not start")
    started_at = _timestamp(state["StartedAt"])
    deadline = time.monotonic() + 120
    last_error = None
    while time.monotonic() < deadline:
        try:
            obj = _node(node_name)
            lease = _kube("get", "lease", node_name, "-n", "kube-node-lease")
            last_error = None
        except NodeOperationError as exc:
            last_error = exc
            time.sleep(2)
            continue
        ready = any(
            c["type"] == "Ready" and c["status"] == "True"
            for c in obj.get("status", {}).get("conditions", [])
        )
        renew_time = lease.get("spec", {}).get("renewTime")
        if ready and renew_time and _timestamp(renew_time) >= started_at:
            if _container(node_name)["Running"]:
                return True
        time.sleep(2)
    raise NodeOperationError(
        f"Node did not reach Ready with a fresh lease: {node_name}; {last_error}"
    )
