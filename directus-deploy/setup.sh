#!/usr/bin/env bash
# First-time setup on the RackNerd VPS. Run as root from this folder:
#   bash setup.sh
# Safe to re-run: every step checks before it changes anything.
set -euo pipefail

cd "$(dirname "$0")"
DOMAIN="woyue.new.tg"
HTTPS_PORT="8443"

say() { printf '\n== %s ==\n' "$*"; }

say "1/6  Swap (adds a 2 GB swapfile next to the existing 1 GB partition)"
if [ ! -f /swapfile2 ]; then
  fallocate -l 2G /swapfile2 || dd if=/dev/zero of=/swapfile2 bs=1M count=2048
  chmod 600 /swapfile2
  mkswap /swapfile2
fi
swapon /swapfile2 2>/dev/null || true
grep -q '/swapfile2' /etc/fstab || echo '/swapfile2 none swap sw 0 0' >> /etc/fstab
sysctl -w vm.swappiness=60 >/dev/null
swapon --show
free -m

say "2/6  Firewall (SSH + 80 for ACME + ${HTTPS_PORT} for HTTPS)"
# 443 is owned by xray and UDP 8443 by hysteria; we only add what we need.
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow "${HTTPS_PORT}/tcp"
ufw --force enable
ufw status

say "3/6  DNS check"
if ! getent hosts "$DOMAIN" | grep -q '198\.44\.20\.203'; then
  echo "!! $DOMAIN does not resolve to 198.44.20.203 yet."
  echo "   Caddy will fail to get a certificate until it does. Fix DNS first, then re-run."
  exit 1
fi
echo "ok: $DOMAIN -> $(getent hosts "$DOMAIN" | awk '{print $1}')"

say "4/6  Docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
docker --version
docker compose version

say "5/6  .env"
if [ ! -f .env ]; then
  cp env.example .env
  chmod 600 .env
fi
# Fill in any placeholder secrets with fresh random values.
fill() {
  local key="$1" len="$2"
  if grep -q "^${key}=CHANGE_ME" .env || ! grep -q "^${key}=" .env; then
    local val
    val="$(openssl rand -hex "$len")"
    sed -i "s|^${key}=.*|${key}=${val}|" .env
    echo "generated ${key}"
  fi
}
fill KEY 32
fill SECRET 32
fill DB_PASSWORD 24
chmod 600 .env

# Only look at real KEY=VALUE lines; comments mention CHANGE_ME as documentation.
if grep -qE '^[A-Z0-9_]+=(CHANGE_ME|your-|you@example\.com)' .env; then
  echo
  echo "!! .env still has placeholders. Edit these before starting:"
  grep -nE '^[A-Z0-9_]+=(CHANGE_ME|your-|you@example\.com)' .env
  echo "   nano .env    then re-run: bash setup.sh"
  exit 1
fi

say "6/6  Start the stack"
mkdir -p database extensions caddy_data caddy_config
docker compose pull
docker compose up -d
docker compose ps

echo
echo "Logs:   docker compose logs -f directus"
echo "        docker compose logs -f caddy"
echo "Open:   https://${DOMAIN}:${HTTPS_PORT}"
