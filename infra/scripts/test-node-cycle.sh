#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker kubectl python3
[[ "$(printenv E5_STANDALONE || true)" == 1 ]] || die "E5 requires an isolated environment before R3."
lock_platform
no_pending
assert_cluster
node=k3d-green-agent-2
[[ "$(k get node "$node" -o jsonpath='{.spec.unschedulable}')" != true ]] || die "Node already cordoned."
k get pods -A --field-selector "spec.nodeName=$node" -o json | python3 -c '
import json,sys
for p in json.load(sys.stdin)["items"]:
    m=p["metadata"]
    ds=any(r.get("kind")=="DaemonSet" for r in m.get("ownerReferences", []))
    if m.get("labels",{}).get("green/critical")=="true" or (m["namespace"] in ("kube-system","monitoring") and not ds):
        raise SystemExit("Protected workload: "+m["name"])
'
export PYTHONPATH=engine/src
recover() {
  if NODE="$node" python3 -c 'import os; from optimizer.actions.nodes import start_node; start_node(os.environ["NODE"])'; then
    k uncordon "$node" || true
  else
    echo "Recovery incomplete; inspect the node." >&2
  fi
}
trap recover EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
start=$SECONDS
k drain "$node" --ignore-daemonsets --delete-emptydir-data --timeout=120s
wait_apps
echo "Drain and workloads: $((SECONDS-start))s"
start=$SECONDS
NODE="$node" python3 -c 'import os; from optimizer.actions.nodes import stop_node; stop_node(os.environ["NODE"])'
echo "Docker stop: $((SECONDS-start))s"
while :; do
  state="$(k get node "$node" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')"
  [[ "$state" == False || "$state" == Unknown ]] && break
  (( SECONDS-start < 120 )) || die "NotReady timeout."
  sleep 2
done
echo "Stop to NotReady: $((SECONDS-start))s"
start=$SECONDS
docker start "$node" >/dev/null
echo "Docker start: $((SECONDS-start))s"
NODE="$node" python3 -c 'import os; from optimizer.actions.nodes import start_node; start_node(os.environ["NODE"])'
echo "Fresh Ready: $((SECONDS-start))s"
k uncordon "$node"
trap - EXIT INT TERM
bash infra/scripts/test-infra.sh
