#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker kubectl python3 curl
lock_platform
assert_cluster
[[ ! -e "$(dirname "$DECISION_LOG")/pending-action.json" ]] || die "Pending optimizer transaction: recover before reset."
if [[ "${1:-}" == --full ]]; then
  response="$(curl --fail --silent --show-error --max-time 10 -X POST "${NETWORK_API_URL%/}/links/reset")"
  python3 -c 'import json,sys; p=json.loads(sys.argv[1]); assert p=={"reset":True,"links":4},p' "$response"
elif [[ "${1:-}" != --infra-only ]]; then
  die "Use --full or --infra-only."
fi
# Only use infra-only before network integration; after that use full reset.
for node in k3d-green-agent-1 k3d-green-agent-2; do
  docker start "$node" >/dev/null
done
wait_nodes
for node in "${NODES[@]}"; do k uncordon "$node"; done
# R2 scenario HPAs and jobs use the dedicated apps namespace.
k -n apps delete hpa web api --ignore-not-found
k -n apps delete job -l app=batch --ignore-not-found --wait=true
k -n apps delete job -l app=pgbench --ignore-not-found --wait=true
# Force original requests/replicas even if a controller changed live fields.
for workload in deployment/web deployment/api statefulset/db; do
  name="${workload#*/}"
  k -n apps scale "$workload" --replicas="$([[ "$name" == db ]] && echo 1 || echo 3)"
  container="${name}"
  [[ "$name" != db ]] || container=postgres
  k -n apps set resources "$workload" -c "$container" --requests=cpu=500m
done
apply_apps
# Recreate stateless replicas to avoid keeping a skewed post-drain placement.
k -n apps rollout restart deployment/web deployment/api
wait_apps
echo "Reset complete. Persistent database and optimizer journal preserved."
