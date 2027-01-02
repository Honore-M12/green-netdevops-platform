#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

py="$PWD/api/.venv/bin/python"

export PATH="$(dirname "$py"):$PATH"

logs="$HOME/r3-results"

mkdir -p "$logs"
mkdir -p .runtime

echo "======================================"
echo " GREEN NETDEVOPS - PLATFORM STARTUP"
echo "======================================"

echo "Checking Python dependencies..."

"$py" -c 'import fastapi, uvicorn, yaml, prometheus_client'

echo "Checking Docker..."

sudo -n docker info >/dev/null

mesh_present() {
    local node iface

    for node in r1 r2 r3 server-0 agent-0 agent-1 agent-2
    do
        sudo -n docker exec "clab-green-$node" \
            ip link show eth1 >/dev/null || return 1
    done

    for node in r1 r2 r3
    do
        for iface in eth2 eth3
        do
            sudo -n docker exec "clab-green-$node" \
                ip link show "$iface" >/dev/null || return 1
        done
    done

    sudo -n docker exec clab-green-r1 \
        ip link show eth4 >/dev/null
}

echo "Checking Containerlab interfaces..."

if ! mesh_present; then

    if [[ ${1:-} != --repair-mesh ]]; then
        echo "[WARNING] Mesh interfaces missing"
        echo "Check the lab before using --repair-mesh"
        exit 1
    fi

    active=$(sudo -n docker ps -q --filter name=green-iperf)

    if [[ -n "$active" ]]; then
        echo "[ERROR] Active iPerf3 traffic detected"
        exit 1
    fi

    echo "Redeploying green mesh..."

    (
        cd containerlab

        sudo -n containerlab redeploy \
            -t mesh.clab.yml \
            --keep-mgmt-net
    )

    mesh_present
fi

echo "[OK] Mesh interfaces detected"

service_up() {
    local dir=$1
    local app=$2
    local port=$3
    local pid

    local url="http://127.0.0.1:$port/health"
    local log="$logs/$dir.log"

    if curl -fs --max-time 3 "$url" >/dev/null; then
        echo "[OK] $dir already running on port $port"
        return
    fi

    local sockets

    sockets=$(ss -H -ltn "sport = :$port")

    if [[ -n "$sockets" ]]; then
        echo "[ERROR] Port $port occupied"
        exit 1
    fi

    echo "Starting $dir..."

    nohup "$py" -m uvicorn "$app:app" \
        --app-dir "$dir" \
        --host 127.0.0.1 \
        --port "$port" \
        </dev/null >>"$log" 2>&1 &

    pid=$!
    echo "$pid" > ".runtime/$dir.pid"

    for i in {1..15}
    do
        sleep 1

        kill -0 "$pid" 2>/dev/null || break

        if curl -fs --max-time 2 "$url" >/dev/null; then
            echo "[OK] $dir started on port $port"
            return
        fi
    done

    echo "[ERROR] Failed to start $dir"

    tail -20 "$log"

    exit 1
}

service_up api main 8080

service_up exporters network_metrics 9108

echo "Running global diagnostic..."

bash tests/check-platform.sh

echo "======================================"
echo " GREEN NETDEVOPS R3 PLATFORM READY"
echo "======================================"
echo "API      : http://127.0.0.1:8080"
echo "Swagger  : http://127.0.0.1:8080/docs"
echo "Exporter : http://127.0.0.1:9108/metrics"
echo "======================================"
