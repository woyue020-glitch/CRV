import os, re, json, shutil

base = r"D:\PARK\CRVedio\phone\视频"
summary = json.load(open(r"D:\PARK\CRVedio\merge_summary.json", encoding="utf-8"))
ok = {x["dir"] for x in summary if x["status"] == "OK"}
fail = {x["dir"] for x in summary if x["status"] == "FAIL"}

# titles per dir
titles_by_dir = {}
for e in os.listdir(base):
    p = os.path.join(base, e)
    if not e.endswith(".m3u8") or not os.path.isfile(p):
        continue
    txt = open(p, encoding="utf-8", errors="replace").read(4000)
    m = re.search(r"/([^/]+)/0\.(key|ts)", txt)
    if m:
        titles_by_dir.setdefault("." + m.group(1).lstrip("."), []).append(e[:-5])

# 1) manifest before deleting anything
manifest = {"merged": [], "kept_incomplete": []}
for x in summary:
    rec = {"dir": x["dir"], "titles": titles_by_dir.get(x["dir"], [])}
    if x["status"] == "OK":
        rec.update({"mp4": x["out"], "mp4_size": x["size"]})
        manifest["merged"].append(rec)
    else:
        rec.update({"reason_segs": x["segs"]})
        manifest["kept_incomplete"].append(rec)
json.dump(manifest, open(r"D:\PARK\CRVedio\merged_manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

def dir_size(p):
    t = 0
    for cur, d, files in os.walk(p):
        for fn in files:
            try: t += os.path.getsize(os.path.join(cur, fn))
            except OSError: pass
    return t

# 2) delete merged source dirs (exact name match only)
freed = 0
deleted = []
for d in sorted(os.listdir(base)):
    full = os.path.join(base, d)
    if os.path.isdir(full) and d in ok:
        freed += dir_size(full)
        shutil.rmtree(full)
        deleted.append(d)

# 3) delete top-level m3u8 of merged dirs
top_deleted = 0
kept_titles = []
for e in sorted(os.listdir(base)):
    p = os.path.join(base, e)
    if not e.endswith(".m3u8") or not os.path.isfile(p):
        continue
    txt = open(p, encoding="utf-8", errors="replace").read(4000)
    m = re.search(r"/([^/]+)/0\.(key|ts)", txt)
    hd = ("." + m.group(1).lstrip(".")) if m else None
    if hd in ok:
        os.remove(p)
        top_deleted += 1
    else:
        kept_titles.append(e)

# 4) verify
dirs_left = [d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))]
tops_left = [e for e in os.listdir(base) if os.path.isfile(os.path.join(base, e))]
mp4s = []
for cur, d, files in os.walk(r"D:\PARK\CRVedio\merged"):
    for fn in files:
        if fn.lower().endswith(".mp4"):
            mp4s.append(os.path.join(cur, fn))
lines = [
    f"deleted_source_dirs={len(deleted)}",
    f"deleted_top_m3u8={top_deleted}",
    f"freed_GB={freed/2**30:.2f}",
    f"dirs_left={len(dirs_left)} expected 7: {sorted(dirs_left) == sorted(fail)}",
    f"top_files_left={len(tops_left)} (all should belong to kept dirs)",
    f"kept_titles={len(kept_titles)}",
    f"mp4_count_after={len(mp4s)} expected 268",
    f"manifest_saved=D:\\PARK\\CRVedio\\merged_manifest.json",
]
open(r"D:\PARK\CRVedio\cleanup.out.txt", "w", encoding="utf-8").write("\n".join(lines))
print("done")
