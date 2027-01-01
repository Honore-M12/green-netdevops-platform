#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require k3d
lock_platform
k3d cluster stop green
