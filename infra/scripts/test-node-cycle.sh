#!/usr/bin/env bash
# Standalone, intentional R1 E5 experiment. Run before R3 integration.
source "$(dirname "$0")/common.sh"
require docker kubectl python3
lock_platform
assert_cluster
node=k3d-green-agent-2
export PYTHONPATH="engine/src${PYTHONPATH:+:$PYTHONPATH}"
[[ ! -e "$(dirname "$DECISION_LOG")/pending-action.json" ]] || die "Pending optimizer transaction."
recover() {
  if docker start "$node" >/dev/null 2>&1 && k wait --for=condition=Ready "node/$node" --timeout=180s; then
    k uncordon "$node" || true
  else
    echo "Recovery incomplete: inspect $node manually." >&2
  fi
}
trap recover EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
start=$SECONDS
k drain "$node" --ignore-daemonsets --delete-emptydir-data --timeout=120s
wait_apps
echo "E5 drain + app readiness: $((SECONDS-start))s"
start=$SECONDS
python3 -c 'from optimizer.actions.nodes import stop_node; stop_node("k3d-green-agent-2")'
echo "E5 Docker stop: $((SECONDS-start))s"
while :; do
  status="$(k get node "$node" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')"
  [[ "$status" == False || "$status" == Unknown ]] && break
  (( SECONDS - start < 120 )) || die "No NotReady transition within 120s."
  sleep 2
done
echo "E5 stop to NotReady: $((SECONDS-start))s"
start=$SECONDS
python3 -c 'from optimizer.actions.nodes import start_node; start_node("k3d-green-agent-2")'
echo "E5 start to fresh Ready: $((SECONDS-start))s"
k uncordon "$node"
trap - EXIT INT TERM
bash infra/scripts/test-infra.sh
