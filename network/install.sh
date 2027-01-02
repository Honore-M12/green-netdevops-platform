#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "$0")"

ROOT="$PWD"
MODE="${1:---check}"

case "$MODE" in
    --check|--fresh|--install) ;;
    *)
        echo "Usage: install.sh [--check|--fresh|--install]"
        exit 2
        ;;
esac

echo "========================================"
echo " GREEN NETDEVOPS - R3 INSTALLATION"
echo "========================================"

echo "Checking system dependencies..."

for tool in python3 sudo docker containerlab ansible-doc curl ip ss
do
    if ! command -v "$tool" >/dev/null; then
        echo "[ERROR] Missing dependency: $tool"
        exit 1
    fi

    echo "[OK] $tool"
done

/usr/bin/ansible-playbook --version >/dev/null

ansible-doc -t callback ansible.posix.json |
    grep -i 'ansible.posix.json' >/dev/null

echo "[OK] Ansible JSON callback"

sudo -n docker info >/dev/null
sudo -n containerlab version >/dev/null

echo "[OK] Docker daemon"
echo "[OK] Containerlab"

ENVDIR="$ROOT/api/.venv"

if [[ "$MODE" == "--fresh" ]]; then

    TMP=$(mktemp -d)

    trap 'rm -rf -- "$TMP"' EXIT

    ENVDIR="$TMP/venv"

    echo "Testing isolated Python installation..."
fi

PY="$ENVDIR/bin/python"

if [[ "$MODE" != "--check" && ! -e "$ENVDIR" ]]; then

    echo "Creating Python environment..."

    python3 -m venv "$ENVDIR"

    "$PY" -m pip install \
        -r api/requirements.txt \
        -r exporters/requirements.txt
fi

if [[ ! -x "$PY" ]]; then
    echo "[ERROR] Missing Python environment"
    exit 1
fi

echo "Checking Python dependencies..."

"$PY" -m pip check

"$PY" - <<'PY'
from importlib.metadata import version
from pathlib import Path

for path in (
    "api/requirements.txt",
    "exporters/requirements.txt",
):
    for line in Path(path).read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue

        name, expected = line.strip().split("==")
        actual = version(name)

        if actual != expected:
            raise SystemExit(
                f"{name}: expected {expected}, found {actual}"
            )

import fastapi
import httpx
import yaml
import prometheus_client
import uvicorn

print("[OK] Python packages and versions")
PY

IMAGE="green-iperf3:1.0"

if ! sudo -n docker image inspect \
    "$IMAGE" >/dev/null 2>&1; then

    if [[ "$MODE" != "--install" ]]; then
        echo "[ERROR] Missing iPerf3 image"
        exit 1
    fi

    echo "Building iPerf3 Docker image..."

    sudo -n docker build -t "$IMAGE" traffic/
fi

echo "[OK] iPerf3 Docker image"

echo "Running API unit tests..."

(
    cd api
    "$PY" -m pytest -q tests/
)

echo "Running exporter unit tests..."

(
    cd exporters
    "$PY" -m pytest -q tests/
)

echo "========================================"
echo " R3 INSTALLATION VALIDATION PASSED"
echo "========================================"
