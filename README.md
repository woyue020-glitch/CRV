# directus-deploy

Self-hosted Directus on the RackNerd VPS, with files stored in Cloudflare R2.

```
Browser ──HTTPS:8443──► Caddy ──► Directus ──► Postgres
                                      │
                                      └──► Cloudflare R2 (private bucket)
```

| Part | What it is |
|---|---|
| **Directus** | Admin UI + API (headless CMS) |
| **Postgres** | Records and file metadata |
| **Caddy** | Reverse proxy, automatic Let's Encrypt certificate |
| **Cloudflare R2** | File bodies, via the S3 driver |

## Server

| Item | Value |
|---|---|
| Host | `198.44.20.203` (RackNerd, Ubuntu 24.04, 1 vCPU / 1 GB) |
| SSH | `ssh -i ~/.ssh/racknerd_198.44.20.203_ecdsa root@198.44.20.203` |
| Hostname | `woyue.new.tg` (A record at DNSHE → `198.44.20.203`) |
| HTTPS | `https://woyue.new.tg:8443` |
| Deploy dir | `/root/directus` |

Ports: 80 (ACME), 8443 (HTTPS). **443 is taken by xray** and **UDP 8443 by
hysteria** — do not move Caddy onto them. 8055 is never published; Caddy reaches
Directus over the Docker network.

## Files

| File | Purpose |
|---|---|
| `docker-compose.yml` | Postgres + Directus + Caddy |
| `Caddyfile` | `woyue.new.tg:8443` → `directus:8055` |
| `env.example` | Template for `.env` (secrets are generated on first run) |
| `setup.sh` | First-time install: swap, firewall, Docker, `.env`, start |
| `backup.sh` | Postgres dump + Directus schema snapshot into `backups/` |
| `update.sh` | Back up, pull images, recreate |
| `status.sh` | Containers, ports, disk, memory, health, recent logs |
| `.gitignore` | Keeps `.env`, runtime data and backups out of git |

## First deploy

From this machine:

```powershell
scp -i C:\Users\Admin1\.ssh\racknerd_198.44.20.203_ecdsa -r D:\PARK\CRVedio\directus-deploy root@198.44.20.203:/root/directus
```

Then on the VPS:

```bash
cd /root/directus
cp env.example .env && chmod 600 .env
nano .env          # fill ADMIN_EMAIL, ADMIN_PASSWORD, R2_*
bash setup.sh
```

`setup.sh` generates `KEY`, `SECRET` and `DB_PASSWORD` if they are still
placeholders, refuses to start while any `CHANGE_ME` remains, and checks that
`woyue.new.tg` resolves before asking Caddy for a certificate.

Open `https://woyue.new.tg:8443` and log in with the `ADMIN_*` credentials.

## R2 storage

Directus writes file bodies to R2 through its S3 driver. The settings live in
`docker-compose.yml`:

```yaml
STORAGE_LOCATIONS: r2
STORAGE_R2_DRIVER: s3
STORAGE_R2_KEY: ${R2_ACCESS_KEY_ID}
STORAGE_R2_SECRET: ${R2_SECRET_ACCESS_KEY}
STORAGE_R2_BUCKET: ${R2_BUCKET}
STORAGE_R2_REGION: auto
STORAGE_R2_ENDPOINT: https://${R2_ACCOUNT_ID}.r2.cloudflarestorage.com
STORAGE_R2_FORCE_PATH_STYLE: "true"
```

Postgres stores only metadata (id, filename, type, storage location). The bucket
stays private; files are served through Directus at `/assets/<id>`.

`TUS_ENABLED: "true"` is on so large video uploads go up in ~8 MB chunks and
resume after a dropped connection.

## Gallery frontend

`site/` is a static gallery served by Caddy at `/gallery/`; `/api/*` is proxied
to Directus with a read-only viewer token injected server-side, so the browser
never sees the token. The root path redirects to `/gallery/`.

- `items` records drive the grid; `tags` drive the filter buttons.
- Video thumbnails are captured client-side: a `<video>` is loaded, seeked a
  little in, drawn to a canvas and kept as a data URL (same idea as Telegram
  Web). Falls back to a plain `<video>` element if capture fails.
- The detail dialog plays video with `max-height: 60vh` and `object-fit:
  contain` so portrait clips do not overflow.

## Auto-create items from uploads (Flow)

Uploading to the File Library only creates a `directus_files` row; the gallery
reads `items`. A Flow bridges the two:

| Setting | Value |
|---|---|
| Flow | `Auto-create item from uploaded file` |
| Trigger | event, action, collection `directus_files` |
| Scope | `files.upload` |
| Operation | `item-create` on `items` |
| Payload | `title: {{$trigger.payload.filename_download}}`, `file: {{$trigger.key}}`, `cover: {{$trigger.key}}`, `date_added: {{$trigger.payload.uploaded_on}}` |
| Permissions | `$full` |

Notes that matter:

- `files.create` does **not** fire for uploads; the scope must be `files.upload`.
- Without `permissions: $full` the operation runs as the uploader and silently
  fails (no `items.create` permission).
- `{{$now}}` is not accepted by the `date_added` timestamp field; use
  `{{$trigger.payload.uploaded_on}}`.

With this in place, uploading a file in the File Library makes it appear in the
gallery automatically.

## Routine operations

```bash
cd /root/directus

bash status.sh          # is everything up?
bash backup.sh          # dump DB + schema to ./backups/
bash update.sh          # back up, pull, recreate
docker compose logs -f directus
docker compose logs -f caddy
docker compose restart directus
```

## Backups

`backup.sh` writes `backups/db-YYYY-MM-DD-HHMM.sql.gz` and
`backups/schema-YYYY-MM-DD-HHMM.yaml`. Copy them off the VPS. Also keep a copy
of `.env` and `docker-compose.yml` somewhere safe — without them the dump is a
database you cannot wire back up.

R2 is not a backup: a delete through Directus removes the object. Turn on object
versioning on the bucket if you care about recovery.

## Updating Directus

1. Read the release notes for breaking changes.
2. `bash update.sh` (it backs up first).
3. If something breaks, set the image tag in `docker-compose.yml` back to the
   previous version and run `docker compose up -d`.

## Security notes

There is no Cloudflare Access in front of this. The login page is public, so:

- Strong, unique `ADMIN_PASSWORD` (never commit `.env`).
- Enable 2FA on the Directus admin user.
- Public role has no permissions (Settings → Access Policies → Public).
- `ufw` allows only SSH, 80 and 8443.
- If you have a fixed IP, restrict 8443 to it in `ufw`.

## Git

This folder is its own git repository. `.env`, `database/`, `extensions/`,
`caddy_data/`, `caddy_config/` and `backups/` are ignored. Never commit the R2
keys or the admin password.
