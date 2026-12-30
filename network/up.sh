#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"
for command in docker containerlab python3 curl sudo; do command -v "$command" >/dev/null || { echo "Missing $command; run network/scripts/install-tools.sh" >&2; exit 1; }; done
ROOT="$(pwd)"
RUNTIME="$ROOT/network/.runtime"
mkdir -p "$RUNTIME"
test -x network/.venv/bin/ansible-playbook || { echo "Install network tools first" >&2; exit 1; }
GATEWAY="$(docker network inspect k3d-green -f '{{(index .IPAM.Config 0).Gateway}}')"
[[ -n "$GATEWAY" ]] || { echo "R1 Docker network missing" >&2; exit 1; }
API_URL="${NETWORK_API_URL:-http://127.0.0.1:8080}"
API_URL="${API_URL%/}"

if [[ ! "$API_URL" =~ ^http://127\.0\.0\.1:([1-9][0-9]{0,4})$ ]]; then
    echo "NETWORK_API_URL must be http://127.0.0.1:<port>" >&2
    exit 1
fi

PORT="${BASH_REMATCH[1]}"

if (( PORT < 1024 || PORT > 65535 )); then
    echo "Invalid API port" >&2
    exit 1
fi

api_ready() {
    curl --noproxy '*' -fsS --max-time 3 "$API_URL/health" |
        python3 -c 'import json,sys; sys.exit(json.load(sys.stdin) != {"status":"ok"})'
}

if [[ -r "$RUNTIME/api.pid" ]]; then
    pid="$(cat "$RUNTIME/api.pid")"

    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null &&
       tr '\0' '\n' < "/proc/$pid/cmdline" | grep -Fxq "$ROOT/network/api/server.py"; then

        if ! grep -Fxq "$PORT" "$RUNTIME/api.port" 2>/dev/null; then
            echo "Network API already running on another port." >&2
            exit 1
        fi

        api_ready
        echo "Network API already running at $API_URL."
        exit 0
    fi
fi

# Reject occupied ports before touching the topology.
python3 - "$PORT" "$GATEWAY" <<'PORTCHECK'
import socket
import sys

for address, port in (("127.0.0.1", int(sys.argv[1])), (sys.argv[2], 9108)):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((address, port))
        except OSError as exc:
            sys.exit(f"Cannot bind {address}:{port}: {exc}")
PORTCHECK

CLAB="$(command -v containerlab)"
TOPO="$ROOT/network/containerlab/topology.yaml"
if docker container inspect clab-green-net-r1 >/dev/null 2>&1; then
    # Do not destroy potentially useful experiment state or silently reuse a partial lab.
    for name in r1 r2 r3 k3d-green-server-0 k3d-green-agent-0 k3d-green-agent-1 k3d-green-agent-2; do
        [[ "$(docker inspect -f '{{.State.Running}}' "clab-green-net-$name")" == true ]] || {
          echo "Partial network lab; use network/down.sh before redeploying." >&2; exit 1;
        }
    done
else
    sudo "$CLAB" deploy -t "$TOPO"
fi
# Verify all routed paths across the actual OSPF mesh before starting the API.
for i in {1..30}; do
    if docker exec clab-green-net-k3d-green-agent-1 ping -I eth1 -c1 -W1 10.50.1.2 >/dev/null 2>&1 &&
       docker exec clab-green-net-k3d-green-agent-2 ping -I eth1 -c1 -W1 10.50.1.2 >/dev/null 2>&1; then break; fi
    sleep 2
done
docker exec clab-green-net-k3d-green-agent-1 ping -I eth1 -c1 -W2 10.50.1.2
docker exec clab-green-net-k3d-green-agent-2 ping -I eth1 -c1 -W2 10.50.1.2
nohup network/.venv/bin/python "$ROOT/network/api/server.py" --metrics-bind "$GATEWAY" --api-port "$PORT" > "$RUNTIME/api.log" 2>&1 &
pid=$!
echo "$pid" > "$RUNTIME/api.pid"
echo "$PORT" > "$RUNTIME/api.port"
for i in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then cat "$RUNTIME/api.log"; exit 1; fi
    if grep -Fq "Control API 127.0.0.1:$PORT," "$RUNTIME/api.log" &&
       api_ready >/dev/null 2>&1 && kill -0 "$pid" 2>/dev/null; then
        echo "Network API ready: $API_URL. Metrics: http://$GATEWAY:9108/metrics"
        exit 0
    fi
    sleep 1
done
cat "$RUNTIME/api.log"
exit 1
