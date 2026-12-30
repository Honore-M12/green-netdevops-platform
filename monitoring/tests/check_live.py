"""Poll real Prometheus and Kubernetes, fail on incompatible engine metrics."""

import json
import math
import os
import subprocess
import time
import urllib.parse
import urllib.request

BASE = os.getenv("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
KUBECONFIG = os.path.expanduser(os.getenv("KUBECONFIG", "~/.kube/green-netdevops.yaml"))
NODES = {
    "k3d-green-server-0", "k3d-green-agent-0", "k3d-green-agent-1", "k3d-green-agent-2"
}
PROTECTED = {"k3d-green-server-0", "k3d-green-agent-0"}


def query(expr):
    url = f"{BASE}/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    with urllib.request.urlopen(url, timeout=10) as response:
        obj = json.load(response)
    if obj.get("status") != "success" or obj["data"]["resultType"] != "vector":
        raise RuntimeError(f"Invalid Prometheus response for {expr}")
    return obj["data"]["result"]


def metrics(name, labels):
    out = {}
    for item in query(name):
        label_map = item["metric"]
        key = tuple(label_map.get(label, "") for label in labels)
        value = float(item["value"][1])
        if any(not label for label in key) or key in out or not math.isfinite(value):
            raise RuntimeError(f"Bad labels or value for {name}: {item}")
        out[key] = value
    return out


def kubectl(*args):
    return json.loads(subprocess.check_output(
        ["kubectl", "--kubeconfig", KUBECONFIG, "--context", "k3d-green",
         *args, "-o", "json"], text=True, timeout=15
    ))


def check():
    nodes = kubectl("get", "nodes")["items"]
    observed = {
        (n["metadata"]["name"],): int(any(
            c["type"] == "Ready" and c["status"] == "True"
            for c in n["status"]["conditions"]
        )) for n in nodes
    }
    assert set(k[0] for k in observed) == NODES, observed
    active = metrics("green_node_active", ["node"])
    assert active == observed, f"Ready mismatch: {active} vs {observed}"
    cpu = metrics("green_node_cpu_utilization", ["node"])
    assert all(k in cpu for k, ready in observed.items() if ready), f"Missing CPU: {cpu}"
    assert all(0 <= value <= 1 for value in cpu.values()), cpu
    fast = metrics("green_node_cpu_utilization_fast", ["node"])
    assert all(k in fast for k, ready in observed.items() if ready), f"Missing fast CPU: {fast}"
    assert all(0 <= value <= 1 for value in fast.values()), fast
    power = metrics("green_node_power_watts", ["node"])
    assert set(power) == set(observed), power
    for node, ready in observed.items():
        expected = 50 + 100 * cpu[node] if ready else 0
        assert math.isclose(power[node], expected, abs_tol=1e-7), (node, expected, power[node])

    # Scenario comparisons also require the actual available replica inventory.
    replica_metric = 'kube_deployment_status_replicas_available{namespace="apps",job="green-ksm"}'
    replicas = metrics(replica_metric, ["deployment"])
    deployments = kubectl("-n", "apps", "get", "deployments")["items"]
    expected_replicas = {
        (d["metadata"]["name"],): d["status"].get("availableReplicas", 0)
        for d in deployments if d["metadata"]["name"] in {"api", "web"}
    }
    assert set(expected_replicas) == {("api",), ("web",)}, expected_replicas
    assert all(replicas.get(k) == v for k, v in expected_replicas.items()), (
        f"Missing or inconsistent available replicas: {replicas} vs {expected_replicas}"
    )
    for item in query(f"time() - timestamp({replica_metric})"):
        age = float(item["value"][1])
        assert 0 <= age <= 45, ("available replicas", age)
    print("PASS: real available API and Web replica metrics")

    pods = kubectl("-n", "apps", "get", "pods")["items"]
    requests = metrics("green_pod_cpu_request_cores", ["namespace", "pod", "node"])
    usage = metrics("green_pod_cpu_usage_cores", ["namespace", "pod", "node"])
    expected_keys = set()
    for pod in pods:
        if pod["status"].get("phase") in {"Succeeded", "Failed"}:
            continue
        node = pod["spec"].get("nodeName")
        if not node:
            raise RuntimeError("An application pod is not scheduled")
        key = ("apps", pod["metadata"]["name"], node)
        expected_keys.add(key)
        expected_cpu = 0.0
        for container in pod["spec"]["containers"]:
            raw = container["resources"]["requests"]["cpu"]
            expected_cpu += float(raw[:-1]) / 1000 if raw.endswith("m") else float(raw)
        assert key in requests and math.isclose(requests[key], expected_cpu, abs_tol=0.001), key
        assert key in usage and usage[key] >= 0, f"CPU usage missing: {key}"
    assert expected_keys, "No scheduled application pods"
    assert {key for key in requests if key[0] == "apps"} == expected_keys
    for name in ("green_node_active", "green_node_cpu_utilization",
                 "green_pod_cpu_usage_cores", "green_pod_cpu_request_cores"):
        for item in query(f"time() - timestamp({name})"):
            age = float(item["value"][1])
            assert 0 <= age <= 45, (name, age)

    for item in query("time() - timestamp(green_node_cpu_utilization_fast)"):
        age = float(item["value"][1])
        assert 0 <= age <= 30, ("fast CPU", age)

    for pod in kubectl("-n", "monitoring", "get", "pods")["items"]:
        phase = pod["status"].get("phase")
        if phase in {"Succeeded", "Failed"}:
            continue
        daemon = any(o["kind"] == "DaemonSet" for o in pod["metadata"].get("ownerReferences", []))
        if not daemon:
            assert pod["spec"].get("nodeName") in PROTECTED, pod["metadata"]["name"]

    print("PASS: real node inventory, CPU utilization, model power and all application pod metrics")
    print(f"Active nodes: {sum(active.values()):.0f}; app CPU requests: "
          f"{sum(requests[k] for k in expected_keys):.3f} cores; model node power: "
          f"{sum(power.values()):.2f} W")
    print("Node utilization:", {k[0]: round(v, 4) for k, v in cpu.items()})
    print("Application CPU usage:", round(sum(usage[k] for k in expected_keys), 4), "cores")
    network = query("green_network_power_watts")
    total = query("green_total_power_watts")
    if not network:
        assert not total, "Total should not exist without all network metrics"
        print("Network/total deliberately absent until R3 exporter is running.")
    else:
        assert len(network) == len(total) == 1
        assert math.isclose(float(total[0]["value"][1]),
                            sum(power.values()) + float(network[0]["value"][1]), abs_tol=1e-6)
        print("PASS: complete network and total power model")
    with urllib.request.urlopen("http://127.0.0.1:3000/api/health", timeout=10) as response:
        assert response.status == 200
    print("PASS: host Grafana and Prometheus endpoints")


def main():
    deadline = time.monotonic() + 240
    while True:
        try:
            check()
            return
        except (AssertionError, RuntimeError, OSError, KeyError, ValueError,
                subprocess.SubprocessError) as exc:
            if time.monotonic() >= deadline:
                raise SystemExit(f"Monitoring validation FAILED: {exc}") from exc
            print(f"Waiting for fresh recording rules: {exc}", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()
