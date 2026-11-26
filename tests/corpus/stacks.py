# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Family 2: 2 to 4 boxes stacked along Z, each pair a chosen gap apart, and the truth about each neighbouring pair.

A gap of -1.0 means the boxes run 1 mm into each other. The facing area of a pair is the overlap of the two footprints.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from assembly_fixtures import Node, write_assembly
from build123d import Box, Location

GAPS = [-1.0, 0.0, 0.04, 0.2]
SEEDS = list(range(1, 13))
HEIGHT_MIN = 8.0  # so that two boxes with one between them are never close
# seed -> the case that seed must hold: F002 (an overlap), F008 (a 0.04 mm gap), the same box inserted twice
SPECIAL = {2: "overlap", 5: "gap_0_04", 9: "same_box_twice"}


def _footprint_overlap(a: dict[str, Any], b: dict[str, Any]) -> float:
    w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    d = min(a["y"] + a["d"], b["y"] + b["d"]) - max(a["y"], b["y"])
    return max(w, 0.0) * max(d, 0.0)


def make(seed: int, out_dir: Path, reverse: bool = False) -> tuple[Path, dict[str, Any]]:
    """Build the stack for *seed* in *out_dir*; return the STEP path and the truth.

    *reverse* writes the instances in the opposite order; the truth does not change."""
    rng = random.Random(seed)
    case = SPECIAL.get(seed)
    n = rng.randint(2, 4)
    gaps = [rng.choice(GAPS) for _ in range(n - 1)]
    if case == "overlap":
        gaps[0] = -1.0
    if case == "gap_0_04":
        gaps[0] = 0.04
    boxes: list[dict[str, Any]] = []
    z = 0.0
    for i in range(n):
        if case == "same_box_twice" and i == 1:
            b = dict(boxes[0], proto=boxes[0]["proto"])  # the same prototype, a second instance
        else:
            w, d = rng.choice([20.0, 30.0, 40.0]), rng.choice([20.0, 30.0, 40.0])
            b = {"w": w, "d": d, "h": float(rng.randint(int(HEIGHT_MIN), 20)), "proto": f"p{i}"}
            b["x"] = round(rng.uniform(-5.0, 5.0), 1) if i else 0.0
            b["y"] = round(rng.uniform(-5.0, 5.0), 1) if i else 0.0
        if case == "same_box_twice" and i == 1:
            b["x"], b["y"] = 0.0, 0.0  # directly on top of the first
        if i:
            z += gaps[i - 1]
        b["z"] = z
        z += b["h"]
        b["name"] = f"B{i}"
        boxes.append(b)
    protos = {b["proto"]: Box(b["w"], b["d"], b["h"]) for b in boxes}
    # Box is centred on its own origin: place each so its lower corner is at (x, y, z)
    root = Node(
        "stack",
        children=[
            Node(
                b["name"],
                b["proto"],
                Location((b["x"] + b["w"] / 2, b["y"] + b["d"] / 2, b["z"] + b["h"] / 2)),
            )
            for b in (reversed(boxes) if reverse else boxes)
        ],
    )
    pairs = [
        {
            "a": boxes[i]["name"],
            "b": boxes[i + 1]["name"],
            "gap_mm": gaps[i],
            "facing_area_mm2": _footprint_overlap(boxes[i], boxes[i + 1]),
        }
        for i in range(n - 1)
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    path = write_assembly(out_dir / f"stack_{seed:03d}.step", protos, root)
    return path, {"case": case, "boxes": boxes, "pairs": pairs}
