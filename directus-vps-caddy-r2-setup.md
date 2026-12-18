# Self-hosted Directus on a VPS + Caddy + R2 (personal use)

Goal: a private media CRM for yourself, with files stored in Cloudflare R2.

```
Browser ──► Caddy (HTTPS, Let's Encrypt) ──► VPS (Docker: Directus + Postgres)
                                                │
                                                └──► R2 bucket (private, file storage)
```

No Cloudflare Tunnel and no Cloudflare Access: DNS is a plain A record at DNSHE, and Caddy gets the certificate itself. The R2 storage setup is unchanged.

Replace `cms.example.com` with your own hostname everywhere below. With the DNSHE domain this project uses, that is `woyue.new.tg` (see section 3).

| Hostname | Purpose |
|---|---|
| `cms.example.com` | Directus admin + API |
| `app.example.com` | Your frontend (optional) |

---

## 0. Prerequisites

- [ ] A hostname you control, with DNS records editable at your provider (for this project: `woyue.new.tg`, managed at https://my.dnshe.com).
- [ ] A VPS running Ubuntu/Debian with SSH access (1 vCPU / 1–2 GB RAM is enough for personal use) and a public IPv4 address.
- [ ] A Cloudflare account (free) for R2. **Zero Trust is not needed.**
- [ ] Only upload content you have the rights to and that is legal where you live.

---

## 1. Prepare the VPS

```bash
# Update
sudo apt update && sudo apt upgrade -y

# Install Docker (official convenience script)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
newgrp docker

# Firewall: SSH, plus 80/443 for Caddy (Let's Encrypt + HTTPS)
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Ports 80 and 443 must be reachable from the internet: Let's Encrypt validates over port 80 and browsers connect on 443. Do **not** publish 8055 — Directus is only reached through Caddy on the Docker network.

---

## 2. Create the R2 bucket (private)

1. Cloudflare dashboard → **R2 Object Storage** → **Create bucket** (e.g. `media-private`).
2. Leave **public access disabled** (no `r2.dev` URL, no custom public domain).
3. **R2 → Manage API tokens → Create API token**
   - Permission: **Object Read & Write**
   - Scope: only your bucket
4. Save these four values (the secret is shown once):
   - Account ID
   - Access Key ID
   - Secret Access Key
   - Bucket name
5. Your S3 endpoint is `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`.

---

## 3. Point the hostname at the VPS

At DNSHE (https://my.dnshe.com → 免费域名/管理域名 → `woyue.new.tg` → DNS 记录):

- Type: **A**
- Name: `@` (the domain itself) — or `cms` if you want `cms.woyue.new.tg`
- Content: your VPS's public IPv4
- TTL: 600

Wait for it to resolve before starting Caddy, otherwise the certificate request fails:

```bash
dig +short woyue.new.tg
```

It should print your VPS IP. No NS change and no Cloudflare zone are involved.

---

## 4. Set up Directus with Docker Compose

```bash
mkdir -p ~/directus && cd ~/directus
mkdir -p database extensions
```

Generate secrets:

```bash
openssl rand -hex 32   # use for KEY
openssl rand -hex 32   # use for SECRET
openssl rand -hex 24   # use for DB_PASSWORD
```

### `.env`

```env
# --- Directus ---
KEY=paste-random-hex-1
SECRET=paste-random-hex-2
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=use-a-long-unique-password
PUBLIC_URL=https://cms.example.com

# --- Database ---
DB_PASSWORD=paste-random-hex-3

# --- R2 (S3-compatible) ---
R2_ACCOUNT_ID=your-account-id
R2_ACCESS_KEY_ID=your-access-key-id
R2_SECRET_ACCESS_KEY=your-secret-access-key
R2_BUCKET=media-private
```

```bash
chmod 600 .env
```

### `docker-compose.yml`

```yaml
services:
  database:
    image: postgres:16-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: directus
      POSTGRES_PASSWORD: ${DB_PASSWORD}
      POSTGRES_DB: directus
    volumes:
      - ./database:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U directus"]
      interval: 10s
      timeout: 5s
      retries: 5

  directus:
    # Pin an exact version from https://github.com/directus/directus/releases
    # (a major tag like "12" works to start, but pin before relying on it)
    image: directus/directus:12
    restart: unless-stopped
    depends_on:
      database:
        condition: service_healthy
    # No "ports:" on purpose: only Caddy reaches it via the Docker network
    volumes:
      - ./extensions:/directus/extensions
    environment:
      KEY: ${KEY}
      SECRET: ${SECRET}
      ADMIN_EMAIL: ${ADMIN_EMAIL}
      ADMIN_PASSWORD: ${ADMIN_PASSWORD}
      PUBLIC_URL: ${PUBLIC_URL}

      DB_CLIENT: pg
      DB_HOST: database
      DB_PORT: 5432
      DB_DATABASE: directus
      DB_USER: directus
      DB_PASSWORD: ${DB_PASSWORD}

      # Store files in R2 via the S3 driver
      STORAGE_LOCATIONS: r2
      STORAGE_R2_DRIVER: s3
      STORAGE_R2_KEY: ${R2_ACCESS_KEY_ID}
      STORAGE_R2_SECRET: ${R2_SECRET_ACCESS_KEY}
      STORAGE_R2_BUCKET: ${R2_BUCKET}
      STORAGE_R2_REGION: auto
      STORAGE_R2_ENDPOINT: https://${R2_ACCOUNT_ID}.r2.cloudflarestorage.com
      STORAGE_R2_FORCE_PATH_STYLE: "true"

      # Chunked, resumable uploads. Large video files are sent in ~8 MB pieces,
      # so a dropped connection resumes instead of restarting.
      TUS_ENABLED: "true"

      # Needed only if a browser frontend on another origin calls the API
      # CORS_ENABLED: "true"
      # CORS_ORIGIN: https://app.example.com

  caddy:
    image: caddy:2-alpine
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - ./caddy_data:/data
      - ./caddy_config:/config
    depends_on:
      - directus
```

### `Caddyfile`

```caddy
cms.example.com {
    reverse_proxy directus:8055
}
```

Caddy requests and renews the Let's Encrypt certificate on its own, once the A record resolves to this VPS.

> The `STORAGE_*` variable names follow Directus's S3 driver convention. Double-check them against the current Directus docs ("Configuration Options" → "File Storage") for the version you pin.

### Start

```bash
docker compose up -d
docker compose logs -f directus   # wait for "Server started"
docker compose logs -f caddy      # wait for "certificate obtained successfully"
```

Open `https://cms.example.com` and log in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

---

## 5. Lock it down without Cloudflare Access

There is no email-code gate in front of Directus now, so the login page is public. Do these:

1. **Strong admin password**, unique to this service (it is in `.env`).
2. **Turn on 2FA for the admin user** in Directus (user profile → Two-Factor Authentication).
3. **Public role gets nothing**: Settings → Access Policies → Public → no permissions on any collection.
4. **Only your IPs, if you have a fixed one**:
   ```bash
   sudo ufw allow from <YOUR_IP> to any port 443 proto tcp
   sudo ufw delete allow 443/tcp
   ```
   Skip this if your IP changes; you would lock yourself out.
5. **Rate-limit the login endpoint** with fail2ban or Caddy's rate limiting if you want belt and braces.
6. **Keep the R2 bucket private** — the keys live only on the VPS in `.env`.

### Gotcha: frontend calling the API

The API is on the same hostname as the admin, so a frontend on another origin needs CORS:

- Set `CORS_ENABLED: "true"` and `CORS_ORIGIN: https://app.example.com` in the Directus environment.
- If the frontend runs in a browser and needs cookies, `CORS_CREDENTIALS` is on by default; otherwise use a token.

---

## 6. Data model (suggested starting point)

In Directus → **Settings → Data Model** create:

| Collection | Key fields |
|---|---|
| `items` | title, file (File), cover (Image), rating (Integer), notes (Text), date_added |
| `tags` | name |
| `items_tags` | many-to-many between `items` and `tags` |
| `collections` (optional) | name, description |

Use the **Gallery** layout in the content view for cover-image browsing, and saved **Presets** for common filters.

---

## 7. Frontend on Cloudflare Pages (optional)

1. Create a SvelteKit / Next.js / Nuxt project and use the Directus SDK (`@directus/sdk`) or plain REST.
2. Push to GitHub → Cloudflare dashboard → **Workers & Pages → Create → Pages → Connect to Git**.
3. Set an environment variable like `DIRECTUS_URL=https://cms.example.com`.
4. Custom domain: `app.example.com`.
5. Add `noindex`:
   - `<meta name="robots" content="noindex, nofollow">`
   - a `robots.txt` with `Disallow: /`
6. The frontend is public unless you add your own auth; the API is protected by Directus roles and tokens.

---

## 8. Backups

You need to back up two things: the Postgres data and your Directus schema. Files already live in R2.

```bash
# Database dump (run from ~/directus)
docker compose exec -T database pg_dump -U directus directus | gzip > backup-$(date +%F).sql.gz
```

- Automate with `cron` and copy the dumps off the VPS (another R2 bucket, local machine, etc.).
- Copy `.env` and `docker-compose.yml` off the VPS too: without them the dump is a database you can't wire back up.
- R2 is not a backup by itself: a delete through Directus removes the object. Turn on object versioning (or lifecycle + a second bucket) if you care about recovery.
- Optionally snapshot your schema to the host (the `-` writes to stdout, so it lands on the VPS, not inside the container):
  ```bash
  docker compose exec -T directus npx directus schema snapshot - > snapshot-$(date +%F).yaml
  ```
- Enable VPS provider snapshots if available.

---

## 9. Updates

```bash
cd ~/directus
# 1. Read the release notes for breaking changes
# 2. Back up first (section 8)
# 3. Bump the pinned image tag in docker-compose.yml
docker compose pull
docker compose up -d
```

---

## 10. Troubleshooting

| Symptom | Check |
|---|---|
| Caddy can't get a certificate | `docker compose logs caddy`; confirm the A record resolves to this VPS (`dig +short cms.example.com`) and port 80 is open in ufw and at the VPS provider |
| 502 / bad gateway | Caddy must proxy to `directus:8055`; make sure Directus is healthy (`docker compose logs directus`) |
| Directus redirect or login loops | `PUBLIC_URL` must exactly match `https://cms.example.com` |
| File upload fails | Verify R2 token permissions/scope, `STORAGE_R2_ENDPOINT`, `FORCE_PATH_STYLE`, and that the bucket name matches |
| Large upload stalls or restarts | Keep `TUS_ENABLED` on; check VPS disk space for the temporary chunks |
| Files upload but won't display | Directus serves files through `/assets/<id>`; confirm the file shows in the R2 bucket and the Directus role can read it |
| Browser API calls blocked | CORS settings in section 5 |
| Login page reachable by anyone | Expected without Access; see section 5 for 2FA, IP allowlist, and rate limiting |

---

## Notes and limits

- **Streaming through Directus:** files are served by Directus on your VPS, so large video playback uses VPS bandwidth. That is fine for one user. For heavy streaming, a Cloudflare Worker that reads the R2 bucket directly (via a binding or presigned URLs) is the more scalable pattern.
- **No Cloudflare proxy in front:** traffic goes straight to your VPS, so Cloudflare's CDN terms about video do not apply; R2 egress is free.
- **Keep the bucket private** and never put the R2 keys or `.env` file in a Git repository.
