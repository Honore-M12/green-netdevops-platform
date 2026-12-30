#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
curl --fail --silent --show-error --max-time 10 -X POST http://127.0.0.1:8080/links/reset
echo
k3d cluster start green
kubectl wait --for=condition=Ready nodes --all --timeout=180s
for node in k3d-green-server-0 k3d-green-agent-0 k3d-green-agent-1 k3d-green-agent-2; do
  kubectl uncordon "$node"
done
bash infra/scripts/deploy-apps.sh
