#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker kubectl python3 curl
assert_cluster
wait_nodes
wait_apps
python3 - <<'PY'
import json, subprocess
def get(*args):
    return json.loads(subprocess.check_output(
        ["kubectl", "--kubeconfig", __import__("os").environ["KUBECONFIG"],
         "--context", "k3d-green", *args, "-o", "json"]))
protected = {"k3d-green-server-0", "k3d-green-agent-0"}
for node in get("get", "nodes")["items"]:
    name = node["metadata"]["name"]
    assert (node["metadata"]["labels"].get("green/protected") == "true") == (name in protected), name
    state = json.loads(subprocess.check_output(["docker", "inspect", name]))[0]
    assert state["State"]["Running"], name
    assert state["HostConfig"]["NanoCpus"] == 1_000_000_000, name
    assert state["HostConfig"]["Memory"] == 2_147_483_648, name
    assert state["HostConfig"]["MemorySwap"] == 2_147_483_648, name
for kind, name, count in [("deployment", "web", 3), ("deployment", "api", 3), ("statefulset", "db", 1)]:
    spec = get("-n", "apps", "get", kind, name)["spec"]
    assert spec["replicas"] == count, name
    assert spec["template"]["spec"]["containers"][0]["resources"]["requests"]["cpu"] == "500m", name
assert get("-n", "apps", "get", "cronjob", "batch")["spec"]["suspend"]
for pod in get("get", "pods", "-A")["items"]:
    meta = pod["metadata"]
    if pod.get("status", {}).get("phase") in {"Succeeded", "Failed"}:
        continue
    critical = meta.get("labels", {}).get("green/critical") == "true"
    system = meta["namespace"] in {"kube-system", "monitoring"}
    daemon = any(owner.get("kind") == "DaemonSet" for owner in meta.get("ownerReferences", []))
    if critical or (system and not daemon):
        assert pod["spec"].get("nodeName") in protected, (meta["namespace"], meta["name"])
print("Infrastructure inventory and requests OK")
PY
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8081/ -o /dev/null
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8082/health
echo
k -n apps exec statefulset/db -- pg_isready
