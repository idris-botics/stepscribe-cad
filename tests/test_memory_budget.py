# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Peak memory of analysing large generated inputs, and no growth over repeated runs (Phase 3, item 8).

Each measurement runs in its own process, which reports two true peaks (not samples):

- ``peak``: everything resident, shared libraries included. Fixed budgets hold it, taken from docs/memory.md, so that a
  change which makes memory much worse fails here.
- ``own``: what each further pool worker adds, which is what ``estimate_worker_mb`` has to cover. On Linux that is the
  peak without file-backed pages (OpenCASCADE and VTK put about 245 MB of library pages in every process, held in
  memory once however many workers run); on macOS the largest physical footprint. On Windows it is the peak working
  set, the figure the estimate was first fitted to.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from build123d import Box, Compound, Cylinder, Pos, export_step

from stepscribe.analysis import estimate_worker_mb

# Runs in the child: analyse argv[1] argv[2] times, then print the peak and what was held after each run (MB).
CHILD = """
import gc, json, sys
from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full

def status(field):  # MB, from Linux's own account of this process
    line = next(l for l in open("/proc/self/status") if l.startswith(field + ":"))
    return int(line.split()[1]) / 1024

def own():
    if sys.platform.startswith("linux"):
        return status("VmHWM") - status("RssFile") - status("RssShmem")
    if sys.platform == "darwin":
        import ctypes, os, struct
        buf = ctypes.create_string_buffer(1024)
        assert ctypes.CDLL("/usr/lib/libSystem.B.dylib").proc_pid_rusage(os.getpid(), 4, buf) == 0  # RUSAGE_INFO_V4
        return struct.unpack_from("<Q", buf, 240)[0] / 2**20  # ri_lifetime_max_phys_footprint
    return mb("peak")

def mb(kind):
    if sys.platform == "win32":
        import psutil
        info = psutil.Process().memory_info()
        return (info.peak_wset if kind == "peak" else info.rss) / 2**20
    if sys.platform.startswith("linux"):  # ru_maxrss would carry the parent's peak over exec; VmHWM does not
        return status("VmHWM" if kind == "peak" else "VmRSS")
    if kind == "peak":
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20  # bytes on macOS
    import psutil
    return psutil.Process().memory_info().rss / 2**20

held, faces, parts = [], 0, 0
for _ in range(int(sys.argv[2])):
    a = analyze_full(sys.argv[1], AnalyzeOptions(no_timestamp=True))
    faces, parts = max(p.topology.faces for p in a.report.parts), len(a.report.parts)
    del a
    gc.collect()
    held.append(mb("now"))
print("RESULT " + json.dumps({"peak": mb("peak"), "own": own(), "held": held, "faces": faces, "parts": parts}))
"""


def _plate(holes: int, thickness: float = 4.0) -> object:
    """A plate with a square grid of through holes: two flat faces with *holes* inner loops each."""
    cols = int(holes**0.5) or 1
    rows = (holes + cols - 1) // cols
    cuts = [
        Pos((i % cols - (cols - 1) / 2) * 8, (i // cols - (rows - 1) / 2) * 8, 0)
        * Cylinder(1.5, 12)
        for i in range(holes)
    ]
    return Box(cols * 8 + 8, rows * 8 + 8, thickness) - cuts


def _many_parts(count: int) -> object:
    """*count* different small plates side by side (their thickness differs, so none is a copy of another)."""
    return Compound(
        children=[
            Pos(i % 10 * 60, i // 10 * 60, 0) * _plate(4, 4.0 + i * 0.04) for i in range(count)
        ]
    )


def _measure(path: Path, tmp: Path, runs: int = 1) -> dict:  # type: ignore[type-arg]
    env = {**os.environ, "STEPSCRIBE_WORKERS": "1", "STEPSCRIBE_CACHE": str(tmp / "cache")}
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).parent.parent), env.get("PYTHONPATH", "")]
    )
    done = subprocess.run(
        [sys.executable, "-c", CHILD, str(path), str(runs)],
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    line = next(ln for ln in done.stdout.splitlines() if ln.startswith("RESULT "))
    got = json.loads(line[len("RESULT ") :])
    assert got["own"] > 100, (
        got
    )  # OpenCASCADE alone holds more than this: a smaller figure is a misreading
    return got  # type: ignore[no-any-return]


def _step(tmp: Path, name: str, shape: object) -> Path:
    path = tmp / f"{name}.step"
    export_step(shape, str(path))
    return path


@pytest.mark.parametrize(("holes", "budget_mb"), [(200, 560), (600, 1050)])
def test_a_plate_with_many_holes_stays_in_its_budget(
    holes: int, budget_mb: int, tmp_path: Path
) -> None:
    got = _measure(_step(tmp_path, f"plate{holes}", _plate(holes)), tmp_path)
    assert got["faces"] == holes + 6 and got["parts"] == 1
    estimate = estimate_worker_mb(got["faces"], holes)  # the two flat faces carry every hole
    print(
        f"\n{holes} holes: peak {got['peak']:.0f} MB, own {got['own']:.0f} MB; pool estimate {estimate:.0f} MB"
    )
    assert got["peak"] < budget_mb, got
    assert got["own"] < 1.35 * estimate, (
        got
    )  # the pool is sized from it; the slack is for other platforms


def test_many_small_parts_stay_within_the_pool_estimate(tmp_path: Path) -> None:
    got = _measure(_step(tmp_path, "many", _many_parts(40)), tmp_path)
    assert got["parts"] == 40
    estimate = estimate_worker_mb(got["faces"])
    print(
        f"\n40 parts: peak {got['peak']:.0f} MB, own {got['own']:.0f} MB; estimate for a worker {estimate:.0f} MB"
    )
    assert got["peak"] < 560, got
    assert got["own"] < 1.25 * estimate, (
        got
    )  # one process holds all 40 here, more than a pool worker does


def test_analysing_the_same_file_again_does_not_keep_more_memory(tmp_path: Path) -> None:
    got = _measure(_step(tmp_path, "again", _many_parts(12)), tmp_path, runs=8)
    held = got["held"]
    print(f"\nheld after each of 8 runs (MB): {[round(h) for h in held]}")
    assert held[-1] - held[2] < 30, held  # measured: about 1 MB over 11 runs after the first three
