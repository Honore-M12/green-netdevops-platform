#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

cd "$ROOT"

export PATH="$ROOT/network/api/.venv/bin:$PATH"

API="http://127.0.0.1:8080"
EXPORTER="http://127.0.0.1:9108"
TRAFFIC="$ROOT/network/traffic/traffic.sh"

RESULTS="$HOME/r3-results"
mkdir -p "$RESULTS"

LOG="$RESULTS/demo-r3-$(date -u +%Y%m%d-%H%M%S).log"

exec > >(tee "$LOG") 2>&1

traffic_started=0
link_test_started=0

section() {
    echo
    echo "=============================================="
    echo "$1"
    echo "=============================================="
    sleep 2
}

cleanup() {
    if [[ "$traffic_started" == 1 ]]; then
        "$TRAFFIC" stop LINK-A2 || true
    fi

    if [[ "$link_test_started" == 1 ]]; then
        curl -fsS --max-time 15 -X POST \
            "$API/links/LINK-A2/enable" ||
            sudo -n docker exec clab-green-r3 \
            ip link set dev eth1 up ||
            echo "[WARNING] Manual restoration required"
    fi
}

trap cleanup EXIT
trap 'exit 1' INT TERM HUP

echo "=============================================="
echo "       GREEN NETDEVOPS PLATFORM"
echo "       R3 NETWORK AUTOMATION DEMO"
echo "       AMINE LAGHAOUT"
echo "       ENSA MARRAKECH - RSSP"
echo "=============================================="

date -u

section "STEP 1 - PLATFORM DIAGNOSTIC"

bash network/tests/check-platform.sh

active=$(sudo -n docker ps -q --filter name=green-iperf)

if [[ -n "$active" ]]; then
    echo "[ERROR] Existing iPerf3 experiment detected"
    exit 1
fi

section "STEP 2 - NETWORK TOPOLOGY"

sudo -n containerlab inspect \
    -t network/containerlab/mesh.clab.yml

section "STEP 3 - NETWORK API"

curl -fsS --max-time 10 "$API/links" \
    | python -m json.tool

section "STEP 4 - INITIAL NETWORK METRICS"

curl -fsS --max-time 15 "$EXPORTER/metrics" \
    | grep '^network_interface_status'

section "STEP 5 - GENERATE 50 MBIT/S TRAFFIC"

"$TRAFFIC" start LINK-A2 50 60

traffic_started=1

sleep 3

"$TRAFFIC" status LINK-A2

curl -fsS --max-time 15 "$EXPORTER/metrics" \
    > /dev/null

section "STEP 6 - REAL TIME THROUGHPUT"

for i in 1 2 3
do
    sleep 5

    echo "Measurement $i"

    curl -fsS --max-time 15 "$EXPORTER/metrics" |
    python -c '
import sys
from prometheus_client.parser import text_string_to_metric_families

rates = {}

for family in text_string_to_metric_families(sys.stdin.read()):
    for sample in family.samples:
        if sample.name == "network_interface_bytes_per_second":
            link = sample.labels["link_id"]
            rates[link] = sample.value * 8 / 1000000

for link, value in rates.items():
    print(f"{link}: {value:.3f} Mbit/s")

if not 45 <= rates["LINK-A2"] <= 55:
    raise SystemExit("Unexpected throughput")

print("[PASS] Traffic measurement validated")
'
done

section "STEP 7 - STOP NETWORK TRAFFIC"

"$TRAFFIC" stop LINK-A2

traffic_started=0

sleep 3

"$TRAFFIC" status LINK-A2

curl -fsS --max-time 15 "$EXPORTER/metrics" \
    > /dev/null

sleep 5

curl -fsS --max-time 15 "$EXPORTER/metrics" |
python -c '
import sys
from prometheus_client.parser import text_string_to_metric_families

for family in text_string_to_metric_families(sys.stdin.read()):
    for sample in family.samples:
        if (
            sample.name == "network_interface_bytes_per_second"
            and sample.labels["link_id"] == "LINK-A2"
        ):
            rate = sample.value * 8 / 1000000
            print(f"LINK-A2: {rate:.4f} Mbit/s")

            if not 0 <= rate < 0.1:
                raise SystemExit("LINK-A2 is still active")

            print("[PASS] LINK-A2 is idle")
            sys.exit(0)

raise SystemExit("Missing LINK-A2 metric")
'

section "STEP 8 - NETWORK OPTIMIZATION SIMULATION"

link_test_started=1

bash network/exporters/test-integration.sh

link_test_started=0

section "STEP 9 - FINAL CONNECTIVITY VALIDATION"

bash network/tests/test-mesh.sh

section "STEP 10 - FINAL NETWORK STATUS"

curl -fsS --max-time 10 "$API/links" \
    | python -m json.tool

curl -fsS --max-time 15 "$EXPORTER/metrics" \
    | grep '^network_interface_status'

echo
echo "=============================================="
echo "       R3 DEMONSTRATION COMPLETED"
echo "=============================================="
echo "[PASS] Platform diagnostic"
echo "[PASS] Network topology"
echo "[PASS] Traffic generation"
echo "[PASS] Throughput monitoring"
echo "[PASS] Idle link detection"
echo "[PASS] Interface shutdown"
echo "[PASS] Interface restoration"
echo "[PASS] Final connectivity"
echo "=============================================="

echo "Results saved in $LOG"

date -u
