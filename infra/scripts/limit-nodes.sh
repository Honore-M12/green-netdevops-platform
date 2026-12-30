#!/usr/bin/env bash
set -euo pipefail
for node in k3d-green-server-0 k3d-green-agent-0 k3d-green-agent-1 k3d-green-agent-2; do
  docker update --cpus 1 --memory 2g --memory-swap 4g "$node"
done
