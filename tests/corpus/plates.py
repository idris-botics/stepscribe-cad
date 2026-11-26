# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Family 1: a rectangular plate with 1 to 8 holes drilled from the top face, and the truth about each hole.

The plate is centred on the origin, its top face at z = +thickness/2. Every number in ``truth`` comes from the
parameters, never from the analyser. Plain dictionaries only.
"""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

from build123d import Box, Cylinder, Location, Pos, export_step

DIAMETERS = [
    2.2,
    3.4,
    4.5,
    5.5,
    6.6,
    8.0,
    9.0,
    10.5,
]  # includes the M2, M3, M4, M5, M6 clearance sizes
MIN_SIDE_WALL = 1.5  # mm between a hole and the plate edge, in an ordinary seed
MIN_WEB = 1.0  # mm between two holes, in an ordinary seed
SPECIAL = {3: "breaks_edge", 7: "thin_web"}  # seed -> the case that seed must hold (F007, F015)
SEEDS = list(range(1, 13))


def _fits(holes: list[dict[str, Any]], x: float, y: float, d: float, lx: float, ly: float) -> bool:
    r = d / 2
    if abs(x) + r + MIN_SIDE_WALL > lx / 2 or abs(y) + r + MIN_SIDE_WALL > ly / 2:
        return False
    return all(
        math.hypot(x - h["x"], y - h["y"]) - r - h["diameter_mm"] / 2 >= MIN_WEB for h in holes
    )


def _truth_for(holes: list[dict[str, Any]], lx: float, ly: float, t: float) -> None:
    """Fill in edge distance and web for every hole (the nearest plate side, the floor of a blind hole, the next hole)."""
    for h in holes:
        r = h["diameter_mm"] / 2
        side = min(lx / 2 - abs(h["x"]), ly / 2 - abs(h["y"])) - r
        floor = None if h["through"] else t - h["depth_mm"]
        h["edge_distance_mm"] = max(0.0, side if floor is None else min(side, floor))
        webs = [
            max(0.0, math.hypot(h["x"] - o["x"], h["y"] - o["y"]) - r - o["diameter_mm"] / 2)
            for o in holes
            if o is not h
        ]
        h["web_to_next_hole_mm"] = min(webs) if webs else None


def make(seed: int, out_dir: Path, place: Location | None = None) -> tuple[Path, dict[str, Any]]:
    """Build the plate for *seed* in *out_dir*; return the STEP path and the truth.

    *place* moves the finished plate rigidly; the truth stays in the plate's own frame."""
    rng = random.Random(seed)
    lx, ly = rng.choice([60.0, 80.0, 100.0]), rng.choice([40.0, 50.0, 70.0])
    t = float(rng.randint(2, 20))
    case = SPECIAL.get(seed)
    n = max(2, rng.randint(1, 8)) if case == "thin_web" else rng.randint(1, 8)
    holes: list[dict[str, Any]] = []
    tries = 0
    while len(holes) < n and tries < 500:
        tries += 1
        d = rng.choice(DIAMETERS)
        x, y = rng.uniform(-lx / 2, lx / 2), rng.uniform(-ly / 2, ly / 2)
        x, y = round(x, 2), round(y, 2)
        if not _fits(holes, x, y, d, lx, ly):
            continue
        through = rng.random() < 0.5 or t < 4
        depth = t if through else round(rng.uniform(2.0, t - 1.0), 1)
        holes.append({"x": x, "y": y, "diameter_mm": d, "through": through, "depth_mm": depth})
    if case == "breaks_edge":
        # centre 1 mm inside the +X side, radius 3: the wall is gone on that side (F007)
        holes = [h for h in holes if math.hypot(h["x"] - (lx / 2 - 1.0), h["y"]) > 12.0]
        holes.append(
            {"x": lx / 2 - 1.0, "y": 0.0, "diameter_mm": 6.0, "through": True, "depth_mm": t}
        )
    if case == "thin_web":
        # two dia 6 holes 6.5 mm apart: a 0.5 mm web (F015)
        holes = [h for h in holes if abs(h["x"]) > 14.0 or abs(h["y"]) > 14.0][:6]
        for dx in (-3.25, 3.25):
            holes.append({"x": dx, "y": 0.0, "diameter_mm": 6.0, "through": True, "depth_mm": t})
    _truth_for(holes, lx, ly, t)
    if case == "breaks_edge":
        for h in holes:
            if h["x"] == lx / 2 - 1.0 and h["y"] == 0.0:
                h["edge_distance_mm"] = 0.0
    plate = Box(lx, ly, t)
    for h in holes:
        cutter = Cylinder(h["diameter_mm"] / 2, h["depth_mm"] + (2.0 if h["through"] else 0.0))
        z_top = t / 2 + (1.0 if h["through"] else 0.0)
        plate = plate - Pos(h["x"], h["y"], z_top - cutter.bounding_box().size.Z / 2) * cutter
    if place is not None:
        plate = place * plate
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"plate_{seed:03d}.step"
    export_step(plate, str(path))
    return path, {"size_mm": [lx, ly, t], "case": case, "holes": holes}
