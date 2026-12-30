#!/usr/bin/env bash
set -euo pipefail
# Points d'intégration proposés à confirmer avec R2 et R3.
if [ -f monitoring/deploy.sh ]; then
  bash monitoring/deploy.sh
else
  echo "À intégrer avec R2 : monitoring/deploy.sh"
fi
if [ -f network/start.sh ]; then
  bash network/start.sh
else
  echo "À intégrer avec R3 : network/start.sh"
fi
