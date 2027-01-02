#!/usr/bin/env bash

set -uo pipefail

SUCCESS=0
FAILED=0

check_link() {
    local router="$1"
    local interface="$2"
    local destination="$3"
    local description="$4"

    echo
    echo "Testing $description"

    if sudo docker exec "clab-green-$router" \
        ping -I "$interface" -c 3 -W 2 "$destination"
    then
        echo "[PASS] $description"
        SUCCESS=$((SUCCESS + 1))
    else
        echo "[FAIL] $description"
        FAILED=$((FAILED + 1))
    fi
}

echo "=================================="
echo " GREEN NETDEVOPS - MESH VALIDATION"
echo "=================================="

check_link r1 eth1 10.50.1.2 "LINK-S0"
check_link r1 eth2 10.50.2.2 "LINK-A0"
check_link r2 eth1 10.50.3.2 "LINK-A1"
check_link r3 eth1 10.50.4.2 "LINK-A2"

check_link r1 eth3 10.60.1.2 "R1 to R2"
check_link r1 eth4 10.60.2.2 "R1 to R3"
check_link r2 eth3 10.60.3.2 "R2 to R3"

echo
echo "=================================="
echo " Passed: $SUCCESS"
echo " Failed: $FAILED"
echo " Total:  $((SUCCESS + FAILED))"
echo "=================================="

if [ "$FAILED" -ne 0 ]; then
    exit 1
fi

echo "ALL LINKS REACHABLE"
