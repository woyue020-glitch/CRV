import subprocess, os, hashlib, random

adb = r"C:\Users\Admin1\AppData\Local\Android\Sdk\platform-tools\adb.exe"
serial = "10AE8P1EJN0028U"
remote = "/sdcard/Download/QQBrowser/1752681129340/视频"
local = r"D:\PARK\CRVedio\phone\视频"
log = []

def execout(args):
    return subprocess.run([adb, "-s", serial, "exec-out"] + args, capture_output=True)

# --- test find -printf on the small 文档 dir first ---
testdir = "/sdcard/Download/QQBrowser/1752681129340/文档"
rt = execout(["find", testdir, "-type", "f", "-printf", "%s %p\n"])
test_txt = rt.stdout.decode("utf-8", "replace")
log.append(f"printf test exit={rt.returncode} out={test_txt.strip()!r} err={rt.stderr.decode('utf-8','replace').strip()!r}")

# --- remote sizes ---
r = execout(["find", remote, "-type", "f", "-printf", "%s %p\n"])
raw = r.stdout.decode("utf-8", "replace")
remote_sizes = {}
bad_lines = 0
prefix = remote + "/"
for line in raw.splitlines():
    if not line:
        continue
    sp = line.find(" ")
    if sp < 0 or not line[:sp].isdigit() or not line[sp+1:].startswith(prefix):
        bad_lines += 1
        continue
    size = int(line[:sp])
    rel = line[sp+1+len(prefix):]
    remote_sizes[rel] = size
log.append(f"remote parsed={len(remote_sizes)} bad_lines={bad_lines}")

# --- local sizes ---
local_sizes = {}
for cur, dirs, files in os.walk(local):
    for fn in files:
        full = os.path.join(cur, fn)
        rel = os.path.relpath(full, local).replace(os.sep, "/")
        local_sizes[rel] = os.path.getsize(full)
log.append(f"local parsed={len(local_sizes)}")

remote_set = set(remote_sizes); local_set = set(local_sizes)
log.append(f"only_remote={len(remote_set - local_set)} only_local={len(local_set - remote_set)}")
mismatch = [p for p in remote_set & local_set if remote_sizes[p] != local_sizes[p]]
log.append(f"size_mismatch={len(mismatch)}")
for p in sorted(mismatch)[:50]:
    log.append(f"MISMATCH {p!r} remote={remote_sizes[p]} local={local_sizes[p]}")
for p in sorted(remote_set - local_set)[:20]:
    log.append(f"ONLY_REMOTE {p!r}")
for p in sorted(local_set - remote_set)[:20]:
    log.append(f"ONLY_LOCAL {p!r}")

# --- hash check: all top-level files + random sample of segment files ---
def sha256_local(rel):
    h = hashlib.sha256()
    with open(os.path.join(local, *rel.split("/")), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def sha256_remote(rel):
    r = subprocess.run([adb, "-s", serial, "exec-out", "cat", f"{remote}/{rel}"], capture_output=True)
    if r.returncode != 0:
        return None
    return hashlib.sha256(r.stdout).hexdigest()

top_files = sorted(p for p in remote_set & local_set if "/" not in p)
seg_files = sorted(p for p in remote_set & local_set if "/" in p)
random.seed(20261216)
sample = random.sample(seg_files, min(24, len(seg_files))) if seg_files else []
hash_targets = top_files + sample
hash_bad = []
for rel in hash_targets:
    lh = sha256_local(rel)
    rh = sha256_remote(rel)
    if lh != rh:
        hash_bad.append(rel)
log.append(f"hash checked={len(hash_targets)} (top={len(top_files)} segment_sample={len(sample)}) hash_mismatch={len(hash_bad)}")
for p in hash_bad[:20]:
    log.append(f"HASH_BAD {p!r}")

with open(r"D:\PARK\CRVedio\verify_copy.out.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(log))
print("done")
