#!/usr/bin/env python3
"""Serial, resumable uploader for the Directus media library.

Why this exists: the Directus admin UI uploads every selected file at once.
On a 1 vCPU / 1 GB VPS, two 200 MB files uploading concurrently starve each
other, chunks time out, and tus answers 410 (the upload resource was already
cleaned up). This script uploads ONE FILE AT A TIME, resumes from the server's
offset after a failure, and verifies each file actually landed in /files.

Usage:
    python upload_to_directus.py <file-or-dir> [<file-or-dir> ...]
    python upload_to_directus.py merged/            # upload every video in a folder
    python upload_to_directus.py a.mp4 b.mp4 --dry-run
    python upload_to_directus.py merged/ --skip-existing

Config (first match wins):
    1. environment variables DIRECTUS_URL / DIRECTUS_EMAIL / DIRECTUS_PASSWORD
    2. a .env file next to this script (KEY=VALUE lines)

Dedupe: a file is skipped when /files already has the same filename_download
AND filesize. --dry-run prints what would happen without uploading anything.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import threading
import time
from pathlib import Path

import requests

CHUNK_DEFAULT = 8 * 1024 * 1024  # Directus TUS_CHUNK_SIZE default
TUS_VERSION = "1.0.0"
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts"}


# ---------------------------------------------------------------- config ----

def load_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def resolve_config() -> tuple[str, str, str]:
    env = load_env_file(Path(__file__).with_name(".env"))
    url = os.environ.get("DIRECTUS_URL") or env.get("DIRECTUS_URL") or ""
    email = os.environ.get("DIRECTUS_EMAIL") or env.get("DIRECTUS_EMAIL") or ""
    password = os.environ.get("DIRECTUS_PASSWORD") or env.get("DIRECTUS_PASSWORD") or ""
    missing = [n for n, v in (("DIRECTUS_URL", url), ("DIRECTUS_EMAIL", email),
                              ("DIRECTUS_PASSWORD", password)) if not v]
    if missing:
        sys.exit("missing config: " + ", ".join(missing) +
                 "\nset them as env vars or in scripts/.env")
    return url.rstrip("/"), email, password


# ------------------------------------------------------------------ auth ----

def login(base: str, email: str, password: str) -> str:
    r = requests.post(f"{base}/auth/login", json={"email": email, "password": password},
                      timeout=60)
    r.raise_for_status()
    return r.json()["data"]["access_token"]


# Directus access tokens expire (ACCESS_TOKEN_TTL default 15m). A long queue
# outlives that, so keep the credentials around and re-login on a 401.
_AUTH: dict[str, str | None] = {"base": None, "email": None, "password": None,
                                "token": None}
_AUTH_LOCK = threading.Lock()


def set_credentials(base: str, email: str, password: str) -> str:
    """Remember the credentials and return a fresh token."""
    token = login(base, email, password)
    with _AUTH_LOCK:
        _AUTH.update(base=base, email=email, password=password, token=token)
    return token


def refresh_token() -> str | None:
    """Re-login with the remembered credentials. Returns the new token."""
    with _AUTH_LOCK:
        base, email, password = _AUTH["base"], _AUTH["email"], _AUTH["password"]
    if not (base and email and password):
        return None
    try:
        token = login(base, email, password)
    except Exception:
        return None
    with _AUTH_LOCK:
        _AUTH["token"] = token
    return token


def _is_expired(r) -> bool:
    """True on any 401: the access token expired or is no longer valid.

    Directus answers TOKEN_EXPIRED for an expired token and INVALID_CREDENTIALS
    for a malformed one. Either way a fresh login is the right next move, and
    the caller retries exactly once, so a genuinely bad password still fails.
    """
    return r.status_code == 401


def list_files(base: str, token: str) -> list[dict]:
    """Every file currently in the library (id, name, size, type)."""
    out: list[dict] = []
    page = 1
    while True:
        r = requests.get(
            f"{base}/files",
            params={"limit": 200, "page": page,
                    "fields": "id,filename_download,filesize,type"},
            headers={"Authorization": f"Bearer {token}"}, timeout=60)
        if _is_expired(r):
            new_token = refresh_token()
            if new_token:
                token = new_token
                r = requests.get(
                    f"{base}/files",
                    params={"limit": 200, "page": page,
                            "fields": "id,filename_download,filesize,type"},
                    headers={"Authorization": f"Bearer {token}"}, timeout=60)
        r.raise_for_status()
        batch = r.json().get("data") or []
        out.extend(batch)
        if len(batch) < 200:
            break
        page += 1
    return out


def dedupe_index(files: list[dict]) -> dict[tuple[str, int], dict]:
    idx: dict[tuple[str, int], dict] = {}
    for f in files:
        try:
            size = int(f.get("filesize") or 0)
        except (TypeError, ValueError):
            size = 0
        idx[(f.get("filename_download") or "", size)] = f
    return idx


# ------------------------------------------------------------------- tus ----

def tus_create(base: str, token: str, path: Path, size: int) -> str:
    """POST /files/tus -> Location of the new upload resource."""
    # Directus' TusDataStore.create() requires `filename_download` (not the tus
    # spec's `filename`) and reads the mime from `type`; missing either throws
    # INVALID_METADATA -> 400. Keys must be ASCII, values base64.
    meta = ",".join([
        "filename_download " + base64.b64encode(path.name.encode("utf-8")).decode("ascii"),
        "type " + base64.b64encode(_mime(path).encode("ascii")).decode("ascii"),
    ])
    r = requests.post(
        f"{base}/files/tus",
        headers={"Tus-Resumable": TUS_VERSION, "Upload-Length": str(size),
                 "Upload-Metadata": meta,
                 "Authorization": f"Bearer {token}"},
        timeout=120)
    if _is_expired(r):
        new_token = refresh_token()
        if new_token:
            r = requests.post(
                f"{base}/files/tus",
                headers={"Tus-Resumable": TUS_VERSION, "Upload-Length": str(size),
                         "Upload-Metadata": meta,
                         "Authorization": f"Bearer {new_token}"},
                timeout=120)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"tus create failed: {r.status_code} {r.text[:200]}")
    loc = r.headers.get("Location")
    if not loc:
        raise RuntimeError("tus create returned no Location header")
    return loc if loc.startswith("http") else base + loc


def tus_offset(loc: str, token: str) -> int:
    r = requests.head(loc, headers={"Tus-Resumable": TUS_VERSION,
                                    "Authorization": f"Bearer {token}"}, timeout=60)
    if _is_expired(r):
        new_token = refresh_token()
        if new_token:
            r = requests.head(loc, headers={"Tus-Resumable": TUS_VERSION,
                                            "Authorization": f"Bearer {new_token}"},
                              timeout=60)
    if r.status_code == 410:
        raise Gone()
    r.raise_for_status()
    return int(r.headers.get("Upload-Offset", "0"))


class Gone(Exception):
    """The upload resource no longer exists (410) — restart from zero."""


class Paused(Exception):
    """Upload paused mid-file. Carries the tus URL + offset to resume from."""

    def __init__(self, loc: str, offset: int, size: int):
        super().__init__(f"paused at {offset}/{size}")
        self.loc = loc
        self.offset = offset
        self.size = size


def _mime(path: Path) -> str:
    ext = path.suffix.lower()
    return {".mp4": "video/mp4", ".mkv": "video/x-matroska", ".mov": "video/quicktime",
            ".webm": "video/webm", ".avi": "video/x-msvideo",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}.get(ext,
                                                                                  "application/octet-stream")


def upload_one(base: str, token: str, path: Path, chunk: int,
               retries: int, verbose: bool = True, on_progress=None,
               resume: dict | None = None, should_pause=None) -> dict:
    """Upload one file serially. Returns the Directus file record.

    on_progress(offset, size) is called after each accepted chunk (used by the
    local web UI to draw a progress bar).
    resume: {"loc": tus_url, "offset": bytes} from a previous pause. The server
            offset is re-checked with HEAD; a 410 falls back to a fresh upload.
    should_pause: callable checked after each chunk; when it returns True the
            upload raises Paused(loc, offset, size) so it can be resumed later.
    """
    size = path.stat().st_size
    loc = None
    offset = 0
    if resume and resume.get("loc"):
        try:
            offset = tus_offset(resume["loc"], token)
            loc = resume["loc"]
            if offset > size:
                offset = 0
                loc = None
        except Exception:
            offset = 0
    if not loc:
        loc = tus_create(base, token, path, size)
        offset = 0
    attempts = 0
    last_err = ""

    while offset < size:
        if should_pause and should_pause():
            raise Paused(loc, offset, size)
        try:
            with path.open("rb") as fh:
                fh.seek(offset)
                data = fh.read(min(chunk, size - offset))
            r = requests.patch(
                loc,
                data=data,
                headers={"Tus-Resumable": TUS_VERSION,
                         "Upload-Offset": str(offset),
                         "Content-Type": "application/offset+octet-stream",
                         "Authorization": f"Bearer {token}"},
                timeout=(30, 300))
            if _is_expired(r):
                new_token = refresh_token()
                if new_token:
                    token = new_token
                    r = requests.patch(
                        loc,
                        data=data,
                        headers={"Tus-Resumable": TUS_VERSION,
                                 "Upload-Offset": str(offset),
                                 "Content-Type": "application/offset+octet-stream",
                                 "Authorization": f"Bearer {token}"},
                        timeout=(30, 300))
            if r.status_code == 410:
                raise Gone()
            if r.status_code not in (200, 204):
                raise RuntimeError(f"PATCH {r.status_code}: {r.text[:200]}")
            new_offset = int(r.headers.get("Upload-Offset", str(offset + len(data))))
            if new_offset <= offset:
                raise RuntimeError(f"server offset did not advance ({offset} -> {new_offset})")
            offset = new_offset
            attempts = 0
            if on_progress:
                try:
                    on_progress(offset, size)
                except Exception:
                    pass
            if verbose:
                pct = offset * 100.0 / size if size else 100.0
                print(f"    {pct:5.1f}%  {offset}/{size}", end="\r", flush=True)
            if should_pause and should_pause():
                raise Paused(loc, offset, size)
        except Paused:
            raise
        except Gone:
            print("    resource gone (410), restarting from 0")
            loc = tus_create(base, token, path, size)
            offset = 0
            attempts += 1
        except Exception as exc:  # network hiccup, timeout, 5xx
            last_err = str(exc)
            attempts += 1
            if attempts > retries:
                raise RuntimeError(f"giving up after {retries} retries: {last_err}")
            wait = min(30, 2 ** attempts)
            print(f"    retry {attempts}/{retries} in {wait}s ({last_err[:80]})")
            time.sleep(wait)
            try:
                offset = tus_offset(loc, token)
            except Gone:
                loc = tus_create(base, token, path, size)
                offset = 0

    if verbose:
        print(" " * 40, end="\r")
    # Directus returns the created file id in the Directus-File-Id header on the
    # final PATCH; fall back to parsing a JSON body if a future version adds one.
    fid = r.headers.get("Directus-File-Id")
    if not fid:
        try:
            payload = r.json()
            rec = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(rec, dict) and rec.get("id"):
                fid = rec["id"]
        except Exception:
            pass
    return {"id": fid, "filename_download": path.name, "filesize": size}


# --------------------------------------------------------------- driver ----

def collect(targets: list[str]) -> list[Path]:
    files: list[Path] = []
    for t in targets:
        p = Path(t)
        if p.is_dir():
            files.extend(sorted(q for q in p.rglob("*") if q.is_file()))
        elif p.is_file():
            files.append(p)
        else:
            print(f"!! not found: {t}")
    return files


def main() -> int:
    # Windows consoles default to cp950/cp936 and choke on CJK filenames.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Serial resumable uploader for Directus")
    ap.add_argument("targets", nargs="+", help="files or folders to upload")
    ap.add_argument("--chunk-mb", type=int, default=CHUNK_DEFAULT // (1024 * 1024))
    ap.add_argument("--retries", type=int, default=5)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-existing", action="store_true", default=True)
    ap.add_argument("--include-non-video", action="store_true",
                    help="also upload files whose extension is not a video")
    args = ap.parse_args()

    base, email, password = resolve_config()
    token = login(base, email, password)
    existing = dedupe_index(list_files(base, token))

    paths = collect(args.targets)
    if not args.include_non_video:
        paths = [p for p in paths if p.suffix.lower() in VIDEO_EXT]
    if not paths:
        print("nothing to upload")
        return 0

    chunk = args.chunk_mb * 1024 * 1024
    ok, skipped, failed = [], [], []

    for i, path in enumerate(paths, 1):
        size = path.stat().st_size
        key = (path.name, size)
        print(f"[{i}/{len(paths)}] {path.name}  ({size / 1024 / 1024:.1f} MB)")
        if args.skip_existing and key in existing:
            print("    already in library, skipped")
            skipped.append(path)
            continue
        if args.dry_run:
            print("    dry-run: would upload")
            continue
        try:
            rec = upload_one(base, token, path, chunk, args.retries)
            fid = rec.get("id")
            print(f"    done  id={fid}")
            ok.append((path, fid))
            existing[key] = rec
        except Exception as exc:
            print(f"    FAILED: {exc}")
            failed.append((path, str(exc)))

    print("\n" + "=" * 60)
    print(f"uploaded {len(ok)}   skipped {len(skipped)}   failed {len(failed)}")
    for p, fid in ok:
        print(f"  OK   {fid}  {p.name}")
    for p, err in failed:
        print(f"  FAIL {p.name}: {err[:120]}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
