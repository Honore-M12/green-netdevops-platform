#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT/network"

echo "======================================"
echo " GREEN NETDEVOPS - NETWORK STARTUP"
echo "======================================"

mkdir -p .runtime

sudo -n docker info >/dev/null

command -v containerlab >/dev/null

if [[ ! -x api/.venv/bin/python ]]; then
    echo "[ERROR] Missing Python environment"
    exit 1
fi

if [[ "${NETWORK_API_URL:-http://127.0.0.1:8080}" != "http://127.0.0.1:8080" ]]; then
    echo "[ERROR] This laboratory currently requires port 8080"
    exit 1
fi

existing=$(sudo -n docker ps -a \
    --filter "name=clab-green-" \
    --format '{{.Names}}')

if [[ -z "$existing" ]]; then

    echo "Deploying network topology..."

    (
        cd containerlab

        sudo -n containerlab deploy \
            -t mesh.clab.yml
    )

    touch .runtime/mesh-created

else

    echo "[INFO] Existing laboratory detected"

fi

# R1 Kubernetes integration

if [[ "${K3D_CLUSTER_NAME:-}" == "green" ]]; then

    if [[ -n "${R3_K3D_NETWORK:-}" &&
          "$R3_K3D_NETWORK" != "k3d-green" ]]; then

        echo "[ERROR] Conflicting Kubernetes network"
        exit 1
    fi

    echo "[INFO] R1 collective cluster detected"

    if ! sudo -n docker network inspect \
        k3d-green >/dev/null 2>&1; then

        echo "[ERROR] Missing k3d-green network"
        exit 1
    fi

    export R3_K3D_NETWORK="k3d-green"

elif [[ "${R3_K3D_NETWORK:-}" == "k3d-e4-test" ]]; then

    echo "[INFO] Independent E4 laboratory detected"

else

    echo "[INFO] Standalone network mode"

fi

bash scripts/start-platform.sh

echo "======================================"
echo " NETWORK COMPONENT READY"
echo "======================================"
