#!/usr/bin/env bash
# Optional E3 probe; failure is documented, never masked as a zero measurement.
set -euo pipefail
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/green-netdevops.yaml}"
helm --kubeconfig "$KUBECONFIG" --kube-context k3d-green upgrade --install kepler \
  oci://quay.io/sustainable_computing_io/charts/kepler --version 0.11.2 \
  --namespace monitoring --create-namespace --set namespace.create=false \
  --wait --timeout 4m
kubectl --kubeconfig "$KUBECONFIG" --context k3d-green -n monitoring get daemonset,pods -o wide
echo "Verify counter availability in actual pod targets before selecting a physical metric."
