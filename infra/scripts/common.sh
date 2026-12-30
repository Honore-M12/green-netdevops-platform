#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export K3D_CLUSTER_NAME="${K3D_CLUSTER_NAME:-green}"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/green-netdevops.yaml}"
export DECISION_LOG="${DECISION_LOG:-engine/logs/decisions.jsonl}"
export NETWORK_API_URL="${NETWORK_API_URL:-http://127.0.0.1:8080}"
NODES=(k3d-green-server-0 k3d-green-agent-0 k3d-green-agent-1 k3d-green-agent-2)
die() { echo "ERROR: $*" >&2; exit 1; }
[[ "$K3D_CLUSTER_NAME" == green ]] || die "Contract cluster name must be green."
require() { for cmd in "$@"; do command -v "$cmd" >/dev/null || die "Missing command: $cmd"; done; }
k() { kubectl --kubeconfig "$KUBECONFIG" --context k3d-green "$@"; }
lock_platform() {
  require flock
  mkdir -p "$(dirname "$DECISION_LOG")"
  exec 9>"$(dirname "$DECISION_LOG")/optimizer.lock"
  flock -n 9 || die "Stop the optimizer or other platform operation first."
}
assert_cluster() {
  local actual expected
  actual="$(k get nodes -o name | sort)"
  expected="$(printf 'node/%s\n' "${NODES[@]}" | sort)"
  [[ "$actual" == "$expected" ]] || die "Unexpected node inventory; refusing to alter cluster."
}
wait_nodes() {
  for node in "${NODES[@]}"; do k wait --for=condition=Ready "node/$node" --timeout=300s; done
}
wait_apps() {
  k -n apps rollout status deployment/web --timeout=300s
  k -n apps rollout status deployment/api --timeout=300s
  k -n apps rollout status statefulset/db --timeout=300s
}
apply_apps() {
  k apply -f apps/namespace.yaml
  if ! k -n apps get secret db-auth >/dev/null 2>&1; then
    # Generate within the lab; never commit a database password.
    python3 -c 'import json,secrets; print(json.dumps({"apiVersion":"v1","kind":"Secret","metadata":{"name":"db-auth","namespace":"apps"},"stringData":{"password":secrets.token_hex(24)}}))' | k create -f -
  fi
  for manifest in apps/{web,api}/deployment.yaml apps/db/postgresql.yaml apps/batch/cronjob.yaml; do
    k apply -f "$manifest"
  done
  wait_apps
}
