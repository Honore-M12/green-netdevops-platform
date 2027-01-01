#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker k3d kubectl python3 curl
lock_platform
docker info >/dev/null
# Do not operate with an unsupported kubectl/client combination.
python3 - <<'PY'
import json, subprocess
v = json.loads(subprocess.check_output(["kubectl", "version", "--client", "-o", "json"]))["clientVersion"]
if int(v["major"]) != 1 or abs(int(v["minor"].rstrip("+")) - 35) > 1:
    raise SystemExit("Use kubectl 1.34, 1.35 or 1.36 for the pinned k3s 1.35 server.")
PY
if docker container inspect k3d-green-server-0 >/dev/null 2>&1; then
  if [[ "$(docker inspect --format '{{.State.Running}}' k3d-green-server-0)" == true ]]; then
    for node in "${NODES[@]}"; do
      [[ "$(docker inspect --format '{{.State.Running}}' "$node")" == true ]] || die "Optimized/partial cluster: use the appropriate reset or recovery first."
    done
  else
    k3d cluster start green
  fi
else
  k3d cluster create --config infra/k3d/cluster.yaml
fi
mkdir -p "$(dirname "$KUBECONFIG")"
tmp="$(mktemp "$(dirname "$KUBECONFIG")/.green-kubeconfig.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
k3d kubeconfig get green > "$tmp"
chmod 600 "$tmp"
mv -f "$tmp" "$KUBECONFIG"
wait_nodes
assert_cluster
bash infra/scripts/limit-nodes.sh
k label node k3d-green-server-0 k3d-green-agent-0 green/protected=true --overwrite
for node in k3d-green-agent-1 k3d-green-agent-2; do
  k patch node "$node" --type=merge -p '{"metadata":{"labels":{"green/protected":null}}}'
done
# Keep non-DaemonSet system services out of candidates for consolidation.
for deployment in coredns metrics-server local-path-provisioner; do
  k -n kube-system get deployment "$deployment" >/dev/null
  k -n kube-system patch deployment "$deployment" --type=merge \
    -p '{"spec":{"template":{"spec":{"nodeSelector":{"green/protected":"true"}}}}}'
  k -n kube-system rollout status "deployment/$deployment" --timeout=300s
done
docker build -t green-api:local apps/api
docker build -t green-batch:local apps/batch
k3d image import green-api:local green-batch:local --cluster green
apply_apps
echo "Infrastructure ready. Run make test-infra."
