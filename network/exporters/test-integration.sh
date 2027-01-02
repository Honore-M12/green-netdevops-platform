#!/usr/bin/env bash
set -euo pipefail

API="http://127.0.0.1:8080"
EXPORTER="http://127.0.0.1:9108"

restore() {
    echo "Restoring LINK-A2..."
    curl -fsS --max-time 15 -X POST \
        "$API/links/LINK-A2/enable" ||
        sudo -n docker exec clab-green-r3 \
        ip link set dev eth1 up
    echo
}

check_metrics() {
    curl -fsS --max-time 20 "$EXPORTER/metrics" |
    python -c '
import sys
from prometheus_client.parser import text_string_to_metric_families

expected = {
    "LINK-S0": 1,
    "LINK-A0": 1,
    "LINK-A1": 1,
    "LINK-A2": int(sys.argv[1]),
}

actual = {}

for family in text_string_to_metric_families(sys.stdin.read()):
    for sample in family.samples:
        if sample.name == "network_interface_status":
            actual[sample.labels["link_id"]] = sample.value

for link, value in actual.items():
    print(f"{link} = {value}")

if actual != expected:
    raise SystemExit(f"FAIL: expected {expected}")

print("[PASS] Metrics validated")
' "$1"
}

echo "=== INITIAL STATE ==="
check_metrics 1

trap restore EXIT
trap 'exit 1' INT TERM HUP

echo "=== DISABLE LINK-A2 ==="

curl -fsS --max-time 15 -X POST \
    "$API/links/LINK-A2/disable"

echo
sleep 2

echo "=== VERIFY DOWN STATE ==="

sudo -n docker exec clab-green-r3 \
    ip -br link show eth1

check_metrics 0

echo "=== VERIFY OTHER LINKS ==="

sudo -n docker exec clab-green-r1 \
    ping -I eth1 -c 3 -W 2 10.50.1.2

sudo -n docker exec clab-green-r1 \
    ping -I eth2 -c 3 -W 2 10.50.2.2

sudo -n docker exec clab-green-r2 \
    ping -I eth1 -c 3 -W 2 10.50.3.2

echo "=== ENABLE LINK-A2 ==="

restore
sleep 2

echo "=== VERIFY UP STATE ==="

check_metrics 1

sudo -n docker exec clab-green-r3 \
    ping -I eth1 -c 3 -W 2 10.50.4.2

trap - EXIT INT TERM HUP

echo "================================"
echo "EXPORTER INTEGRATION TEST PASSED"
echo "================================"
