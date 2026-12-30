#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"
VERSION=0.81.0
if ! containerlab version 2>/dev/null | grep -Eq '0\.8[1-9]\.[0-9]+|0\.9[0-9]\.[0-9]+'; then
    (
        TMP="$(mktemp -d)"
        trap 'rm -rf "$TMP"' EXIT
        cd "$TMP"
        BASE="https://github.com/srl-labs/containerlab/releases/download/v$VERSION"
        curl -fLO "$BASE/checksums.txt"
        FILE="$(awk '$2 ~ /containerlab_0\.81\.0_(Linux|linux)_amd64\.tar\.gz$/ {print $2; exit}' checksums.txt)"
        [[ -n "$FILE" ]] || { echo "No matching amd64 release archive" >&2; exit 1; }
        curl -fLO "$BASE/$FILE"
        awk -v f="$FILE" '$2==f {print}' checksums.txt | sha256sum -c -
        tar -xzf "$FILE"
        mkdir -p "$HOME/.local/bin"
        install -m 0755 containerlab "$HOME/.local/bin/containerlab"
    )
fi
containerlab version
python3 -m venv network/.venv
network/.venv/bin/python -m pip install -r network/requirements.txt
network/.venv/bin/ansible-playbook --version
docker build -t green-network-client:local network/containerlab/client
for action in enable disable reset verify; do
    network/.venv/bin/ansible-playbook -i localhost, --syntax-check "network/playbooks/$action.yml"
done
