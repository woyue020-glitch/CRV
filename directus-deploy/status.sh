#!/usr/bin/env bash
# Quick health check: containers, ports, disk, memory, certificate.
# Usage: bash status.sh
set -uo pipefail

cd "$(dirname "$0")"
DOMAIN="woyue.new.tg"

echo "== Containers =="
docker compose ps 2>&1 || echo "docker compose not available"

echo
echo "== Listening ports =="
ss -tulpn 2>/dev/null | grep -E ':(80|443|8443|8055)\b' || echo "(none)"

echo
echo "== Disk / memory =="
df -h / | tail -1
free -m | head -2

echo
echo "== Directus health =="
# /server/health needs an admin token; the viewer token Caddy injects only
# covers /api/*, so probe /api/server/health instead (viewer can read it).
curl -fsS -o /dev/null -w 'http %{http_code}\n' "https://${DOMAIN}:8443/api/server/health" 2>&1 \
  || echo "not reachable yet"

echo
echo "== Recent logs =="
docker compose logs --tail=15 directus 2>&1 | tail -15
