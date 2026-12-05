"""Where does the memory of one analysis go on each platform? Throwaway, never merged.

On Linux the parent samples the child (and its pool workers) every 10 ms: Anonymous and Private memory are what a
worker really costs; Rss also counts shared library pages, which a second worker does not pay for again.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path("tests").resolve()))
import test_memory_budget as t
from build123d import export_step

from stepscribe.analysis import estimate_worker_mb

CHILD = r"""
import json, os, sys
LINUX = sys.platform.startswith("linux")

def status():
    if LINUX:
        out = {}
        for line in open("/proc/self/smaps_rollup"):
            p = line.split()
            if p[0][:-1] in ("Rss", "Pss", "Private_Clean", "Private_Dirty", "Anonymous"):
                out[p[0][:-1]] = int(p[1]) // 1024
        for line in open("/proc/self/status"):
            if line.startswith("VmHWM"):
                out["VmHWM"] = int(line.split()[1]) // 1024
            if line.startswith("Threads"):
                out["Threads"] = int(line.split()[1])
        return out
    if sys.platform == "win32":
        import psutil
        i = psutil.Process().memory_full_info()
        return {"peak_wset": i.peak_wset >> 20, "rss": i.rss >> 20, "uss": i.uss >> 20,
                "peak_commit": i.peak_pagefile >> 20}
    import resource
    return {"maxrss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> 20}

def files(top):
    if not LINUX:
        return
    sizes, name = {}, ""
    for line in open("/proc/self/smaps"):
        p = line.split()
        if "-" in p[0] and not p[0].endswith(":"):
            name = p[5] if len(p) > 5 else "[anon]"
        elif p[0] == "Rss:":
            sizes[name] = sizes.get(name, 0) + int(p[1])
    for n, kb in sorted(sizes.items(), key=lambda kv: -kv[1])[:top]:
        print(f"    {kb // 1024:5d} MB  {os.path.basename(n) or n}")

if __name__ == "__main__":
    from stepscribe.analysis import AnalyzeOptions
    from stepscribe.api import analyze_full
    print("imported ", json.dumps(status()), flush=True)
    if len(sys.argv) > 1:
        analyze_full(sys.argv[1], AnalyzeOptions(no_timestamp=True))
        print("analysed ", json.dumps(status()), flush=True)
        if os.environ.get("SHOW_FILES"):
            files(18)
"""


def rollup(pid):
    out = {}
    try:
        for line in open(f"/proc/{pid}/smaps_rollup"):
            p = line.split()
            if p[0][:-1] in ("Rss", "Pss", "Private_Clean", "Private_Dirty", "Anonymous"):
                out[p[0][:-1]] = int(p[1]) / 1024
    except OSError:
        pass
    return out


def tree(root):
    kids = {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                ppid = int(Path(f"/proc/{entry}/stat").read_text().rsplit(") ", 1)[1].split()[1])
            except (OSError, IndexError):
                continue
            kids.setdefault(ppid, []).append(int(entry))
    found, todo = [], [root]
    while todo:
        pid = todo.pop()
        found.append(pid)
        todo += kids.get(pid, [])
    return found


def run(label, script, step=None, workers=1, extra=None):
    env = {**os.environ, "STEPSCRIBE_WORKERS": str(workers), "STEPSCRIBE_CACHE": tempfile.mkdtemp(),
           "PYTHONPATH": str(Path.cwd()), **(extra or {})}
    cmd = [sys.executable, str(script)] + ([str(step)] if step else [])
    if sys.platform == "darwin":
        cmd = ["/usr/bin/time", "-l", *cmd]
    print(f"=== {label}", flush=True)
    err = tempfile.TemporaryFile("w+")
    child = subprocess.Popen(cmd, env=env, stderr=err)
    peaks, total, procs = {}, 0.0, 1
    if sys.platform.startswith("linux"):

        def watch():
            nonlocal total, procs
            while child.poll() is None:
                pids = tree(child.pid)
                all_pss = 0.0
                for pid in pids:
                    got = rollup(pid)
                    if not got:
                        continue
                    all_pss += got["Pss"]
                    got["Private"] = got.pop("Private_Clean") + got.pop("Private_Dirty")
                    who = "main" if pid == child.pid else "other"
                    for k, v in got.items():
                        peaks[f"{who} {k}"] = max(peaks.get(f"{who} {k}", 0), v)
                total, procs = max(total, all_pss), max(procs, len(pids))
                time.sleep(0.01)

        w = threading.Thread(target=watch)
        w.start()
        child.wait()
        w.join()
        print("  sampled peaks (MB):", {k: round(v) for k, v in sorted(peaks.items())})
        print(f"  whole tree: peak Pss {total:.0f} MB, up to {procs} processes", flush=True)
    else:
        child.wait()
    err.seek(0)
    text = err.read()
    if sys.platform == "darwin":
        for line in text.splitlines():
            if "maximum resident" in line or "peak memory footprint" in line:
                print("  ", " ".join(line.split()))
    if child.returncode:
        print(text[-3000:])
        raise SystemExit(f"{label} failed: {child.returncode}")


def main():
    folder = Path(tempfile.mkdtemp())
    script = folder / "child.py"
    script.write_text(CHILD, encoding="utf-8")
    shapes = {
        "1 small part": (t._plate(4), 10, 4),
        "40 small parts": (t._many_parts(40), 10, 4),
        "100 small parts": (t._many_parts(100), 10, 4),
        "plate 200 holes": (t._plate(200), 206, 200),
        "plate 600 holes": (t._plate(600), 606, 600),
    }
    steps = {}
    for name, (shape, faces, loops) in shapes.items():
        steps[name] = folder / f"{name.replace(' ', '_')}.step"
        export_step(shape, str(steps[name]))
        print(f"{name}: pool estimate {estimate_worker_mb(faces, loops):.0f} MB")
    run("imports only", script)
    for name in ("1 small part", "40 small parts", "plate 200 holes", "plate 600 holes"):
        run(name, script, steps[name], extra={"SHOW_FILES": "1"} if name == "40 small parts" else None)
    run("40 small parts, MALLOC_ARENA_MAX=2", script, steps["40 small parts"], extra={"MALLOC_ARENA_MAX": "2"})
    run("100 small parts, pool of 2", script, steps["100 small parts"], workers=2)
    run("100 small parts, pool of 4", script, steps["100 small parts"], workers=4)


if __name__ == "__main__":
    main()
