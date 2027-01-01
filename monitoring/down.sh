#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/green-netdevops.yaml}"
# Preserve the TSDB during normal make down. R1 stops the cluster containers.
# Explicit Helm uninstall is a separate administrative operation.
echo "Monitoring will stop with k3d; release and TSDB retained."
