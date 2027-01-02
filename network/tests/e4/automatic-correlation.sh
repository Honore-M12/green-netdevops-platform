#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "$0")"

export MAX_MBPS=100
export KUBECONFIG="$HOME/.kube/e4-test.yaml"

k() {
    kubectl --context k3d-e4-test \
        -n r3-monitoring-test "$@"
}

load() {
    bash ../../traffic/load.sh LINK-A2 "$1" 240
}

sample() {
    python cpu-traffic-e4.py |
        awk '/^Target load/ {
            gsub(/%/,"",$NF)
            print $NF
        }'
}

exec 9>"$HOME/.r3-e4.lock"

flock -n 9 || {
    echo "[ERROR] Experiment already running"
    exit 1
}

busy=$(sudo -n docker ps -q --filter name=green-iperf)

if [[ -n "$busy" ]]; then
    echo "[ERROR] Existing iPerf traffic detected"
    exit 1
fi

current=0
pod=0

cleanup() {
    echo "=== SAFETY CLEANUP ==="

    if (( current > 0 )); then
        load 0 || echo "[WARNING] Check LINK-A2"
    fi

    if (( pod )); then
        k delete pod r3-cpu-workload \
            --ignore-not-found
    fi
}

trap cleanup EXIT
trap 'exit 1' INT TERM HUP

echo "=========================================="
echo " GREEN NETDEVOPS - AUTOMATIC CORRELATION"
echo "=========================================="

for i in {1..8}
do
    echo
    echo "=== CYCLE $i / 8 ==="

    pct=$(sample)

    if [[ ! "$pct" =~ ^([0-9]|[1-9][0-9]|100)$ ]]; then
        echo "[ERROR] Invalid CPU measurement"
        exit 1
    fi

    target=$pct

    if (( target <= 1 )); then
        target=0
    fi

    if (( target == 0 && current > 0 )); then

        load 0
        current=0

    elif (( target >= current+2 || target <= current-2 )); then

        current=$target
        load "$current"

    fi

    echo "Time        : $(date -u +%T)"
    echo "CPU         : $pct%"
    echo "Target rate : $current Mbit/s"

    echo "=== PROMETHEUS MEASUREMENT ==="

    k exec deployment/r3-prometheus -- \
        promtool query instant \
        http://localhost:9090 \
        'network_interface_bytes_per_second{job="green-network",link_id="LINK-A2"} * 8 / 1000000'

    if (( i == 1 )); then

        echo "=== START CPU WORKLOAD ==="

        k create -f cpu-workload.yaml
        pod=1

    elif (( i == 5 )); then

        echo "=== DELETE CPU WORKLOAD ==="

        k delete pod r3-cpu-workload \
            --ignore-not-found

        pod=0

    fi

    if (( i < 8 )); then
        sleep 20
    fi

done

echo "=========================================="
echo " AUTOMATIC CORRELATION TEST COMPLETED"
echo "=========================================="
