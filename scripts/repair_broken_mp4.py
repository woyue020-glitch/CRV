import os, subprocess, shutil

bad_dir = r"D:\PARK\CRVedio\_未完成\损坏MP4"
out_dir = r"D:\PARK\CRVedio\_未完成\修复尝试"
os.makedirs(out_dir, exist_ok=True)
ffmpeg = shutil.which("ffmpeg")
ffprobe = shutil.which("ffprobe")
lines = []
for fn in sorted(os.listdir(bad_dir)):
    p = os.path.join(bad_dir, fn)
    size = os.path.getsize(p)
    head = open(p, "rb").read(16)
    lines.append(f"=== {fn[:70]!r} size={size} head={head.hex()}")
    if size == 0:
        lines.append("  -> 0 字节, 无法补救")
        continue
    txt = head[:8]
    if b"<html" in open(p, "rb").read(512).lower() or b"<!doc" in txt.lower():
        lines.append("  -> 看起来是网页/错误页, 不是视频")
        continue
    # try ffprobe first
    r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration,format_name", "-of", "default=nw=1", p],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines.append(f"  ffprobe exit={r.returncode} out={r.stdout.strip()!r} err={r.stderr.strip()[-150:]!r}")
    # attempt recovery remux
    out = os.path.join(out_dir, fn + ".recovered.mkv")
    r2 = subprocess.run([ffmpeg, "-y", "-err_detect", "ignore_err", "-fflags", "+discardcorrupt+genpts",
                         "-allowed_extensions", "ALL", "-i", p, "-c", "copy", "-map", "0", out],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = "\n".join(r2.stderr.splitlines()[-8:])
    ok = os.path.exists(out) and os.path.getsize(out) > 0
    lines.append(f"  recover exit={r2.returncode} out_exists={ok} out_size={os.path.getsize(out) if ok else 0}")
    lines.append(f"  tail={tail[-400:]!r}")
    if ok:
        r3 = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        lines.append(f"  recovered duration={r3.stdout.strip()!r}")
open(r"D:\PARK\CRVedio\repair_attempt.out.txt", "w", encoding="utf-8").write("\n".join(lines))
print("done")
