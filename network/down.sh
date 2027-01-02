#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT/network"

echo "======================================"
echo " GREEN NETDEVOPS - NETWORK SHUTDOWN"
echo "======================================"

sudo -n docker info >/dev/null

active=$(sudo -n docker ps -q \
    --filter name=green-iperf)

if [[ -n "$active" ]]; then
    echo "[ERROR] Active traffic detected"
    echo "Stop traffic experiments first"
    exit 1
fi

stop_service() {
    local service="$1"
    local module="$2"
    local port="$3"
    local file=".runtime/$service.pid"

    if [[ ! -f "$file" ]]; then
        echo "[INFO] No managed PID for $service"
        return
    fi

    local pid
    pid=$(cat "$file")

    if [[ ! "$pid" =~ ^[1-9][0-9]*$ ]]; then
        echo "[ERROR] Invalid PID"
        exit 1
    fi

    if ! kill -0 "$pid" 2>/dev/null; then
        rm -f "$file"
        return
    fi

    if [[ "$(readlink "/proc/$pid/cwd")" != "$ROOT/network" ]]; then
        echo "[ERROR] Unexpected process directory"
        exit 1
    fi

    mapfile -d '' -t args < "/proc/$pid/cmdline"

    if [[ "${args[0]:-}" != "$ROOT/network/api/.venv/bin/python" ||
          "${args[1]:-}" != "-m" ||
          "${args[2]:-}" != "uvicorn" ||
          "${args[3]:-}" != "$module:app" ||
          "${args[5]:-}" != "${4:-$service}" ||
          "${args[9]:-}" != "$port" ]]; then

        echo "[ERROR] Process identity mismatch"
        exit 1
    fi

    echo "Stopping $service..."

    kill -TERM "$pid"

    for i in {1..30}
    do
        if ! kill -0 "$pid" 2>/dev/null; then
            rm -f "$file"
            echo "[OK] $service stopped"
            return
        fi

        sleep 0.5
    done

    echo "[ERROR] Service still running"
    exit 1
}

stop_service gateway metrics_gateway 9108 exporters
stop_service exporters network_metrics 9108
stop_service api main 8080

if [[ -f .runtime/mesh-created ]]; then

    if [[ -n "$(ss -H -ltn 'sport = :8080 or sport = :9108')" ]]; then
        echo "[ERROR] Network services still listening"
        exit 1
    fi

    sudo -n containerlab destroy \
        -t containerlab/mesh.clab.yml \
        --keep-mgmt-net

    rm -f .runtime/mesh-created

else
    echo "[INFO] Existing laboratory preserved"
fi

echo "======================================"
echo " NETWORK SHUTDOWN PROCEDURE COMPLETED"
echo "======================================"
