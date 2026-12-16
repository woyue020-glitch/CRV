#!/usr/bin/env bash
# Back up Postgres + Directus schema to ./backups/ on the host.
# Usage: bash backup.sh
set -euo pipefail

cd "$(dirname "$0")"
STAMP="$(date +%F-%H%M)"
OUT="backups"
mkdir -p "$OUT"

echo "== Postgres dump =="
docker compose exec -T database pg_dump -U directus directus | gzip > "$OUT/db-${STAMP}.sql.gz"
ls -lh "$OUT/db-${STAMP}.sql.gz"

# The Directus image has no npx, and the container runs as uid 1000 while
# ./extensions is root-owned, so the snapshot is written to /tmp inside the
# container and copied out with `docker compose cp`.
echo "== Directus schema snapshot =="
docker compose exec -T directus node cli.js schema snapshot -y /tmp/snapshot.yaml >/dev/null
docker compose cp directus:/tmp/snapshot.yaml "$OUT/schema-${STAMP}.yaml" >/dev/null
docker compose exec -T directus rm -f /tmp/snapshot.yaml >/dev/null 2>&1 || true
ls -lh "$OUT/schema-${STAMP}.yaml"

echo
echo "Done. Copy these off the VPS:"
echo "  scp -i ~/.ssh/racknerd_198.44.20.203_ecdsa root@198.44.20.203:/root/directus/backups/* ./"
echo
echo "R2 is NOT backed up by this script. Enable object versioning on the bucket"
echo "if you need recovery from an accidental delete."
