#!/bin/sh
# Loads .env, then starts the Bifrost gateway with its data kept in ./data.
cd "$(dirname "$0")" || exit 1
if [ ! -f .env ]; then
  echo "Missing .env. Copy .env.example to .env and fill it in." >&2
  exit 1
fi
set -a
. ./.env
set +a
BIFROST_VERSION="1.6.3"  # the gateway version this project is tested with
exec npx -y "@maximhq/bifrost@${BIFROST_VERSION}" -app-dir ./data -port "${BIFROST_PORT:-8080}" -log-style pretty
