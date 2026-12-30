#!/usr/bin/env bash
set -euo pipefail
if [ ! -f monitoring/deploy.sh ]; then
  echo "Déploiement supervision manquant : convenir du script avec R2." >&2
  exit 1
fi
bash infra/scripts/deploy-apps.sh
bash monitoring/deploy.sh
