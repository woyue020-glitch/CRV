import os, re, subprocess, shutil, time, json

base = r"D:\PARK\CRVedio\phone\视频"
outroot = r"D:\PARK\CRVedio\merged"
os.makedirs(outroot, exist_ok=True)
report_path = r"D:\PARK\CRVedio\merge_all.out.txt"
ffmpeg = shutil.which("ffmpeg")
report = open(report_path, "w", encoding="utf-8", buffering=1)

def log(msg):
    report.write(msg + "\n")

# map title playlist -> hidden dir
mapping = {}
for name in sorted(os.listdir(base)):
    p = os.path.join(base, name)
    if not os.path.isfile(p) or not name.endswith(".m3u8"):
        continue
    txt = open(p, encoding="utf-8", errors="replace").read(6000)
    m = re.search(r"/([^/]+)/0\.key", txt)
    if not m:
        m = re.search(r"/([^/]+)/0\.ts", txt)
    if m:
        mapping[m.group(1)] = name[:-5]  # strip .m3u8

dirs = sorted(e for e in os.listdir(base) if os.path.isdir(os.path.join(base, e)))
log(f"dirs={len(dirs)} mapped_titles={len(mapping)} ffmpeg={ffmpeg}")

illegal = set('<>:"/\\|?*')
used_names = set()
jobs = []
for d in dirs:
    title = mapping.get(d)
    if title:
        outdir = outroot
        outname = title + ".mp4"
    else:
        outdir = os.path.join(outroot, "_no_title")
        outname = d.lstrip(".") + ".mp4"
    outname = "".join("_" if c in illegal else c for c in outname)
    key = outname.lower()
    n = 2
    base_outname = outname
    while key in used_names:
        outname = base_outname[:-4] + f"_{n}.mp4"
        key = outname.lower()
        n += 1
    used_names.add(key)
    os.makedirs(outdir, exist_ok=True)
    jobs.append((d, os.path.join(outdir, outname), bool(title)))

results = []
for idx, (d, out, has_title) in enumerate(jobs, 1):
    sd = os.path.join(base, d)
    t0 = time.time()
    lm = os.path.join(sd, "0.lm3u8")
    if os.path.exists(lm):
        txt = open(lm, encoding="utf-8", errors="replace").read()
    else:
        # fallback: build playlist from hash playlist key line + numeric ts files
        hash_pl = os.path.join(sd, d.lstrip(".") + ".m3u8")
        iv = "0x00000000000000000000000000000000"
        if os.path.exists(hash_pl):
            htxt = open(hash_pl, encoding="utf-8", errors="replace").read(6000)
            m = re.search(r"IV=(0x[0-9a-fA-F]+)", htxt)
            if m:
                iv = m.group(1)
        ts_sorted = sorted((n for n in os.listdir(sd) if re.fullmatch(r"\d+\.ts", n)), key=lambda x: int(x[:-3]))
        txt = '#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXT-X-KEY:METHOD=AES-128,URI="file:///0.key",IV=' + iv + "\n#EXT-X-MEDIA-SEQUENCE:0\n"
        for ts in ts_sorted:
            txt += f"#EXTINF:5.000,\nfile:///{ts}\n"
        txt += "#EXT-X-ENDLIST\n"
    segs = re.findall(r"(\d+\.ts)\s*$", txt, flags=re.M)
    missing = [s for s in segs if not os.path.exists(os.path.join(sd, s))]
    txt2 = re.sub(r'URI="file://[^"]*/0\.key"', 'URI="0.key"', txt)
    txt2 = re.sub(r"file:///\S+/(\d+\.ts)", r"\1", txt2)
    local_pl = os.path.join(sd, "_local.m3u8")
    open(local_pl, "w", encoding="utf-8").write(txt2)
    try:
        r = subprocess.run([ffmpeg, "-y", "-allowed_extensions", "ALL", "-i", local_pl, "-c", "copy", "-movflags", "+faststart", out],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        err_tail = "\n".join(r.stderr.splitlines()[-30:])
    finally:
        try: os.remove(local_pl)
        except OSError: pass
    elapsed = round(time.time() - t0, 1)
    if r.returncode != 0:
        try: os.remove(out)
        except OSError: pass
        log(f"[{idx}/{len(jobs)}] FAIL dir={d} out={os.path.basename(out)} exit={r.returncode} segs={len(segs)} missing={len(missing)} elapsed={elapsed}s")
        log(f"  stderr_tail: {err_tail[-800:]!r}")
        results.append({"dir": d, "out": out, "status": "FAIL", "exit": r.returncode, "segs": len(segs), "missing": missing})
    else:
        size = os.path.getsize(out)
        warn = sum(1 for ln in r.stderr.splitlines() if "failed" in ln.lower() or "skipping" in ln.lower())
        log(f"[{idx}/{len(jobs)}] OK dir={d} out={os.path.basename(out)} size={size} segs={len(segs)} missing={len(missing)} warn_lines={warn} elapsed={elapsed}s title={has_title}")
        if missing:
            log(f"  MISSING_SEGS {missing[:20]!r}")
        results.append({"dir": d, "out": out, "status": "OK", "size": size, "segs": len(segs), "missing": missing, "warn": warn})

ok = sum(1 for x in results if x["status"] == "OK")
fail = len(results) - ok
log(f"DONE ok={ok} fail={fail} total={len(results)}")
with open(r"D:\PARK\CRVedio\merge_summary.json", "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=1)
report.close()
print("done")
