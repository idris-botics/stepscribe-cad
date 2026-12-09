# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Time the stages of a few fixtures, one JSON line per run, so a slow-down shows as a number (T040).

    python scripts/bench.py                              # five fixtures, 3 runs each, table at the end
    python scripts/bench.py --fixtures plate_4xM3 --repeat 1 --out bench.jsonl
    python scripts/bench.py --images                     # also a pass with images

Each run is ``stepscribe export <file> --timings`` in a fresh process with the cache pointed at an empty temp
folder, so nothing is reused. The line carries no time of day unless ``--stamp`` is given, so two files from two
machines or two commits can be compared line by line. Timing on a shared machine is noisy: the table shows the
median and the script never fails on a threshold. It writes only to ``--out`` and a temp folder.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
DEFAULT_FIXTURES = (
    "plate_4xM3",
    "two_plates_assembly",
    "belt_drive_gt2",
    "arm_6_axis",
    "mini_mobile_manipulator",
)


def _generate(names: list[str]) -> dict[str, Path]:
    """The named fixtures, written with the generators the tests use."""
    sys.path[:0] = [str(FIXTURES), str(FIXTURES / "understanding")]
    from assembly_fixtures import generate_assemblies
    from assembly_fixtures_u import generate_kinematic
    from generate_fixtures import generate_all
    from mechanism_fixtures import generate_mechanisms

    paths: dict[str, Path] = {}
    for make in (generate_all, generate_assemblies, generate_kinematic, generate_mechanisms):
        paths.update(make())
    missing = [n for n in names if n not in paths]
    if missing:
        raise SystemExit(f"unknown fixture(s): {', '.join(missing)}")
    return {n: paths[n] for n in names}


def _run_once(path: Path, images: bool, work: Path) -> dict[str, object]:
    """One export in a fresh process with an empty cache; the contents of its timings.json."""
    out = work / "out"
    env = dict(os.environ)
    env["STEPSCRIBE_CACHE"] = str(work / "cache")
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    cmd = [sys.executable, "-m", "stepscribe", "export", str(path), "-o", str(out)]
    cmd += ["--timings", "--no-timestamp"] + ([] if images else ["--no-images"])
    done = subprocess.run(
        cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    found = list(out.glob("*_stepscribe/data/timings.json"))
    if done.returncode != 0 or not found:
        raise SystemExit(
            f"the export of {path.name} failed:\n{done.stdout[-800:]}\n{done.stderr[-800:]}"
        )
    data: dict[str, object] = json.loads(found[0].read_text(encoding="utf-8"))
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--fixtures", nargs="+", default=list(DEFAULT_FIXTURES), help="fixture names")
    ap.add_argument("--repeat", type=int, default=3, help="runs per fixture (default 3)")
    ap.add_argument("--out", type=Path, default=Path("bench.jsonl"), help="file to append lines to")
    ap.add_argument("--images", action="store_true", help="also run each fixture with images")
    ap.add_argument("--stamp", action="store_true", help="add the time of day to each line")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(ROOT))
    from stepscribe import __version__

    paths = _generate(list(args.fixtures))
    passes = [False, True] if args.images else [False]
    rows: list[dict[str, object]] = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("a", encoding="utf-8", newline="\n") as fh:
        for name, path in paths.items():
            for with_images in passes:
                for run in range(1, args.repeat + 1):
                    with tempfile.TemporaryDirectory(prefix="stepscribe_bench_") as tmp:
                        data = _run_once(path, with_images, Path(tmp))
                    row: dict[str, object] = {
                        "fixture": name,
                        "images": with_images,
                        "run": run,
                        "total_s": data["total_s"],
                        "stages": data["stages_s"],
                        "version": __version__,
                        "python": platform.python_version(),
                        "platform": platform.platform(),
                        "cpu_count": os.cpu_count(),
                    }
                    if args.stamp:
                        row["time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                    fh.write(json.dumps(row, sort_keys=True) + "\n")
                    fh.flush()
                    rows.append(row)
    _table(rows)
    return 0


def _table(rows: list[dict[str, object]]) -> None:
    """fixture, median total, slowest stage (by its median over the runs)."""
    print(f"{'fixture':<28}{'images':<8}{'median total s':>15}  slowest stage")
    keys = sorted({(str(r["fixture"]), bool(r["images"])) for r in rows})
    for name, images in keys:
        mine = [r for r in rows if r["fixture"] == name and r["images"] == images]
        totals = [float(r["total_s"]) for r in mine]  # type: ignore[arg-type]
        stages: dict[str, list[float]] = {}
        for r in mine:
            for stage, secs in r["stages"].items():  # type: ignore[attr-defined]
                stages.setdefault(stage, []).append(float(secs))
        medians = {s: statistics.median(v) for s, v in stages.items()}
        slowest = max(medians, key=lambda s: medians[s]) if medians else "-"
        print(
            f"{name:<28}{'yes' if images else 'no':<8}{statistics.median(totals):>15.2f}"
            f"  {slowest} ({medians.get(slowest, 0.0):.2f} s)"
        )


if __name__ == "__main__":
    raise SystemExit(main())
