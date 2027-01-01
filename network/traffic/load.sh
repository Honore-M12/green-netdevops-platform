#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

link=${1:-}
pct=${2:-}
duration=${3-60}
max=${MAX_MBPS-100}

valid='^([1-9][0-9]?|100)$'

if (( $# < 2 || $# > 3 )) ||
   [[ ! $link =~ ^LINK-(S0|A[012])$ ||
      ! $pct =~ ^(0|[1-9][0-9]?|100)$ ||
      ! $max =~ $valid ||
      ! $duration =~ ^[1-9][0-9]{0,3}$ ]] ||
   (( duration > 3600 )); then

    echo "Usage: ./load.sh LINK-A2 0-100 [1-3600]" >&2
    exit 2
fi

rate=$(( (pct * max + 50) / 100 ))

if (( pct > 0 && rate == 0 )); then
    rate=1
fi

./traffic.sh stop "$link"

if (( rate > 0 )); then
    exec ./traffic.sh start "$link" "$rate" "$duration"
fi
