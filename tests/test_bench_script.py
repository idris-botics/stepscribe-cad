# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T040: scripts/bench.py writes one comparable JSON line per run."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "bench.py"
KEYS = {"fixture", "total_s", "stages", "version", "python", "platform", "cpu_count"}


def _bench(tmp_path: Path, *extra: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    out = tmp_path / "bench.jsonl"
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--fixtures", "plate_4xM3", "--out", str(out), *extra],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
    )
    return done, out


def test_bench_writes_one_json_line_per_fixture(tmp_path: Path) -> None:
    done, out = _bench(tmp_path, "--repeat", "1")
    assert done.returncode == 0, done.stdout + done.stderr
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert KEYS <= set(row)
    assert row["fixture"] == "plate_4xM3"
    assert row["stages"] and all(isinstance(v, (int, float)) for v in row["stages"].values())
    assert "time" not in row  # no time of day unless --stamp: lines compare between runs
    assert "plate_4xM3" in done.stdout and "median total" in done.stdout  # the table


def test_bench_appends_and_can_stamp(tmp_path: Path) -> None:
    _done, out = _bench(tmp_path, "--repeat", "1")
    done, out = _bench(tmp_path, "--repeat", "1", "--stamp")
    assert done.returncode == 0, done.stdout + done.stderr
    lines = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2 and "time" not in lines[0] and "time" in lines[1]


def test_bench_refuses_an_unknown_fixture(tmp_path: Path) -> None:
    done = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--fixtures",
            "no_such_fixture",
            "--out",
            str(tmp_path / "b"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
    )
    assert done.returncode != 0 and "unknown fixture" in (done.stdout + done.stderr)
