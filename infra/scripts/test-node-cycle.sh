#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
export PYTHONPATH="engine/src"
node=k3d-green-agent-2
if [ "$(printenv E5_STANDALONE || true)" != 1 ]; then
  echo "E5 requires an isolated lab before R3 integration. Set E5_STANDALONE=1 only for that case." >&2
  exit 1
fi
if [ "$(kubectl get node "$node" -o jsonpath='{.spec.unschedulable}')" = true ]; then
  echo "Node is already cordoned; check the current state first." >&2
  exit 1
fi
kubectl get pods -A --field-selector "spec.nodeName=$node" -o json | python3 -c '
import json, sys
for pod in json.load(sys.stdin)["items"]:
    meta = pod["metadata"]
    daemon = any(r.get("kind") == "DaemonSet" for r in meta.get("ownerReferences", []))
    if meta.get("labels", {}).get("green/critical") == "true" or (meta["namespace"] in ("kube-system", "monitoring") and not daemon):
        raise SystemExit("Protected workload on candidate: " + meta["name"])
'
recover() {
  if docker start "$node" >/dev/null 2>&1 && kubectl wait --for=condition=Ready "node/$node" --timeout=180s; then
    kubectl uncordon "$node" || true
  else
    echo "Recovery incomplete. Check the node with the team." >&2
  fi
}
trap recover EXIT
trap 'exit 130' INT
start=$SECONDS
kubectl drain "$node" --ignore-daemonsets --delete-emptydir-data --timeout=120s
kubectl -n apps rollout status deployment/web --timeout=180s
kubectl -n apps rollout status deployment/api --timeout=180s
kubectl -n apps rollout status deployment/db --timeout=180s
echo "Drain and application readiness: $((SECONDS-start))s"
start=$SECONDS
python3 -c 'from optimizer.actions.nodes import stop_node; stop_node("k3d-green-agent-2")'
while :; do
  state="$(kubectl get node "$node" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')"
  if [ "$state" = False ] || [ "$state" = Unknown ]; then break; fi
  if (( SECONDS-start > 120 )); then echo "NotReady timeout" >&2; exit 1; fi
  sleep 2
done
echo "Stop to NotReady: $((SECONDS-start))s"
start=$SECONDS
python3 -c 'from optimizer.actions.nodes import start_node; start_node("k3d-green-agent-2")'
echo "Start to fresh Ready: $((SECONDS-start))s"
kubectl uncordon "$node"
trap - EXIT INT
