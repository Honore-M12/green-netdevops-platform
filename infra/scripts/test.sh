#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG="$HOME/.kube/green-netdevops.yaml"
kubectl get nodes -L green/protected
kubectl -n apps get pods -o wide
kubectl -n apps get services,cronjobs
kubectl -n apps rollout status deployment/web --timeout=30s
kubectl -n apps rollout status deployment/api --timeout=30s
kubectl -n apps rollout status deployment/db --timeout=30s
curl --fail --silent --show-error http://127.0.0.1:8081/
curl --fail --silent --show-error http://127.0.0.1:8082/health
curl --fail --silent --show-error 'http://127.0.0.1:8082/work?ms=50'
python3 -m unittest discover -s infra/tests -p 'test_*.py'
