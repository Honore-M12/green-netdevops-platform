#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker
for node in "${NODES[@]}"; do
  docker update --cpus 1 --memory 2g --memory-swap 2g "$node" >/dev/null
  actual="$(docker inspect --format '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}}' "$node")"
  [[ "$actual" == "1000000000 2147483648 2147483648" ]] || die "Invalid limits for $node: $actual"
  echo "$node: 1 CPU / 2 GiB RAM"
done
