#!/usr/bin/env bash
# Pull new images and recreate the stack. Back up first.
# Usage: bash update.sh
set -euo pipefail

cd "$(dirname "$0")"

echo "== Backing up before update =="
bash backup.sh

echo
echo "== Pulling images =="
docker compose pull

echo
echo "== Recreating containers =="
docker compose up -d

echo
docker compose ps
echo
echo "Rollback: edit the image tags in docker-compose.yml back to the previous"
echo "version, then: docker compose up -d"
