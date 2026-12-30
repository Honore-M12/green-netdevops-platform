#!/usr/bin/env bash
# Intentional isolated test of a temporary interface on agent-2 only.
# Requires R1 validated, all workloads Ready and optimizer stopped.
source "$(dirname "$0")/../../infra/scripts/common.sh"
export PATH="$HOME/.local/bin:$PATH"
require containerlab docker kubectl python3 sudo
lock_platform
assert_cluster
wait_nodes
wait_apps
node=k3d-green-agent-2
clab="$(command -v containerlab)"
topo="$(pwd)/network/containerlab/e4-probe.yaml"
mkdir -p network/.runtime
[[ ! -e "$(dirname "$DECISION_LOG")/pending-action.json" ]] || die "Pending optimizer transaction."
if docker exec "$node" ip link show dev greenlab0 >/dev/null 2>&1; then
  die "The E4 probe interface already exists; inspect the previous trial."
fi
cordoned=false
deployed=false
cleanup() {
  if [[ "$cordoned" == true ]]; then
    if docker start "$node" >/dev/null && k wait --for=condition=Ready "node/$node" --timeout=180s; then
      k uncordon "$node" || true
    else
      echo "E4 recovery incomplete; inspect node before continuing." >&2
    fi
  fi
  if [[ "$deployed" == true ]]; then
    sudo "$clab" destroy -t "$topo" --cleanup || echo "E4 probe cleanup needs inspection." >&2
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
docker image inspect green-network-client:local >/dev/null
deployed=true
if ! sudo "$clab" deploy -t "$topo"; then
  echo "E4 direct attachment deploy failed. Use contractual proxy topology." | tee network/.runtime/e4-result.txt
  exit 0
fi
if ! docker exec clab-green-e4-probe ping -c 2 -W 2 10.50.4.2; then
  echo "E4 attachment failed connectivity check. Use contractual proxy topology." | tee network/.runtime/e4-result.txt
  exit 0
fi
echo "E4: direct k3d attachment ping passed."
cordoned=true
k drain "$node" --ignore-daemonsets --delete-emptydir-data --timeout=120s
wait_apps
export PYTHONPATH="engine/src${PYTHONPATH:+:$PYTHONPATH}"
python3 -c 'from optimizer.actions.nodes import stop_node; stop_node("k3d-green-agent-2")'
# Probe the router-side veth while the Docker node is stopped.
if docker exec clab-green-e4-probe ip -j link show dev eth1 > network/.runtime/e4-stopped-link.json 2>/dev/null; then
  docker exec clab-green-e4-probe ip link set dev eth1 up || true
  docker exec clab-green-e4-probe ip -j link show dev eth1 > network/.runtime/e4-stopped-link.json
  if python3 -c 'import json,sys; r=json.load(open(sys.argv[1]))[0]; sys.exit(0 if "LOWER_UP" in r["flags"] else 1)' network/.runtime/e4-stopped-link.json; then
    echo "E4 router-side carrier unexpectedly survived; inspect before claiming a direct-link fallback." | tee network/.runtime/e4-result.txt
  else
    echo "E4 veth carrier lost while attached k3d node stopped; cannot verify link up before Docker start." | tee network/.runtime/e4-result.txt
  fi
else
  echo "E4 router-side veth disappeared when Docker node stopped; contractual proxy fallback required." | tee network/.runtime/e4-result.txt
fi
python3 -c 'from optimizer.actions.nodes import start_node; start_node("k3d-green-agent-2")'
k uncordon "$node"
cordoned=false
wait_apps
echo "E4: Kubernetes node restored and application rollouts healthy."
