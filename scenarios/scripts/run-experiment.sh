#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

SCENARIO="${1:?Use A, B, C or D}"
[[ "$SCENARIO" =~ ^[ABCD]$ ]] || { echo "Invalid scenario" >&2; exit 1; }
PROFILE=reference
[[ "$SCENARIO" != D ]] || PROFILE=sudden
export BENCHMARK_ID="${BENCHMARK_ID:-manual}"
export REPETITION="${REPETITION:-1}"
[[ "$BENCHMARK_ID" =~ ^[A-Za-z0-9_-]+$ && "$REPETITION" =~ ^[12]$ ]] || exit 2
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/green-netdevops.yaml}"
export NETWORK_API_URL="${NETWORK_API_URL:-http://127.0.0.1:8080}"
export PROMETHEUS_URL="${PROMETHEUS_URL:-http://localhost:9090}"
export DECISION_LOG="${DECISION_LOG:-engine/logs/decisions.jsonl}"
export RUN_ID="$BENCHMARK_ID-r$REPETITION-$SCENARIO"
export ENGINE_RULES_FILE=engine/config/rules.yaml
export K3D_CLUSTER_NAME=green
K6_IMAGE=grafana/k6:1.0.0
BASE="$PWD/scenarios/results/experiments/$BENCHMARK_ID"
RESULTS="$BASE/r$REPETITION-$SCENARIO"
CONTAINER="green-k6-$RUN_ID"

k() { kubectl --kubeconfig "$KUBECONFIG" --context k3d-green --request-timeout=15s "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }

[[ -z "$(git status --porcelain)" ]] || die "Commit all changes before benchmarking."
REVISION="$(git rev-parse HEAD)"
mkdir -p scenarios/results/experiments
exec 8>scenarios/results/experiments/.benchmark.lock
flock -n 8 || die "Another benchmark is running."
[[ ! -e "$RESULTS" ]] || die "Results already exist: $RESULTS"
# Do not mix code revisions within one experiment group.
python3 - "$BASE" "$REVISION" <<'PY'
import json, pathlib, sys
for file in pathlib.Path(sys.argv[1]).glob("r*-*/metadata.json"):
    if json.loads(file.read_text())["git_revision"] != sys.argv[2]:
        sys.exit("Use a new BENCHMARK_ID: existing runs use a different Git revision.")
PY
docker image inspect "$K6_IMAGE" >/dev/null || die "Pull the pinned k6 image first."
[[ -x engine/.venv/bin/green-optimizer ]] || die "Install the engine first."
[[ -f "$DECISION_LOG" ]] || die "The existing decision journal is required."
# Refuse pre-existing independent traffic generators: identical load matters.
if pgrep -f '^([^ ]*/)?python3? (-[^ ]+ )*([^ ]*/)?network/scripts/traffic\.py( |$)' >/dev/null; then
    die "Stop the existing network traffic generator first."
fi

mkdir -p "$RESULTS"
ENGINE_PID=
TRAFFIC_PID=
HPA_CREATED=0
stop_engine() {
    if [[ -n "$ENGINE_PID" ]]; then
        if ! kill -0 "$ENGINE_PID" 2>/dev/null; then
            echo "Optimizer stopped unexpectedly" >&2
            wait "$ENGINE_PID" || true
            ENGINE_PID=
            return 1
        fi
        kill -TERM "$ENGINE_PID"
        local rc=0
        wait "$ENGINE_PID" || rc=$?
        ENGINE_PID=
        return "$rc"
    fi
}
cleanup() {
    local rc=$?
    trap - EXIT INT TERM
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    stop_engine || rc=1
    if [[ -n "$TRAFFIC_PID" ]]; then
        kill "$TRAFFIC_PID" 2>/dev/null || true
        wait "$TRAFFIC_PID" 2>/dev/null || true
    fi
    if [[ "$HPA_CREATED" == 1 ]]; then
        k -n apps delete hpa api web --ignore-not-found >/dev/null || rc=1
    fi
    if [[ "$rc" != 0 ]]; then echo "Incomplete run; preserve $RESULTS" >&2; fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "=== $RUN_ID: reset and common warm-up ==="
make reset
python3 monitoring/tests/check_live.py | tee "$RESULTS/preflight.log"
k -n apps top pods > "$RESULTS/top-before.txt"
k get nodes -o json > "$RESULTS/nodes-before.json"
k -n apps get deployments,statefulsets,pods -o json > "$RESULTS/apps-before.json"
docker image inspect "$K6_IMAGE" --format '{{index .RepoDigests 0}}' > "$RESULTS/k6-image.txt"
{
    date -u
    uname -a
    docker version --format '{{.Server.Version}}'
    k version -o json
    powerprofilesctl get 2>/dev/null || true
    for file in /sys/class/power_supply/*/online; do
        [[ ! -r "$file" ]] || { printf '%s: ' "$file"; cat "$file"; }
    done
} > "$RESULTS/environment.txt"
python3 - "$RESULTS" "$SCENARIO" "$PROFILE" "$REVISION" <<'PY'
import json, os, pathlib, sys
folder, scenario, profile, revision = sys.argv[1:]
pathlib.Path(folder, "metadata.json").write_text(json.dumps({
    "run_id": os.environ["RUN_ID"], "scenario": scenario,
    "repetition": int(os.environ["REPETITION"]), "profile": profile,
    "git_revision": revision, "peak_api_rps": 45, "low_api_rps": 4,
    "api_cpu_ms": 50, "duration_s": 1020 if profile == "sudden" else 1800,
    "warmup_s": 600,
}, indent=2) + "\n")
PY

python3 -u network/scripts/traffic.py > "$RESULTS/network.log" 2>&1 &
TRAFFIC_PID=$!

run_k6() {
    local mode="$1" prefix="$2"
    shift 2
    docker run --rm --name "$CONTAINER" --network host \
        --user "$(id -u):$(id -g)" \
        -e PROFILE="$mode" -e K6_NO_USAGE_REPORT=true \
        -v "$PWD/scenarios/load/reference.js:/test.js:ro" \
        -v "$RESULTS:/results" "$K6_IMAGE" run \
        --summary-export="/results/$prefix-summary.json" "$@" /test.js \
        2>&1 | tee "$RESULTS/$prefix.log"
}
run_k6 warmup warmup
kill -0 "$TRAFFIC_PID" || die "Network traffic generator exited."
if [[ "$SCENARIO" == B ]]; then
    HPA_CREATED=1
    k apply -f scenarios/monitoring/hpa.yaml
elif [[ "$SCENARIO" == C || "$SCENARIO" == D ]]; then
    DRY_RUN=false engine/.venv/bin/green-optimizer > "$RESULTS/optimizer.log" 2>&1 &
    ENGINE_PID=$!
    # Verify our live optimizer started before offering the measured workload.
    for _ in {1..15}; do
        kill -0 "$ENGINE_PID" || die "Optimizer failed to start; check optimizer.log"
        if grep -q 'Optimizer metrics listening' "$RESULTS/optimizer.log"; then break; fi
        sleep 1
    done
    grep -q 'Optimizer metrics listening' "$RESULTS/optimizer.log" || die "Optimizer startup timeout"
fi

echo "=== $RUN_ID: measured profile ($PROFILE) ==="
run_k6 "$PROFILE" measured --out=json=/results/raw.json
stop_engine || die "Optimizer exited unsuccessfully."
kill -0 "$TRAFFIC_PID" || die "Network traffic generator exited."
k get nodes -o json > "$RESULTS/nodes-after.json"
k -n apps get deployments,statefulsets,pods,hpa -o json > "$RESULTS/apps-after.json"
curl -fsS --max-time 5 "$NETWORK_API_URL/links" > "$RESULTS/links-after.json"
# Allow final recording rules to settle; collect against the historical timestamps.
sleep 25
python3 scenarios/scripts/collect-experiment.py "$RESULTS"
gzip "$RESULTS/raw.json"
touch "$RESULTS/COMPLETE"
echo "Complete: $RESULTS"
