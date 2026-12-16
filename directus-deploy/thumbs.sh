#!/usr/bin/env bash
# Generate a poster thumbnail + duration for every video item that has none.
# Runs on the VPS host (needs ffmpeg). Safe to re-run; it only touches items
# where thumb is null.
#
# Usage: bash thumbs.sh          (all pending items)
#        bash thumbs.sh --force  (regenerate every video item)
set -euo pipefail

cd "$(dirname "$0")"
FORCE="${1:-}"

# Read config from .env without exporting the whole file.
envval() { grep -E "^$1=" .env | head -1 | cut -d= -f2-; }
TOKEN="$(envval VIEWER_TOKEN)"
PUBLIC_URL="$(envval PUBLIC_URL)"
ADMIN_EMAIL="$(envval ADMIN_EMAIL)"
ADMIN_PASSWORD="$(envval ADMIN_PASSWORD)"

if [ -z "$TOKEN" ] || [ -z "$PUBLIC_URL" ]; then
  echo "!! VIEWER_TOKEN / PUBLIC_URL missing from .env" >&2
  exit 1
fi

# Admin token for the API writes (viewer is read-only).
ADMIN_TOKEN="$(curl -fsS -X POST "$PUBLIC_URL/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"$ADMIN_EMAIL\",\"password\":\"$ADMIN_PASSWORD\"}" \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["data"]["access_token"])')"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# List video items. --force clears nothing; it just ignores the thumb filter.
if [ "$FORCE" = "--force" ]; then
  FILTER=""
else
  FILTER="&filter[thumb][_null]=true"
fi

ITEMS="$(curl -g -fsS "$PUBLIC_URL/items/items?fields=id,file.id,file.type,file.filename_download,thumb$FILTER&limit=500" \
  -H "Authorization: Bearer $ADMIN_TOKEN")"

echo "$ITEMS" | python3 -c '
import sys, json
data = json.load(sys.stdin)["data"]
for it in data:
    f = it.get("file")
    if isinstance(f, dict) and (f.get("type") or "").startswith("video/"):
        print(it["id"], f["id"], it.get("thumb") or "-")
' | while read -r ITEM_ID FILE_ID OLD_THUMB; do
  echo "== item $ITEM_ID (file $FILE_ID)"

  # Duration via ffprobe (seconds, float). </dev/null so ffmpeg/ffprobe never
  # swallow the `while read` loop's stdin.
  DUR="$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 \
    -headers "Authorization: Bearer $TOKEN" \
    "$PUBLIC_URL/assets/$FILE_ID" </dev/null 2>/dev/null || echo 0)"

  # Poster frame: try a few timestamps, keep the first non-black one.
  OUT="$WORK/$ITEM_ID.jpg"
  for T in 1 2 0.5 3 0; do
    ffmpeg -y -loglevel error -headers "Authorization: Bearer $TOKEN" \
      -ss "$T" -i "$PUBLIC_URL/assets/$FILE_ID" \
      -frames:v 1 -vf "scale=480:-2" -q:v 4 "$OUT" </dev/null 2>/dev/null || continue
    # Mean brightness via ffmpeg signalstats; skip a black frame.
    BRIGHT="$(ffmpeg -v error -i "$OUT" -vf "scale=32:32,format=gray,signalstats,metadata=print:key=lavfi.signalstats.YAVG" -f null - </dev/null 2>&1 | grep -o 'YAVG=[0-9.]*' | head -1 | cut -d= -f2 || echo 0)"
    # awk does the float compare; avoids spawning python just for this.
    awk -v b="${BRIGHT:-0}" 'BEGIN { exit !(b > 12) }' && break
  done

  if [ ! -s "$OUT" ]; then
    echo "   no frame captured, skipping"
    continue
  fi

  # Upload the poster to Directus (it lands in R2 like any other file).
  THUMB_ID="$(curl -fsS -X POST "$PUBLIC_URL/files" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -F "file=@$OUT;type=image/jpeg" \
    -F "title=$ITEM_ID poster" \
    | python3 -c 'import sys,json; print(json.load(sys.stdin)["data"]["id"])')"

  DUR_JSON="$(awk -v d="${DUR:-0}" 'BEGIN { printf "%.2f", d + 0 }')"
  curl -fsS -X PATCH "$PUBLIC_URL/items/items/$ITEM_ID" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"thumb\":\"$THUMB_ID\",\"duration\":$DUR_JSON}" >/dev/null

  # --force replaces an existing poster; drop the old file so it does not
  # linger in R2 as an orphan.
  if [ "$OLD_THUMB" != "-" ] && [ "$OLD_THUMB" != "$THUMB_ID" ]; then
    curl -fsS -X DELETE "$PUBLIC_URL/files/$OLD_THUMB" \
      -H "Authorization: Bearer $ADMIN_TOKEN" >/dev/null || true
  fi

  echo "   thumb $THUMB_ID, duration ${DUR_JSON}s"
done

echo "done"
