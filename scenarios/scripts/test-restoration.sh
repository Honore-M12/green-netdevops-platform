#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."

export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
export NETWORK_API_URL="${NETWORK_API_URL:-http://127.0.0.1:8180}"

k() {
    kubectl --context k3d-green "$@"
}

if k -n apps get deployment restore-pressure >/dev/null 2>&1; then
    echo "Test deployment already exists."
    exit 1
fi

cleanup() {
    status=$?
    if [ "$status" -ne 0 ]; then
        k -n apps get pods -l app=restore-pressure -o wide || true
        k -n apps get events --sort-by=.lastTimestamp \
            | grep restore-pressure | tail -n 20 || true
        k -n apps logs -l app=restore-pressure --tail=15 || true
    fi
    k -n apps delete deployment restore-pressure \
        --ignore-not-found --wait=true
}

trap cleanup EXIT

START_TS="$(date +%s)"

wait_restore() {
    python3 - "$START_TS" "$1" <<'PY'
import json
import sys
import time
from datetime import datetime
from pathlib import Path

started = float(sys.argv[1])
target = sys.argv[2]
journal = Path("engine/logs/decisions.jsonl")
deadline = time.monotonic() + 360

print(f"Waiting for automatic restoration of {target}", flush=True)

while time.monotonic() < deadline:
    for line in journal.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue

        if datetime.fromisoformat(e["timestamp"]).timestamp() < started:
            continue

        if e["action"] == "restore_node" and e["target"] == target:
            if e["result"] == "success":
                print(f"PASS: {target} automatically restored", flush=True)
                print(json.dumps(e, indent=2), flush=True)
                sys.exit(0)

            if e["result"] == "failed":
                sys.exit(f"Restoration failed: {e['detail']}")

    time.sleep(5)

sys.exit(f"Timeout waiting for {target}")
PY
}

echo "=== Phase 1: two workers ==="

k apply -f scenarios/load/restore-pressure.yaml

k -n apps rollout status deployment/restore-pressure --timeout=120s

wait_restore k3d-green-agent-1

echo "=== Phase 2: four workers ==="

k -n apps scale deployment restore-pressure --replicas=4

wait_restore k3d-green-agent-2

k -n apps rollout status deployment/restore-pressure --timeout=120s

echo "=== Final nodes ==="
k get nodes

echo "=== Worker distribution ==="
k -n apps get pods -l app=restore-pressure -o wide

echo "=== Network links ==="
curl -fsS "$NETWORK_API_URL/links"
echo

echo "=== Application health ==="
curl -fsS http://127.0.0.1:8082/health
echo

echo "PASS: progressive capacity restoration"
