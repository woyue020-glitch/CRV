#!/usr/bin/env python3
"""Local web UI for uploading videos to the Directus media library.

Runs a tiny HTTP server on 127.0.0.1 only. The browser page lists the folders
under the workspace, lets you tick videos or whole folders, and uploads the
selection ONE FILE AT A TIME through upload_to_directus.py (same tus path, same
dedupe rule: same filename_download + filesize is skipped).

Usage:
    python scripts/upload_ui.py            # then open http://127.0.0.1:8765
    python scripts/upload_ui.py --port 9000
    python scripts/upload_ui.py --root "D:\\PARK\\CRVedio"
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upload_to_directus as up  # noqa: E402

ROOT = Path(r"D:\PARK\CRVedio")
STATE = {
    "running": False,
    "paused": False,
    "queue": [],          # [{path, name, size, status, offset, id, error}]
    "current": None,
    "started": None,
    "finished": None,
    "log": [],
    "concurrency": 2,     # parallel uploads for small files
    "big_mb": 50,         # files >= this size upload alone, serially
}
LOCK = threading.Lock()
STOP = threading.Event()
PAUSE = threading.Event()

# Resume state survives a restart: rel -> {loc, offset, size}
RESUME_FILE = Path(__file__).with_name(".upload_resume.json")
RESUME: dict[str, dict] = {}
RESUME_LOCK = threading.Lock()

VIDEO_EXT = up.VIDEO_EXT


def load_resume() -> None:
    global RESUME
    try:
        RESUME = json.loads(RESUME_FILE.read_text(encoding="utf-8"))
        if not isinstance(RESUME, dict):
            RESUME = {}
    except Exception:
        RESUME = {}


def save_resume() -> None:
    try:
        with RESUME_LOCK:
            RESUME_FILE.write_text(json.dumps(RESUME, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    except Exception:
        pass


# ------------------------------------------------------------------ helpers --

def human(n: int) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} GB"


def safe_rel(p: Path) -> str:
    """Path relative to ROOT, POSIX style; refuses anything outside ROOT."""
    p = p.resolve()
    try:
        rel = p.relative_to(ROOT.resolve())
    except ValueError:
        raise PermissionError("outside workspace")
    return rel.as_posix()


def resolve_rel(rel: str) -> Path:
    p = (ROOT / rel).resolve()
    try:
        p.relative_to(ROOT.resolve())
    except ValueError:
        raise PermissionError("outside workspace")
    return p


def list_dir(rel: str) -> dict:
    d = resolve_rel(rel) if rel else ROOT
    if not d.is_dir():
        raise FileNotFoundError(rel)
    dirs, files = [], []
    for entry in sorted(d.iterdir(), key=lambda x: x.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            dirs.append({"name": entry.name, "rel": safe_rel(entry)})
        elif entry.suffix.lower() in VIDEO_EXT:
            st = entry.stat()
            files.append({
                "name": entry.name,
                "rel": safe_rel(entry),
                "size": st.st_size,
                "size_h": human(st.st_size),
            })
    return {"rel": safe_rel(d) if d != ROOT else "", "dirs": dirs, "files": files}


def collect_videos(rel: str) -> list[dict]:
    """Every video under rel (recursive), as {rel, name, size}."""
    d = resolve_rel(rel) if rel else ROOT
    out = []
    for p in sorted(d.rglob("*")):
        if p.is_file() and p.suffix.lower() in VIDEO_EXT:
            out.append({"rel": safe_rel(p), "name": p.name, "size": p.stat().st_size})
    return out


# ------------------------------------------------------------------ upload ---

def _upload_entry(base: str, token: str, i: int, existing: dict) -> None:
    """Upload one queue entry. Runs in a worker thread for small files."""
    e = STATE["queue"][i]
    path = resolve_rel(e["rel"])
    key = (path.name, path.stat().st_size)
    with LOCK:
        STATE["queue"][i]["status"] = "checking"
    if key in existing:
        with LOCK:
            STATE["queue"][i]["status"] = "skipped"
            STATE["log"].append(f"skip  {path.name}  (already in library)")
        return
    with LOCK:
        STATE["queue"][i]["status"] = "uploading"
        STATE["log"].append(f"start {path.name}")

    def on_progress(off, size, idx=i):
        with LOCK:
            STATE["queue"][idx]["offset"] = off

    resume = RESUME.get(e["rel"])
    try:
        rec = up.upload_one(base, token, path, up.CHUNK_DEFAULT, 5,
                            verbose=False, on_progress=on_progress,
                            resume=resume, should_pause=PAUSE.is_set)
        fid = rec.get("id")
        with LOCK:
            STATE["queue"][i]["status"] = "done"
            STATE["queue"][i]["id"] = fid
            STATE["queue"][i]["offset"] = path.stat().st_size
            STATE["log"].append(f"done  {fid}  {path.name}")
        existing[key] = rec
        with RESUME_LOCK:
            RESUME.pop(e["rel"], None)
        save_resume()
    except up.Paused as p:
        with LOCK:
            STATE["queue"][i]["status"] = "paused"
            STATE["queue"][i]["offset"] = p.offset
            STATE["log"].append(f"paused  {path.name}  at {p.offset}/{p.size}")
        with RESUME_LOCK:
            RESUME[e["rel"]] = {"loc": p.loc, "offset": p.offset, "size": p.size}
        save_resume()
    except Exception as exc:
        with LOCK:
            STATE["queue"][i]["status"] = "failed"
            STATE["queue"][i]["error"] = str(exc)[:300]
            STATE["log"].append(f"FAIL  {path.name}: {str(exc)[:200]}")


def run_queue(entries: list[dict]) -> None:
    pool = None
    try:
        base, email, password = up.resolve_config()
        token = up.set_credentials(base, email, password)
        existing = up.dedupe_index(up.list_files(base, token))
        big = STATE["big_mb"] * 1024 * 1024
        workers = max(1, int(STATE["concurrency"]))
        pool = ThreadPoolExecutor(max_workers=workers)
        futures = []

        for i, e in enumerate(entries):
            if STOP.is_set() or PAUSE.is_set():
                break
            if STATE["queue"][i]["status"] in ("done", "skipped"):
                continue
            size = STATE["queue"][i]["size"]
            if size >= big:
                # Big files go alone: wait for any small-file workers first.
                for f in futures:
                    f.result()
                futures = []
                with LOCK:
                    STATE["current"] = i
                _upload_entry(base, token, i, existing)
            else:
                with LOCK:
                    STATE["current"] = i
                futures.append(pool.submit(_upload_entry, base, token, i, existing))

        for f in futures:
            try:
                f.result()
            except Exception:
                pass
    except Exception as exc:
        with LOCK:
            STATE["log"].append(f"ERROR in run_queue: {str(exc)[:200]}")
    finally:
        if pool is not None:
            pool.shutdown(wait=True)
        with LOCK:
            STATE["running"] = False
            STATE["paused"] = PAUSE.is_set()
            STATE["finished"] = time.time()


# ------------------------------------------------------------------ server ---

PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>上传到媒体库</title>
<style>
  :root { --bg:#0f1115; --panel:#171a21; --line:#262b36; --text:#e6e8ee; --muted:#8b93a7;
          --accent:#4c8dff; --ok:#3fb950; --bad:#f85149; --warn:#d29922; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text);
         font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif; }
  header { padding:14px 20px; border-bottom:1px solid var(--line); display:flex;
           align-items:center; gap:14px; flex-wrap:wrap; }
  h1 { font-size:16px; margin:0; font-weight:600; }
  .path { color:var(--muted); font-size:13px; }
  main { display:grid; grid-template-columns:minmax(0,1fr) 360px; gap:0; height:calc(100vh - 53px); }
  .left { padding:16px 20px; overflow:auto; }
  .right { border-left:1px solid var(--line); padding:16px; overflow:auto; background:var(--panel); }
  .crumb { margin-bottom:12px; font-size:13px; color:var(--muted); }
  .crumb a { color:var(--accent); cursor:pointer; text-decoration:none; }
  .row { display:flex; align-items:center; gap:10px; padding:7px 10px; border-radius:6px; }
  .row:hover { background:#1c2029; }
  .dirrow { cursor:pointer; }
  .dirrow:hover .name { color:var(--accent); }
  .row .name { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .row .size { color:var(--muted); font-size:12px; white-space:nowrap; }
  .row .go { color:var(--accent); cursor:pointer; font-size:12px; }
  input[type=checkbox] { width:16px; height:16px; accent-color:var(--accent); }
  .btn { background:var(--accent); color:#fff; border:0; border-radius:6px; padding:8px 14px;
         font-size:13px; cursor:pointer; }
  .btn:disabled { opacity:.45; cursor:not-allowed; }
  .btn.ghost { background:transparent; border:1px solid var(--line); color:var(--text); }
  .toolbar { display:flex; gap:8px; margin-bottom:12px; flex-wrap:wrap; }
  .bar { height:6px; background:#222733; border-radius:3px; overflow:hidden; margin-top:4px; }
  .bar > i { display:block; height:100%; background:var(--accent); width:0; }
  .qitem { padding:8px 0; border-bottom:1px solid var(--line); }
  .qitem .top { display:flex; gap:8px; align-items:baseline; }
  .qitem .nm { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .st { font-size:11px; padding:1px 6px; border-radius:4px; background:#222733; color:var(--muted); }
  .st.uploading { color:var(--accent); } .st.done { color:var(--ok); }
  .st.failed { color:var(--bad); } .st.skipped { color:var(--warn); }
  .st.paused { color:var(--warn); }
  .log { font:11px/1.5 ui-monospace,Consolas,monospace; color:var(--muted); white-space:pre-wrap;
         margin-top:12px; max-height:180px; overflow:auto; }
  .empty { color:var(--muted); padding:20px 10px; }
  .hint { color:var(--muted); font-size:12px; margin-top:8px; }
</style>
</head>
<body>
<header>
  <h1>上传到媒体库</h1>
  <span class="path" id="rootPath"></span>
</header>
<main>
  <section class="left">
    <div class="crumb" id="crumb"></div>
    <div class="toolbar">
      <button class="btn ghost" id="selAll">全选本页视频</button>
      <button class="btn ghost" id="selDir">选中当前文件夹（含子目录）</button>
      <button class="btn ghost" id="clearSel">清空选择</button>
      <span class="hint" id="selCount"></span>
    </div>
    <div id="list"></div>
  </section>
  <aside class="right">
    <div style="display:flex;gap:8px;align-items:center;margin-bottom:10px;">
      <button class="btn" id="start">开始上传</button>
      <button class="btn ghost" id="pause">暂停</button>
      <button class="btn ghost" id="resume">继续</button>
      <button class="btn ghost" id="stop">停止</button>
      <button class="btn ghost" id="reset">清空队列</button>
    </div>
    <div class="hint" id="summary">队列为空</div>
    <div id="queue"></div>
    <div class="log" id="log"></div>
  </aside>
</main>
<script>
const $ = (s) => document.querySelector(s);
let curRel = '';
let selected = new Map();   // rel -> {rel, name, size}
let pollTimer = null;

function fmt(n) {
  n = Number(n || 0);
  const u = ['B','KB','MB','GB']; let i = 0;
  while (n >= 1024 && i < 3) { n /= 1024; i++; }
  return (i ? n.toFixed(1) : n) + ' ' + u[i];
}
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.text()).slice(0, 300));
  return r.json();
}

async function loadDir(rel) {
  curRel = rel;
  const d = await api('/api/list?rel=' + encodeURIComponent(rel));
  $('#rootPath').textContent = d.rel || '(工作区根目录)';
  const parts = (d.rel || '').split('/').filter(Boolean);
  let acc = '', html = '<a data-rel="">根目录</a>';
  for (const p of parts) {
    acc = acc ? acc + '/' + p : p;
    html += ' / <a data-rel="' + esc(acc) + '">' + esc(p) + '</a>';
  }
  $('#crumb').innerHTML = html;
  $('#crumb').querySelectorAll('a').forEach(a => a.onclick = () => loadDir(a.dataset.rel));

  let h = '';
  for (const dir of d.dirs) {
    const all = selected.has(dir.rel + '/*');
    h += '<div class="row dirrow" data-open="' + esc(dir.rel) + '">' +
         '<input type="checkbox" data-dir="' + esc(dir.rel) + '" ' + (all ? 'checked' : '') + '>' +
         '<span class="name">📁 ' + esc(dir.name) + '</span>' +
         '<span class="go">打开 ›</span></div>';
  }
  for (const f of d.files) {
    const on = selected.has(f.rel);
    h += '<div class="row"><input type="checkbox" data-file="' + esc(f.rel) + '" ' + (on ? 'checked' : '') + '>' +
         '<span class="name">🎬 ' + esc(f.name) + '</span>' +
         '<span class="size">' + esc(f.size_h) + '</span></div>';
  }
  $('#list').innerHTML = h || '<div class="empty">这个文件夹里没有视频。</div>';

  $('#list').querySelectorAll('input[data-file]').forEach(cb => {
    cb.onchange = () => {
      const rel = cb.dataset.file;
      if (cb.checked) {
        const row = cb.closest('.row');
        selected.set(rel, { rel, name: row.querySelector('.name').textContent.replace(/^🎬 /, ''),
                            size: 0 });
      } else selected.delete(rel);
      renderSel();
    };
  });
  $('#list').querySelectorAll('input[data-dir]').forEach(cb => {
    cb.onchange = async () => {
      const rel = cb.dataset.dir;
      if (cb.checked) {
        const vids = await api('/api/collect?rel=' + encodeURIComponent(rel));
        for (const v of vids.files) selected.set(v.rel, v);
        selected.set(rel + '/*', { rel: rel + '/*', name: rel.split('/').pop(), size: 0 });
      } else {
        selected.delete(rel + '/*');
        for (const k of [...selected.keys()]) if (k.startsWith(rel + '/')) selected.delete(k);
      }
      renderSel();
    };
  });
  // The whole folder row opens it; the checkbox only toggles selection.
  $('#list').querySelectorAll('.dirrow').forEach(row => {
    row.onclick = (ev) => {
      if (ev.target && ev.target.tagName === 'INPUT') return;
      loadDir(row.dataset.open);
    };
  });
}

function renderSel() {
  const n = [...selected.keys()].filter(k => !k.endsWith('/*')).length;
  $('#selCount').textContent = n ? `已选 ${n} 个视频` : '未选择';
}

$('#selAll').onclick = () => {
  $('#list').querySelectorAll('input[data-file]').forEach(cb => { cb.checked = true; cb.onchange(); });
};
$('#selDir').onclick = async () => {
  const vids = await api('/api/collect?rel=' + encodeURIComponent(curRel));
  for (const v of vids.files) selected.set(v.rel, v);
  renderSel();
  await loadDir(curRel);
};
$('#clearSel').onclick = () => { selected.clear(); renderSel(); loadDir(curRel); };

async function startUpload() {
  const files = [...selected.values()].filter(v => !v.rel.endsWith('/*'));
  if (!files.length) { alert('先选视频'); return; }
  const r = await api('/api/start', { method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({ files: files.map(f => ({ rel: f.rel })) }) });
  if (r.error) { alert(r.error); return; }
  startPolling();
}
$('#stop').onclick = () => api('/api/stop', { method:'POST' });
$('#pause').onclick = () => api('/api/pause', { method:'POST' });
$('#resume').onclick = async () => {
  const r = await api('/api/resume', { method:'POST' });
  if (r.error) { alert(r.error); return; }
  startPolling();
};
$('#reset').onclick = () => api('/api/reset', { method:'POST' }).then(renderQueue);
$('#start').onclick = startUpload;

function startPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    const s = await api('/api/state');
    renderQueue(s);
    if (!s.running) { clearInterval(pollTimer); pollTimer = null; }
  }, 700);
}

function renderQueue(s) {
  const q = s.queue || [];
  const done = q.filter(x => x.status === 'done').length;
  const fail = q.filter(x => x.status === 'failed').length;
  const skip = q.filter(x => x.status === 'skipped').length;
  const paused = q.filter(x => x.status === 'paused').length;
  $('#summary').textContent = q.length
    ? `${s.running ? '上传中' : (s.paused ? '已暂停' : '已停止')} · 完成 ${done} · 跳过 ${skip} · 失败 ${fail}${paused ? ' · 暂停 ' + paused : ''} / 共 ${q.length}`
    : '队列为空';
  $('#queue').innerHTML = q.map((it, i) => {
    const pct = it.size ? Math.min(100, (it.offset || 0) * 100 / it.size) : 0;
    const st = it.status || 'pending';
    return `<div class="qitem"><div class="top">
      <span class="nm" title="${esc(it.name)}">${esc(it.name)}</span>
      <span class="st ${st}">${st}</span></div>
      <div class="bar"><i style="width:${pct}%"></i></div>
      ${it.error ? `<div class="hint" style="color:var(--bad)">${esc(it.error)}</div>` : ''}
      </div>`;
  }).join('');
  $('#log').textContent = (s.log || []).slice(-40).join('\n');
}

(async () => {
  await loadDir('');
  const s = await api('/api/state');
  renderQueue(s);
  if (s.running) startPolling();
})();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path == "/":
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif u.path == "/api/list":
                self._json(list_dir(q.get("rel", [""])[0]))
            elif u.path == "/api/collect":
                self._json({"files": collect_videos(q.get("rel", [""])[0])})
            elif u.path == "/api/state":
                with LOCK:
                    self._json(STATE)
            else:
                self._json({"error": "not found"}, 404)
        except Exception as exc:
            self._json({"error": str(exc)}, 400)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == "/api/start":
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                files = payload.get("files") or []
                if not files:
                    self._json({"error": "no files"})
                    return
                with LOCK:
                    if STATE["running"]:
                        self._json({"error": "already running"})
                        return
                    # Resolve every path BEFORE flipping running=True, so a bad
                    # path cannot leave the server stuck in a "running" state.
                    queue = []
                    for f in files:
                        p = resolve_rel(f["rel"])
                        queue.append({
                            "rel": f["rel"], "name": p.name,
                            "size": p.stat().st_size, "status": "pending",
                            "offset": 0, "id": None, "error": None,
                        })
                    STATE["queue"] = queue
                    STATE["running"] = True
                    STATE["started"] = time.time()
                    STATE["finished"] = None
                    STATE["log"] = []
                STOP.clear()
                PAUSE.clear()
                STATE["paused"] = False
                threading.Thread(target=run_queue, args=(STATE["queue"],), daemon=True).start()
                self._json({"ok": True})
            elif u.path == "/api/pause":
                PAUSE.set()
                self._json({"ok": True})
            elif u.path == "/api/resume":
                with LOCK:
                    if STATE["running"]:
                        self._json({"error": "already running"})
                        return
                    # Re-queue only what did not finish; keep done/skipped.
                    todo = [i for i, it in enumerate(STATE["queue"])
                            if it["status"] in ("paused", "pending", "failed")]
                    if not todo:
                        self._json({"error": "nothing to resume"})
                        return
                    for i in todo:
                        STATE["queue"][i]["status"] = "pending"
                        STATE["queue"][i]["error"] = None
                    STATE["running"] = True
                    STATE["paused"] = False
                    STATE["finished"] = None
                    STATE["log"].append(f"resume  {len(todo)} file(s)")
                STOP.clear()
                PAUSE.clear()
                threading.Thread(target=run_queue, args=(STATE["queue"],), daemon=True).start()
                self._json({"ok": True})
            elif u.path == "/api/stop":
                STOP.set()
                PAUSE.clear()
                self._json({"ok": True})
            elif u.path == "/api/reset":
                with LOCK:
                    if STATE["running"]:
                        self._json({"error": "still running"})
                        return
                    STATE["queue"] = []
                    STATE["log"] = []
                    STATE["current"] = None
                self._json({"ok": True})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as exc:
            self._json({"error": str(exc)}, 400)


def main() -> int:
    global ROOT
    ap = argparse.ArgumentParser(description="Local upload UI for Directus")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args()
    ROOT = Path(args.root).resolve()
    if not ROOT.is_dir():
        sys.exit(f"root not found: {ROOT}")
    load_resume()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"upload UI: http://127.0.0.1:{args.port}   root={ROOT}")
    print("Ctrl+C to stop")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
