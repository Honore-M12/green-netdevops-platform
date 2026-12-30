#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
docker build -t green-api:dev apps/api
docker build -t green-batch:dev apps/batch
k3d image import green-api:dev green-batch:dev -c green
kubectl apply -f apps/web.yaml -f apps/api.yaml -f apps/batch.yaml
kubectl -n apps rollout restart deployment/api
if [ -f apps/db.yaml ]; then
  kubectl apply -f apps/db.yaml
else
  echo "PostgreSQL en attente du manifeste validé apps/db.yaml."
fi
kubectl -n apps rollout status deployment/web --timeout=180s
kubectl -n apps rollout status deployment/api --timeout=180s
