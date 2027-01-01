#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker kubectl python3 curl
lock_platform
no_pending
assert_cluster
case "${1:-}" in
  --full)
    response="$(curl --fail --silent --show-error --max-time 10 -X POST "${NETWORK_API_URL%/}/links/reset")"
    python3 -c 'import json,sys; p=json.loads(sys.argv[1]); assert p=={"reset":True,"links":4},p' "$response"
    ;;
  --infra-only) ;;
  *) die "Use --full or --infra-only." ;;
esac
export PYTHONPATH="engine/src"
for node in k3d-green-agent-1 k3d-green-agent-2; do
  NODE="$node" python3 -c 'import os; from optimizer.actions.nodes import start_node; start_node(os.environ["NODE"])'
done
wait_nodes
for node in "${NODES[@]}"; do k uncordon "$node"; done
k -n apps delete hpa web api --ignore-not-found
k -n apps delete job -l app=batch --ignore-not-found --wait=true
k -n apps delete job -l app=pgbench --ignore-not-found --wait=true
for workload in deployment/web deployment/api statefulset/db; do
  name="${workload#*/}"
  container="$name"
  replicas=3
  if [[ "$name" == db ]]; then container=postgres; replicas=1; fi
  k -n apps scale "$workload" --replicas="$replicas"
  k -n apps set resources "$workload" -c "$container" --requests=cpu=500m
done
apply_apps
wait_apps
