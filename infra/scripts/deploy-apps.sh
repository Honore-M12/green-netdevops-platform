#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require docker k3d kubectl
lock_platform
no_pending
assert_cluster
[[ -f apps/db/postgresql.yaml ]] || die "Missing apps/db/postgresql.yaml."
docker build -t green-api:local apps/api
docker build -t green-batch:local apps/batch
k3d image import green-api:local green-batch:local --cluster green
apply_apps
k -n apps rollout restart deployment/api
k -n apps rollout status deployment/api --timeout=300s
