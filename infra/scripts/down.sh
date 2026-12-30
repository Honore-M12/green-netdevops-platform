#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require k3d
lock_platform
no_pending
assert_cluster
k3d cluster stop green
