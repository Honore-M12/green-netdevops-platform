#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker k3d kubectl python3 curl
lock_platform
no_pending
[[ "$K3D_CLUSTER_NAME" == green ]] || die "Expected cluster green."
python3 - <<'PY'
import json, subprocess
v = json.loads(subprocess.check_output(["kubectl", "version", "--client", "-o", "json"]))["clientVersion"]
if int(v["major"]) != 1 or abs(int(v["minor"].rstrip("+")) - 35) > 1:
    raise SystemExit("kubectl 1.34–1.36 required.")
PY
if docker container inspect k3d-green-server-0 >/dev/null 2>&1; then
  running=0
  for node in "${NODES[@]}"; do
    state="$(docker inspect --format '{{.State.Running}}' "$node")"
    if [[ "$state" == true ]]; then running=$((running+1)); fi
  done
  if [[ "$running" == 0 ]]; then
    k3d cluster start green
  elif [[ "$running" != 4 ]]; then
    die "Partially stopped cluster; coordinate recovery first."
  fi
else
  k3d cluster create --config infra/k3d/cluster.yaml
fi
mkdir -p "$(dirname "$KUBECONFIG")"
k3d kubeconfig get green > "$KUBECONFIG"
wait_nodes
assert_cluster
bash infra/scripts/limit-nodes.sh
k label node k3d-green-server-0 k3d-green-agent-0 green/protected=true --overwrite
for node in k3d-green-agent-1 k3d-green-agent-2; do
  k patch node "$node" --type=merge -p '{"metadata":{"labels":{"green/protected":null}}}'
done
for deployment in coredns metrics-server local-path-provisioner; do
  k -n kube-system get deployment "$deployment" >/dev/null
  k -n kube-system patch deployment "$deployment" --type=merge \
    -p '{"spec":{"template":{"spec":{"nodeSelector":{"green/protected":"true"}}}}}'
  k -n kube-system rollout status "deployment/$deployment" --timeout=300s
done
bash infra/scripts/deploy-apps.sh
