import subprocess, os

adb = r"C:\Users\Admin1\AppData\Local\Android\Sdk\platform-tools\adb.exe"
serial = "10AE8P1EJN0028U"
remote = "/sdcard/Download/QQBrowser/1752681129340/视频"
local = r"D:\PARK\CRVedio\phone\视频"
log = []

def execout(args):
    return subprocess.run([adb, "-s", serial, "exec-out"] + args, capture_output=True)

# remote file list (relative paths, raw names from find)
r = execout(["find", remote, "-type", "f"])
remote_files = []
for line in r.stdout.decode("utf-8", "replace").splitlines():
    if line.startswith(remote + "/"):
        remote_files.append(line[len(remote)+1:])
log.append(f"remote files: {len(remote_files)}")

# local file list (relative, OS paths with / separators normalized)
local_set = set()
for cur, dirs, files in os.walk(local):
    for fn in files:
        rel = os.path.relpath(os.path.join(cur, fn), local)
        local_set.add(rel.replace(os.sep, "/"))
log.append(f"local files before: {len(local_set)}")

missing = [p for p in remote_files if p not in local_set]
log.append(f"missing: {len(missing)}")

illegal = set('<>:"/\\|?*')
pulled = 0
failed = []
sanitized = []
for rel in missing:
    parts = rel.split("/")
    safe_parts = []
    changed = False
    for part in parts:
        safe = "".join("_" if (c in illegal or ord(c) < 32) else c for c in part)
        if safe != part:
            changed = True
        safe_parts.append(safe)
    if changed:
        sanitized.append((rel, "/".join(safe_parts)))
    dst = os.path.join(local, *safe_parts)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    src = f"{remote}/{rel}"
    res = subprocess.run([adb, "-s", serial, "pull", src, dst], capture_output=True)
    if res.returncode != 0:
        failed.append((rel, res.returncode, res.stderr.decode("utf-8", "replace").strip()[-300:]))
    else:
        pulled += 1
    if (pulled + len(failed)) % 100 == 0:
        log.append(f"progress {pulled + len(failed)}/{len(missing)}")

log.append(f"pulled ok: {pulled} failed: {len(failed)} sanitized: {len(sanitized)}")
for f in failed[:20]:
    log.append(f"FAIL {f!r}")
for s in sanitized[:20]:
    log.append(f"SANITIZED {s!r}")

# final verification: remote count vs local count (sanitized names counted as present via mapping)
local_set2 = set()
for cur, dirs, files in os.walk(local):
    for fn in files:
        rel = os.path.relpath(os.path.join(cur, fn), local)
        local_set2.add(rel.replace(os.sep, "/"))
san_map = {orig: safe for orig, safe in sanitized}
still_missing = []
for p in remote_files:
    if p in local_set2 or san_map.get(p) in local_set2:
        continue
    still_missing.append(p)
log.append(f"local files after: {len(local_set2)} still_missing: {len(still_missing)}")
for p in still_missing[:20]:
    log.append(f"STILL {p!r}")

with open(r"D:\PARK\CRVedio\finish_pull.out.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(log))
print("done")
