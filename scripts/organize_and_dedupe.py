import os, json, re, shutil

root = r"D:\PARK\CRVedio\片"
merged = r"D:\PARK\CRVedio\merged"
unfinished = r"D:\PARK\CRVedio\_未完成"
bad_dir = os.path.join(unfinished, "损坏MP4")
kept_root = r"D:\PARK\CRVedio\phone\视频"
data = json.load(open(r"D:\PARK\CRVedio\pian_analysis.json", encoding="utf-8"))
good = [p for p, _ in data["good"]]
bad = data["bad"]
dups = data["dups"]

os.makedirs(bad_dir, exist_ok=True)
log = []
moved_dup = moved_bad = moved_merged = moved_kept = moved_titles = 0

def unique_dst(dst):
    if not os.path.exists(dst):
        return dst
    b, e = os.path.splitext(dst)
    n = 2
    while os.path.exists(f"{b}_{n}{e}"):
        n += 1
    return f"{b}_{n}{e}"

# 1) exact duplicates in 片: keep best-named one, move rest
dup_paths = set()
for size, group in dups:
    def rank(p):
        n = os.path.basename(p)
        return (bool(re.search(r"\(\d+\)\.[^.]+$", n)), len(n))
    keep = sorted(group, key=rank)[0]
    for p in group:
        if p == keep:
            continue
        dup_paths.add(p)
        d = unique_dst(os.path.join(root, "_重复", os.path.basename(p)))
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.move(p, d)
        moved_dup += 1
        log.append(f"DUP  {p} -> {d}")

# 2) broken mp4 -> _未完成\损坏MP4
bad_set = set(bad)
for p in bad:
    d = unique_dst(os.path.join(bad_dir, os.path.basename(p)))
    shutil.move(p, d)
    moved_bad += 1
    log.append(f"BAD  {p} -> {d}")

# 3) incomplete kept dirs from phone\视频 -> _未完成 (with their playlists)
kept_dirs = [d for d in os.listdir(kept_root) if os.path.isdir(os.path.join(kept_root, d))]
for d in kept_dirs:
    src = os.path.join(kept_root, d)
    dst = os.path.join(unfinished, "视频目录", d)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    moved_kept += 1
    log.append(f"KEPT {src} -> {dst}")

for e in os.listdir(kept_root):
    p = os.path.join(kept_root, e)
    if os.path.isfile(p) and e.endswith(".m3u8"):
        txt = open(p, encoding="utf-8", errors="replace").read(4000)
        m = re.search(r"/([^/]+)/0\.(key|ts)", txt)
        hd = ("." + m.group(1).lstrip(".")) if m else None
        if hd is not None and os.path.isdir(os.path.join(unfinished, "视频目录", hd)):
            dst = unique_dst(os.path.join(unfinished, "视频目录", e))
            shutil.move(p, dst)
            moved_titles += 1
            log.append(f"TITLE {p} -> {dst}")

# 4) remaining good files -> merged (preserve subfolder structure)
for p in good:
    if p in dup_paths or p in bad_set:
        continue
    rel = os.path.relpath(p, root)
    dst = os.path.join(merged, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        if os.path.getsize(dst) == os.path.getsize(p):
            d = unique_dst(os.path.join(root, "_重复", os.path.basename(p)))
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.move(p, d)
            moved_dup += 1
            log.append(f"DUPX {p} -> {d}")
            continue
        dst = unique_dst(dst)
    shutil.move(p, dst)
    moved_merged += 1
    log.append(f"MOVE {p} -> {dst}")

# verify
def count_mp4(p):
    n = 0
    for cur, d, files in os.walk(p):
        n += sum(1 for f in files if f.lower().endswith(".mp4"))
    return n

summary = [
    f"moved_to_重复={moved_dup}",
    f"moved_to_未完成_损坏={moved_bad}",
    f"moved_to_merged={moved_merged}",
    f"incomplete_dirs_moved={moved_kept}",
    f"title_playlists_moved={moved_titles}",
    f"merged_mp4_total_now={count_mp4(merged)}",
    f"未完成_mp4_now={count_mp4(unfinished)}",
    f"media_left_in_片={count_mp4(root)}",
]
open(r"D:\PARK\CRVedio\pian_organize.out.txt", "w", encoding="utf-8").write("\n".join(summary + ["---"] + log))
print("done")
