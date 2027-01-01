#!/usr/bin/env bash

set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHON="$ROOT/network/api/.venv/bin/python"

PASSED=0
FAILED=0

check() {
    local description="$1"
    shift

    if "$@" >/dev/null 2>&1; then
        echo "[PASS] $description"
        PASSED=$((PASSED + 1))
    else
        echo "[FAIL] $description"
        FAILED=$((FAILED + 1))
    fi
}

echo "=========================================="
echo " GREEN NETDEVOPS - R3 PLATFORM DIAGNOSTIC"
echo "=========================================="

date -u

echo
echo "=== SYSTEM RESOURCES ==="

free -h
df -h /
nproc

echo
echo "=== REQUIRED TOOLS ==="

check "Docker" sudo -n docker info
check "Containerlab" sudo -n containerlab version
check "Ansible" ansible-playbook --version
check "Python environment" "$PYTHON" --version
check "FastAPI" "$PYTHON" -c "import fastapi"
check "Prometheus Client" "$PYTHON" -c "import prometheus_client"
check "iPerf3 image" sudo -n docker image inspect green-iperf3:1.0

echo
echo "=== CONTAINERLAB NODES ==="

container_running() {
    [[ "$(sudo -n docker inspect \
        -f '{{.State.Running}}' "$1")" == "true" ]]
}

for node in r1 r2 r3 server-0 agent-0 agent-1 agent-2
do
    check "clab-green-$node" \
        container_running "clab-green-$node"
done

echo
echo "=== FRROUTING ==="

for router in r1 r2 r3
do
    check "FRRouting $router" \
        sudo -n docker exec "clab-green-$router" \
        vtysh -c "show version"
done

echo
echo "=== REST API ==="

check "API health" \
    curl -fsS --max-time 5 \
    http://127.0.0.1:8080/health

check "API links" \
    curl -fsS --max-time 5 \
    http://127.0.0.1:8080/links

check "OpenAPI documentation" \
    curl -fsS --max-time 5 \
    http://127.0.0.1:8080/openapi.json

echo
echo "=== PROMETHEUS EXPORTER ==="

check "Exporter health" \
    curl -fsS --max-time 5 \
    http://127.0.0.1:9108/health

check "Exporter metrics" \
    curl -fsS --max-time 15 \
    http://127.0.0.1:9108/metrics

echo
echo "=== NETWORK CONNECTIVITY ==="

check "LINK-S0" sudo -n docker exec \
    clab-green-r1 ping -I eth1 -c 2 -W 2 10.50.1.2

check "LINK-A0" sudo -n docker exec \
    clab-green-r1 ping -I eth2 -c 2 -W 2 10.50.2.2

check "LINK-A1" sudo -n docker exec \
    clab-green-r2 ping -I eth1 -c 2 -W 2 10.50.3.2

check "LINK-A2" sudo -n docker exec \
    clab-green-r3 ping -I eth1 -c 2 -W 2 10.50.4.2

check "R1-R2" sudo -n docker exec \
    clab-green-r1 ping -I eth3 -c 2 -W 2 10.60.1.2

check "R1-R3" sudo -n docker exec \
    clab-green-r1 ping -I eth4 -c 2 -W 2 10.60.2.2

check "R2-R3" sudo -n docker exec \
    clab-green-r2 ping -I eth3 -c 2 -W 2 10.60.3.2

echo
echo "=== AUTOMATION SCRIPTS ==="

check "Traffic generator syntax" \
    bash -n "$ROOT/network/traffic/traffic.sh"

check "Load controller syntax" \
    bash -n "$ROOT/network/traffic/load.sh"

check "Exporter integration syntax" \
    bash -n "$ROOT/network/exporters/test-integration.sh"

echo
echo "=========================================="
echo " R3 GLOBAL DIAGNOSTIC SUMMARY"
echo "=========================================="
echo "Passed : $PASSED"
echo "Failed : $FAILED"
echo "Total  : $((PASSED + FAILED))"
echo "=========================================="

if (( FAILED > 0 )); then
    echo "PLATFORM CHECK FAILED"
    exit 1
fi

echo "ALL PLATFORM CHECKS PASSED"
