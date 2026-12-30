#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"
ROOT="$(pwd)"
PIDFILE="$ROOT/network/.runtime/api.pid"
if [[ -r "$PIDFILE" ]]; then
    pid="$(cat "$PIDFILE")"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
        if tr '\0' '\n' < "/proc/$pid/cmdline" | grep -Fxq "$ROOT/network/api/server.py"; then
            kill "$pid"
            for i in {1..20}; do kill -0 "$pid" 2>/dev/null || break; sleep .2; done
        else
            echo "PID identity mismatch; refusing to kill process." >&2
            exit 1
        fi
    fi
    rm -f "$PIDFILE" "$ROOT/network/.runtime/api.port"
fi
if docker container inspect clab-green-net-r1 >/dev/null 2>&1; then
    sudo "$(command -v containerlab)" destroy -t "$ROOT/network/containerlab/topology.yaml" --cleanup
fi
