#!/usr/bin/env bash
set -euo pipefail

AGENT="k3d-e4-test-agent-0"

PID=$(sudo -n docker inspect \
    -f '{{.State.Pid}}' "$AGENT")

[[ "$PID" =~ ^[1-9][0-9]*$ ]]

echo "Configuring Kubernetes laboratory interface"

sudo -n nsenter -t "$PID" -n \
    ip addr replace 10.254.40.2/30 dev e4lab0

sudo -n nsenter -t "$PID" -n \
    ip link set dev e4lab0 up

echo "Interface configuration"

sudo -n nsenter -t "$PID" -n \
    ip -br addr show e4lab0

echo "Connectivity verification"

sudo -n nsenter -t "$PID" -n \
    ping -I e4lab0 -c 3 -W 2 10.254.40.1

echo "E4 interface configured successfully"
