#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Which printed values can change when another platform's linear algebra picks different eigenvectors?

    python scripts/perturb_check.py [--angle 1e-3] FILE.step [FILE.step ...]

For each STEP file the pack is written twice, without images: once as is, once with every eigenvector (and singular
vector) of a degenerate or nearly degenerate subspace rotated by ``--angle`` radians, which is what a different BLAS
build does (seen against values made on Windows: about 5e-6 on a Windows CI runner, 6.3e-4 on Ubuntu). The two packs are compared file by
file and, for ``report.json``, field by field. See docs/determinism.md for the result and how to read it.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
TEXT_SUFFIXES = (".md", ".csv", ".urdf")
RELATIVE_DEGENERACY = 1e-9


def degenerate_pairs(values: np.ndarray) -> list[tuple[int, int]]:
    """Index pairs whose values are equal to within RELATIVE_DEGENERACY of the largest magnitude."""
    w = np.asarray(values, dtype=float)
    scale = max(float(np.max(np.abs(w))) if w.size else 0.0, 1e-300)
    return [
        (i, j)
        for i in range(len(w))
        for j in range(i + 1, len(w))
        if abs(w[i] - w[j]) <= RELATIVE_DEGENERACY * scale
    ]


def rotate_degenerate(
    values: np.ndarray, vectors: np.ndarray, angle: float, rows: bool
) -> np.ndarray:
    """*vectors* (columns, or rows when *rows*) with each degenerate pair turned by *angle* in its own plane."""
    c, s = math.cos(angle), math.sin(angle)
    out = np.array(vectors, dtype=float, copy=True)
    for i, j in degenerate_pairs(values):
        a, b = (out[i].copy(), out[j].copy()) if rows else (out[:, i].copy(), out[:, j].copy())
        na, nb = c * a + s * b, -s * a + c * b
        if rows:
            out[i], out[j] = na, nb
        else:
            out[:, i], out[:, j] = na, nb
    return out


def install(angle: float) -> None:
    """Patch numpy.linalg.eigh and svd in this process."""
    eigh, svd = np.linalg.eigh, np.linalg.svd

    def patched_eigh(a: Any, *args: Any, **kwargs: Any) -> Any:
        w, v = eigh(a, *args, **kwargs)
        return w, rotate_degenerate(w, v, angle, rows=False)

    def patched_svd(a: Any, *args: Any, **kwargs: Any) -> Any:
        result = svd(a, *args, **kwargs)
        if len(result) != 3:
            return result
        u, s, vt = result
        return u, s, rotate_degenerate(s, vt, angle, rows=True)

    np.linalg.eigh, np.linalg.svd = patched_eigh, patched_svd


def worker(angle: float, argv: list[str]) -> int:
    if angle:
        install(angle)
    sys.path.insert(0, str(ROOT))
    from stepscribe.cli import app

    sys.argv = ["stepscribe", *argv]
    app()
    return 0


def pack_once(step: Path, out: Path, angle: float) -> Path | None:
    env = {**os.environ, "PYTHONUTF8": "1", "STEPSCRIBE_CACHE": str(out / "_cache")}
    cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", repr(angle)]
    cmd += ["--", "pack", str(step), "-o", str(out), "--no-images", "--no-timestamp"]
    done = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=ROOT)  # noqa: S603
    packs = sorted(out.glob("*_context_pack"))
    return packs[0] if done.returncode == 0 and packs else None


def _flat(node: Any, path: str = "") -> dict[str, Any]:
    if isinstance(node, dict):
        return {k: v for key, val in node.items() for k, v in _flat(val, f"{path}.{key}").items()}
    if isinstance(node, list):
        return {k: v for i, val in enumerate(node) for k, v in _flat(val, f"{path}[{i}]").items()}
    return {path: node}


def compare(a: Path, b: Path) -> tuple[list[str], Counter[str], dict[str, float]]:
    """Differing text files, and the differing report.json fields (pattern -> count, pattern -> largest change)."""
    text_diffs: list[str] = []
    fields: Counter[str] = Counter()
    largest: dict[str, float] = defaultdict(float)
    for path in sorted(p for p in a.rglob("*") if p.is_file()):
        rel = path.relative_to(a)
        other = b / rel
        if path.name == "report.json":
            left = _flat(json.loads(path.read_text("utf-8")))
            right = _flat(json.loads(other.read_text("utf-8"))) if other.is_file() else {}
            for key in left.keys() | right.keys():
                if left.get(key) != right.get(key):
                    pattern = re.sub(r"\[\d+\]", "[]", key)
                    fields[pattern] += 1
                    x, y = left.get(key), right.get(key)
                    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                        largest[pattern] = max(largest[pattern], abs(x - y))
        elif path.suffix in TEXT_SUFFIXES:
            mine = path.read_text("utf-8", errors="replace").splitlines()
            theirs = (
                other.read_text("utf-8", errors="replace").splitlines() if other.is_file() else []
            )
            if mine != theirs:
                changed = [
                    ln
                    for ln in difflib.unified_diff(mine, theirs, lineterm="", n=0)
                    if ln[:1] in "+-" and ln[:3] not in ("+++", "---")
                ]
                text_diffs.append(f"{rel}: {len(changed)} changed line(s)")
    return text_diffs, fields, largest


def main(argv: list[str]) -> int:
    if len(argv) > 2 and argv[1] == "--worker":
        rest = argv[argv.index("--") + 1 :]
        return worker(float(argv[2]), rest)
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--angle", type=float, default=1e-3, help="rotation in radians (default 1e-3)")
    ap.add_argument("files", nargs="+", type=Path)
    args = ap.parse_args(argv[1:])
    text_total = Counter[str]()
    fields: Counter[str] = Counter()
    largest: dict[str, float] = defaultdict(float)
    differing = 0
    with tempfile.TemporaryDirectory(prefix="stepscribe-perturb-") as tmp:
        for step in args.files:
            base = pack_once(step, Path(tmp) / step.stem / "as_is", 0.0)
            moved = pack_once(step, Path(tmp) / step.stem / "perturbed", args.angle)
            if base is None or moved is None:
                print(f"{step.name}: the pack could not be written", file=sys.stderr)
                return 2
            text, f, big = compare(base, moved)
            differing += bool(text or f)
            for line in text:
                text_total[f"{step.name}: {line}"] += 1
            fields.update(f)
            for key, value in big.items():
                largest[key] = max(largest[key], value)
    print(f"{len(args.files)} file(s), angle {args.angle:g} rad, {differing} with a difference")
    print(f"text files that changed: {sum(text_total.values())}")
    for line in sorted(text_total):
        print(f"  {line}")
    print("report.json fields that changed (count, largest numeric change):")
    for pattern, n in fields.most_common():
        print(f"  {n:5d}  {largest.get(pattern, 0.0):.2e}  {pattern}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
