#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
mkdir -p "$HOME/.kube"
if docker container inspect k3d-green-server-0 >/dev/null 2>&1; then
  if [ "$(docker inspect --format '{{.State.Running}}' k3d-green-server-0)" = true ]; then
    for node in k3d-green-agent-0 k3d-green-agent-1 k3d-green-agent-2; do
      if [ "$(docker inspect --format '{{.State.Running}}' "$node")" != true ]; then
        echo "Cluster partiellement arrêté. Vérifier l'état avec l'équipe avant de poursuivre." >&2
        exit 1
      fi
    done
  else
    k3d cluster start green
  fi
else
  k3d cluster create --config infra/k3d/cluster.yaml
fi
k3d kubeconfig get green > "$KUBECONFIG"
bash infra/scripts/limit-nodes.sh
kubectl wait --for=condition=Ready nodes --all --timeout=180s
kubectl label node k3d-green-server-0 k3d-green-agent-0 green/protected=true --overwrite
kubectl create namespace apps --dry-run=client -o yaml | kubectl apply -f -
bash infra/scripts/deploy-apps.sh
bash infra/scripts/integrate.sh
echo "Cluster minimal prêt. Voir les étapes d'intégration R2/R3 dans le guide."
