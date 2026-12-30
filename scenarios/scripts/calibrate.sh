#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."

export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
export NETWORK_API_URL="${NETWORK_API_URL:-http://127.0.0.1:8180}"
export PROMETHEUS_URL="${PROMETHEUS_URL:-http://localhost:9090}"

RESULTS="$PWD/scenarios/results/calibration/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$RESULTS"

python3 -u network/scripts/traffic.py > "$RESULTS/network.log" 2>&1 &
TRAFFIC_PID=$!

trap 'kill "$TRAFFIC_PID" 2>/dev/null || true; wait "$TRAFFIC_PID" 2>/dev/null || true' EXIT

if [[ $# -eq 0 ]]; then
    set -- 25 40 55
fi

for RATE in "$@"; do
    echo
    echo "=== Calibration: $RATE API + $RATE Web requests/s ==="

    docker run --rm \
        --network host \
        --user "$(id -u):$(id -g)" \
        -e RATE="$RATE" \
        -e K6_NO_USAGE_REPORT=true \
        -v "$PWD/scenarios/load/calibration.js:/test.js:ro" \
        -v "$RESULTS:/results" \
        grafana/k6:1.0.0 run \
        --summary-export="/results/summary-$RATE.json" \
        --out="json=/results/raw-$RATE.json" \
        /test.js 2>&1 | tee "$RESULTS/k6-$RATE.log"

    END=$(date +%s)

    for METRIC in green_node_cpu_utilization green_node_active; do
        curl -fsSG --max-time 10 \
            "$PROMETHEUS_URL/api/v1/query_range" \
            --data-urlencode "query=$METRIC" \
            --data-urlencode "start=$((END - 35))" \
            --data-urlencode "end=$((END - 5))" \
            --data-urlencode "step=15" \
            > "$RESULTS/$METRIC-$RATE.json"
    done

    sleep 10
done

echo
echo "Calibration complete: $RESULTS"
