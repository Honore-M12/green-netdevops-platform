#!/bin/bash
set -euo pipefail

export KUBECONFIG="$HOME/.kube/e4-test.yaml"

exec > >(tee "$HOME/e6-results.log") 2>&1


PID=$(sudo -n docker inspect -f '{{.State.Pid}}' k3d-e4-test-agent-0)
[[ "$PID" =~ ^[1-9][0-9]*$ ]]

router() {
    sudo -n docker exec clab-e4-router "$@"
}

agent() {
    sudo -n nsenter -t "$PID" -n "$@"
}

restore() {
    router ip link set dev eth1 up
}

SERVER_IP=$(sudo -n docker inspect -f '{{(index .NetworkSettings.Networks "k3d-e4-test").IPAddress}}' k3d-e4-test-server-0)

python3 -c 'import ipaddress, sys; ipaddress.IPv4Address(sys.argv[1])' "$SERVER_IP"

echo "Kubernetes server: $SERVER_IP"

agent ping -I eth0 -c 3 -W 2 "$SERVER_IP"

agent ping -I e4lab0 -c 3 -W 2 10.254.40.1

echo "=== ETAT INITIAL ==="
router ip -br link show eth1
router ping -I eth1 -c 3 -W 2 10.254.40.2
kubectl get nodes

echo "=== DESACTIVATION ==="
trap restore EXIT
trap 'exit 1' INT TERM HUP
router ip link set dev eth1 down
sleep 2

router ip -br link show eth1
router vtysh -c "show interface brief"

echo "=== TEST DE COUPURE ==="
if router ping -I eth1 -c 3 -W 2 10.254.40.2; then
    echo "ERREUR : lien encore accessible"
    exit 1
fi

if agent ping -I e4lab0 -c 3 -W 2 10.254.40.1; then
    echo "ERREUR : lien encore accessible"
    exit 1
fi

echo "=== ATTENTE DE 60 SECONDES ==="
sleep 60

echo "=== VERIFICATION KUBERNETES ==="
kubectl get nodes -o wide
kubectl get pods -A
kubectl get --raw='/readyz'
echo

kubectl wait --for=condition=Ready \
  node/k3d-e4-test-agent-0 \
  node/k3d-e4-test-server-0 \
  --timeout=10s

agent ip route
agent ping -I eth0 -c 3 -W 2 "$SERVER_IP"

echo "=== REACTIVATION ==="
restore
sleep 2
router vtysh -c "show interface brief"

echo "=== RESTAURATION ==="
router ping -I eth1 -c 5 -W 2 10.254.40.2
agent ping -I e4lab0 -c 5 -W 2 10.254.40.1

trap - EXIT INT TERM HUP

kubectl get nodes
kubectl get pods -A

echo "=== VERIFICATION FASTAPI ==="
curl -fsS http://127.0.0.1:8080/links | python3 -m json.tool

echo "=== TEST E6 TERMINE ==="
