import subprocess, os, re, time, sys

BASE = r"D:\PARK\CRVedio"
STAGING = os.path.join(BASE, "staging")
SCRIPTS = os.path.join(BASE, "scripts")
LOG = os.path.join(BASE, "_记录", "日志", "mtp_driver.out.txt")
DONE = os.path.join(BASE, "_记录", "done_1701.txt")
NAMES_FILE = os.path.join(BASE, "_记录", "汇总数据", "names_tmp.txt")
PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
CHUNK = 6

def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def run_ps(script, args, timeout):
    cmd = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(SCRIPTS, script)] + args
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        return "TIMEOUT", "", ""

def restart_explorer():
    subprocess.run(["taskkill", "/F", "/IM", "explorer.exe"], capture_output=True)
    time.sleep(2)
    subprocess.Popen(["explorer.exe"])
    time.sleep(3)

def count_files(d):
    p = os.path.join(STAGING, d)
    if not os.path.isdir(p):
        return 0
    n = 0
    for cur, ds, fs in os.walk(p):
        n += len(fs)
    return n

def static_complete(d):
    p = os.path.join(STAGING, d)
    if not os.path.isdir(p):
        return False
    names = set(os.listdir(p))
    pl = None
    if "0.lm3u8" in names:
        pl = "0.lm3u8"
    else:
        for n in names:
            if n.endswith(".m3u8"):
                pl = n
                break
    if not pl:
        return False
    try:
        txt = open(os.path.join(p, pl), "r", encoding="utf-8", errors="replace").read()
    except OSError:
        return False
    seps = re.findall(r"^#EXTINF", txt, flags=re.M)
    if not seps:
        return False
    need_ts = len(seps)
    have_ts = sum(1 for n in names if re.fullmatch(r"\d+\.ts", n))
    if have_ts < need_ts:
        return False
    if ".key" in txt and "0.key" not in names:
        return False
    return True

def main():
    log("=== driver start ===")
    done = set()
    if os.path.exists(DONE):
        done = set(x.strip() for x in open(DONE, encoding="utf-8") if x.strip())

    names = None
    for attempt in range(4):
        rc, out, err = run_ps("list_children.ps1", [], 90)
        if rc == 0 and out.strip() and not out.strip().startswith("NO"):
            names = [x.strip() for x in out.splitlines() if x.strip() and x.strip() != ".m3u8temp"]
            break
        log(f"list_children failed rc={rc}; restarting explorer")
        restart_explorer()
    if not names:
        log("FATAL: cannot list phone dirs")
        return

    remaining = [d for d in names if d not in done]
    log(f"names={len(names)} remaining={len(remaining)}")

    giveup = set()
    prev_counts = {}
    stalled_rounds = 0
    round_no = 0
    while True:
        round_no += 1
        incomplete = [d for d in remaining if d not in giveup and not static_complete(d)]
        if not incomplete:
            break
        log(f"round {round_no}: incomplete={len(incomplete)}")
        for i in range(0, len(incomplete), CHUNK):
            chunk = incomplete[i:i+CHUNK]
            # remove local partial dirs first: copying onto an existing dir pops a hidden "replace folder?" dialog and hangs
            for d in chunk:
                p = os.path.join(STAGING, d)
                if os.path.isdir(p) and not static_complete(d):
                    import shutil
                    shutil.rmtree(p, ignore_errors=True)
            with open(NAMES_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(chunk))
            t0 = time.time()
            rc, out, err = run_ps("copy_child.ps1", ["-NamesFile", NAMES_FILE], 90)
            n_ok = sum(1 for d in chunk if static_complete(d))
            log(f"  chunk {chunk[0][:10]}..{chunk[-1][:10]} rc={rc} elapsed={int(time.time()-t0)}s complete_now={n_ok}/{len(chunk)}")
            if rc == "TIMEOUT":
                restart_explorer()
            # after chunk, check progress against previous counts
            for d in chunk:
                c = count_files(d)
                if prev_counts.get(d) == c and not static_complete(d):
                    pass
                prev_counts[d] = c
        # per-round assessment
        still = [d for d in remaining if d not in giveup and not static_complete(d)]
        if still:
            counts_now = {d: count_files(d) for d in still}
            unchanged = [d for d in still if counts_now[d] == getattr(main, "_last", {}).get(d)]
            main._last = counts_now
            if not unchanged:
                stalled_rounds = 0
            else:
                stalled_rounds += 1
                log(f"  round {round_no} no-progress dirs={len(unchanged)} stalled_rounds={stalled_rounds}")
                if stalled_rounds >= 2:
                    giveup.update(unchanged)
                    log(f"  giving up on {len(unchanged)} dirs (no progress for 2 rounds)")
            if stalled_rounds and stalled_rounds % 2 == 1:
                restart_explorer()
        else:
            break

    log(f"copy phase finished; giveup={len(giveup)}")
    # merge phase (local only)
    log("starting merge phase")
    rc, out, err = run_ps("process_1701_batch.ps1", ["-Phase", "merge"], 3600 * 6)
    log(f"merge phase rc={rc}")

if __name__ == "__main__":
    main()
