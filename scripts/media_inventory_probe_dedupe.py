import os, re, json, subprocess, shutil, hashlib
from collections import defaultdict

root = r"D:\PARK\CRVedio\片"
base = r"D:\PARK\CRVedio\phone\视频"
ffprobe = shutil.which("ffprobe")
lines = []

def lcs(a, b):
    # longest common substring length (DP, ok for short strings)
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i-1]
        for j in range(1, len(b) + 1):
            if ai == b[j-1]:
                cur[j] = prev[j-1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best

# titles of kept incomplete dirs
titles = {}
for e in os.listdir(base):
    p = os.path.join(base, e)
    if e.endswith(".m3u8") and os.path.isfile(p):
        txt = open(p, encoding="utf-8", errors="replace").read(4000)
        m = re.search(r"/([^/]+)/0\.(key|ts)", txt)
        if m:
            titles["." + m.group(1).lstrip(".")] = e[:-5]

media = []
for cur, dirs, files in os.walk(root):
    for fn in files:
        p = os.path.join(cur, fn)
        if fn.lower().endswith((".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".ts")):
            media.append(p)

lines.append(f"media_files={len(media)}")
lines.append("--- 7 kept dirs: best title match in 片 (longest common substring) ---")
for d, t in sorted(titles.items()):
    best = (0, "")
    for p in media:
        n = os.path.basename(p)
        v = lcs(t, n)
        if v > best[0]:
            best = (v, n)
    lines.append(f"{d}: title={t[:40]!r} best_lcs={best[0]} file={best[1][:60]!r}")
lines.append(f".882198ad7803dbf04bbc1d87a77e2cd7: (no title) - cannot match")

# probe all media
lines.append("--- probe results ---")
bad = []
good = []
for p in media:
    r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        dur = float(r.stdout.strip())
    except ValueError:
        dur = 0.0
    if r.returncode != 0 or dur <= 0:
        bad.append((p, r.stderr.strip()[-100:]))
    else:
        good.append((p, dur))
lines.append(f"probe_ok={len(good)} probe_bad={len(bad)}")
for p, err in bad:
    lines.append(f"  BAD {os.path.basename(p)!r} size={os.path.getsize(p)} err={err[:80]!r}")

# duplicates: group by size, then md5
by_size = defaultdict(list)
for p, _ in good:
    by_size[os.path.getsize(p)].append(p)
dups = []
for size, group in by_size.items():
    if len(group) < 2:
        continue
    hashes = defaultdict(list)
    for p in group:
        h = hashlib.md5()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        hashes[h.hexdigest()].append(p)
    for h, g in hashes.items():
        if len(g) > 1:
            dups.append((size, g))
lines.append(f"--- exact duplicates: {len(dups)} groups, extra bytes={sum(s*(len(g)-1) for s,g in dups)/2**30:.2f} GB ---")
for s, g in sorted(dups, key=lambda x: -x[0])[:25]:
    lines.append(f"  {s/2**20:.1f} MB x{len(g)}: {[os.path.basename(x)[:50] for x in g]}")

# name groups: same normalized title (strip (n))
groups = defaultdict(list)
for p, _ in good:
    n = os.path.splitext(os.path.basename(p))[0]
    n = re.sub(r"\(\d+\)$", "", n).strip()
    groups[n].append(p)
multi = {k: v for k, v in groups.items() if len(v) > 1}
lines.append(f"--- name groups with multiple entries: {len(multi)} ---")
dup_paths = {p for s, g in dups for p in g}
for k, v in sorted(multi.items(), key=lambda x: -sum(os.path.getsize(p) for p in x[1]))[:25]:
    info = [(os.path.basename(p)[-30:], os.path.getsize(p)//2**20, "DUP" if p in dup_paths else "UNIQ") for p in v]
    lines.append(f"  {k[:50]!r}: {info}")

open(r"D:\PARK\CRVedio\pian_analysis.out.txt", "w", encoding="utf-8").write("\n".join(lines))
json.dump({"good": good, "bad": [p for p, _ in bad], "dups": dups}, open(r"D:\PARK\CRVedio\pian_analysis.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("done")
