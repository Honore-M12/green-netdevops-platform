#!/usr/bin/env bash

set -euo pipefail

IMAGE="green-iperf3:1.0"
ACTION="${1:-}"
LINK="${2:-}"
RATE="${3:-}"
DURATION="${4:-60}"

docker_cmd() {
    sudo -n docker "$@"
}

usage() {
    echo "Usage:"
    echo "  ./traffic.sh start LINK-A2 10 [duration]"
    echo "  ./traffic.sh stop LINK-A2"
    echo "  ./traffic.sh status LINK-A2"
    echo "Available links: LINK-S0 LINK-A0 LINK-A1 LINK-A2"
    exit 1
}

case "$LINK" in
    LINK-S0)
        ROUTER="clab-green-r1"
        NODE="clab-green-server-0"
        SERVER_IP="10.50.1.1"
        CLIENT_IP="10.50.1.2"
        PORT=5201
        ;;
    LINK-A0)
        ROUTER="clab-green-r1"
        NODE="clab-green-agent-0"
        SERVER_IP="10.50.2.1"
        CLIENT_IP="10.50.2.2"
        PORT=5202
        ;;
    LINK-A1)
        ROUTER="clab-green-r2"
        NODE="clab-green-agent-1"
        SERVER_IP="10.50.3.1"
        CLIENT_IP="10.50.3.2"
        PORT=5203
        ;;
    LINK-A2)
        ROUTER="clab-green-r3"
        NODE="clab-green-agent-2"
        SERVER_IP="10.50.4.1"
        CLIENT_IP="10.50.4.2"
        PORT=5204
        ;;
    *)
        echo "Unknown link: $LINK"
        usage
        ;;
esac

ID="${LINK,,}"
SERVER="green-iperf-server-${ID}"
CLIENT="green-iperf-client-${ID}"

running() {
    [[ "$(docker_cmd inspect \
        -f '{{.State.Running}}' "$1" 2>/dev/null || true)" == "true" ]]
}

stop_traffic() {
    for container in "$CLIENT" "$SERVER"; do
        if running "$container"; then
            docker_cmd stop -t 3 "$container" >/dev/null
        fi
    done

    echo "[OK] Traffic stopped on $LINK"
}

start_traffic() {
    if ! [[ "$RATE" =~ ^([1-9][0-9]?|100)$ ]]; then
        echo "Rate must be between 1 and 100 Mbit/s"
        exit 1
    fi

    if ! [[ "$DURATION" =~ ^[1-9][0-9]{0,3}$ ]] ||
       (( DURATION > 3600 )); then
        echo "Duration must be between 1 and 3600 seconds"
        exit 1
    fi

    docker_cmd image inspect "$IMAGE" >/dev/null

    if running "$CLIENT"; then
        echo "[INFO] Traffic already running on $LINK"
        echo "Stop existing traffic before changing the rate"
        exit 1
    fi

    if running "$SERVER"; then
        docker_cmd stop -t 3 "$SERVER" >/dev/null
    fi

    echo "Checking connectivity on $LINK..."

    docker_cmd exec "$NODE" \
        ping -I eth1 -c 1 -W 2 "$SERVER_IP" >/dev/null

    echo "Starting iPerf3 server..."

    docker_cmd run -d --rm \
        --name "$SERVER" \
        --network "container:$ROUTER" \
        "$IMAGE" \
        -s -1 \
        --idle-timeout 20 \
        -B "$SERVER_IP" \
        -p "$PORT" >/dev/null

    trap stop_traffic ERR
    trap 'stop_traffic; exit 1' INT TERM HUP

    sleep 1

    if ! running "$SERVER"; then
        echo "[ERROR] Server failed to start"
        exit 1
    fi

    echo "Starting iPerf3 client..."

    docker_cmd run -d --rm \
        --name "$CLIENT" \
        --network "container:$NODE" \
        "$IMAGE" \
        -c "$SERVER_IP" \
        -B "$CLIENT_IP" \
        -p "$PORT" \
        -u \
        -b "${RATE}M" \
        -t "$DURATION" \
        -i 5 \
        --forceflush >/dev/null

    trap - ERR INT TERM HUP

    echo "===================================="
    echo " GREEN NETDEVOPS - TRAFFIC GENERATOR"
    echo "===================================="
    echo "Link     : $LINK"
    echo "Router   : $ROUTER"
    echo "Node     : $NODE"
    echo "Protocol : UDP"
    echo "Rate     : $RATE Mbit/s"
    echo "Duration : $DURATION seconds"
    echo "Status   : STARTED"
    echo "===================================="
}

status_traffic() {
    docker_cmd info >/dev/null

    echo "===================================="
    echo "TRAFFIC STATUS - $LINK"
    echo "===================================="

    if running "$SERVER"; then
        echo "Server : RUNNING"
    else
        echo "Server : STOPPED"
    fi

    if running "$CLIENT"; then
        echo "Client : RUNNING"
        docker_cmd logs --tail 5 "$CLIENT"
    else
        echo "Client : STOPPED"
    fi
}

case "$ACTION" in
    start)
        start_traffic
        ;;
    stop)
        docker_cmd info >/dev/null
        stop_traffic
        ;;
    status)
        status_traffic
        ;;
    *)
        usage
        ;;
esac
