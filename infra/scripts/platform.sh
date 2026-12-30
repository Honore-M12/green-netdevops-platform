#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require flock
lock_platform
no_pending
action="${1:-}"
case "$action" in
  up|down)
    for file in network/up.sh network/down.sh monitoring/up.sh monitoring/down.sh; do
      [[ -f "$file" ]] || die "Missing $file. Use the standalone R1 commands."
    done
    if [[ "$action" == up ]]; then
      bash infra/scripts/up.sh
      bash network/up.sh
      bash monitoring/up.sh
    else
      bash monitoring/down.sh
      bash network/down.sh
      bash infra/scripts/down.sh
    fi
    ;;
  deploy)
    [[ -f monitoring/up.sh ]] || die "Missing monitoring/up.sh."
    assert_cluster
    bash infra/scripts/deploy-apps.sh
    bash monitoring/up.sh
    ;;
  *) die "Use up, down or deploy." ;;
esac
