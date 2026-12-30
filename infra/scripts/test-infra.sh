#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker kubectl python3 curl
assert_cluster
wait_nodes
wait_apps
# Inspect read-only JSON snapshots; don't silently correct a failed test.
python3 - "$KUBECONFIG" <<'PY'
import json, subprocess, sys
cfg=sys.argv[1]
def get(*args):
    return json.loads(subprocess.check_output(["kubectl","--kubeconfig",cfg,"--context","k3d-green",*args,"-o","json"]))
nodes=get("get","nodes")["items"]
protected={"k3d-green-server-0","k3d-green-agent-0"}
for node in nodes:
    name=node["metadata"]["name"]
    assert (node["metadata"]["labels"].get("green/protected")=="true")== (name in protected),name
    state=json.loads(subprocess.check_output(["docker","inspect","--type","container",name]))[0]
    assert state["State"]["Running"],name
    assert state["HostConfig"]["NanoCpus"]==1_000_000_000,name
    assert state["HostConfig"]["Memory"]==2_147_483_648,name
for name,kind,count in [("web","deployment",3),("api","deployment",3),("db","statefulset",1)]:
    spec=get("-n","apps","get",kind,name)["spec"]
    assert spec["replicas"]==count,name
    pod=spec["template"]["spec"]
    assert pod["containers"][0]["resources"]["requests"]["cpu"]=="500m",name
    if name=="db":
        assert pod["nodeSelector"]["green/protected"]=="true"
        assert spec["template"]["metadata"]["labels"]["green/critical"]=="true"
assert get("-n","apps","get","cronjob","batch")["spec"]["suspend"]
for pod in get("get","pods","-A")["items"]:
    m=pod["metadata"]
    if pod.get("status",{}).get("phase") in {"Succeeded","Failed"}:
        continue
    if m["namespace"] in {"monitoring","kube-system"} or m.get("labels",{}).get("green/critical")=="true":
        ds=any(o.get("kind")=="DaemonSet" for o in m.get("ownerReferences",[]))
        assert ds or pod["spec"].get("nodeName") in protected, (m["namespace"],m["name"],pod["spec"].get("nodeName"))
print("PASS: nodes, limits, application requests, placement and suspension")
PY
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8081/ -o /dev/null
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8082/health
echo
curl --fail --silent --show-error --max-time 10 'http://127.0.0.1:8082/work?ms=50'
echo
k -n apps exec db-0 -- pg_isready -U green -d green
echo "PASS: host NodePorts and PostgreSQL readiness"
if k -n apps exec deploy/api -- python -c 'import socket; print(socket.gethostbyname("host.k3d.internal"))'; then
  echo "E1: host.k3d.internal DNS resolved from a pod; actual monitoring scrape pending R2."
else
  echo "E1: host alias unavailable; test Docker gateway fallback with R2."
fi
