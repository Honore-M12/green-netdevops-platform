#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export BENCHMARK_ID="${BENCHMARK_ID:?Choose a stable BENCHMARK_ID for both repetitions}"
export REPETITION="${1:?Use 1 or 2}"
case "$REPETITION" in
    1) ORDER=(A B C) ;;
    2) ORDER=(C B A) ;;
    *) exit 2 ;;
esac
for scenario in "${ORDER[@]}"; do
    path="scenarios/results/experiments/$BENCHMARK_ID/r$REPETITION-$scenario"
    if [[ -f "$path/COMPLETE" ]]; then
        echo "Already complete: $path"
        continue
    fi
    bash scenarios/scripts/run-experiment.sh "$scenario"
done
python3 scenarios/scripts/analyse-experiments.py "scenarios/results/experiments/$BENCHMARK_ID"
