# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The "Dimensions" section of a part file: every level and every feature with its numbers.

Everything here is measured or read from the report (no inference), in the part's own axes
(X, Y, Z), in millimetres, with two decimals. A value the report does not have is "-", never 0.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

from stepscribe.describe.phrases import fmt
from stepscribe.features.cutouts import axis_word, dimension_text, role_text
from stepscribe.models.schema import Part

if TYPE_CHECKING:
    from stepscribe.geometry.part_geom import PartGeom

AXES = "XYZ"
LEVEL_AXIS_COS = math.cos(math.radians(1.0))  # a plane within 1 degree of an axis is a level
LEVEL_POS_ROUND = 2  # levels closer than 0.005 mm are one level
MAX_LEVELS_PER_AXIS = 24
BOX_FACES = ("-X", "+X", "-Y", "+Y", "-Z", "+Z")


def dash(value: float | None, digits: int = 2) -> str:
    """'-' for an unknown value, else the number with fixed decimals (never '-0.00')."""
    return "-" if value is None else fmt(float(value), digits)


def _xyz(p: tuple[float, float, float] | None) -> str:
    return "-" if p is None else f"({dash(p[0])}, {dash(p[1])}, {dash(p[2])})"


def _box_distances(part: Part, p: tuple[float, float, float] | None) -> str:
    if p is None:
        return "-"
    lo, hi = part.bbox.min, part.bbox.max
    d = (p[0] - lo.x, hi.x - p[0], p[1] - lo.y, hi.y - p[1], p[2] - lo.z, hi.z - p[2])
    return ", ".join(dash(v) for v in d)


# ----------------------------------------------------------------------------------- overall
def _overall(part: Part) -> list[str]:
    bb = part.bbox
    size = (bb.max.x - bb.min.x, bb.max.y - bb.min.y, bb.max.z - bb.min.z)
    return [
        f"- Axis-aligned size (X × Y × Z): {dash(size[0])} × {dash(size[1])} × {dash(size[2])} mm.",
        f"- Bounds in the part's axes: x from {dash(bb.min.x)} to {dash(bb.max.x)}, "
        f"y from {dash(bb.min.y)} to {dash(bb.max.y)}, z from {dash(bb.min.z)} to {dash(bb.max.z)} mm.",
        *(
            [
                f"- Minimum wall thickness (a sampled estimate): {dash(part.min_wall_thickness_mm)} mm."
            ]
            if part.min_wall_thickness_mm is not None
            else []
        ),
        *_inside(part),
    ]


def _inside(part: Part) -> list[str]:
    """The inside of a housing-like part: its open side, inner size, free volume, floor and walls."""
    ins = part.inside
    if ins is None:
        return []
    bits = [
        f"{dash(ins.inner_length_mm)} × {dash(ins.inner_width_mm)} mm across, "
        f"{dash(ins.inner_depth_mm)} mm deep",
        f"free volume {fmt(ins.free_volume_mm3 / 1000.0, 1)} cm³ "
        f"({fmt(100.0 * ins.cavity_fill, 0)} % of that box)",
    ]
    if ins.floor_thickness_mm is not None:
        bits.append(f"floor {dash(ins.floor_thickness_mm)} mm")
    if ins.side_wall_mm is not None:
        bits.append(f"walls about {dash(ins.side_wall_mm)} mm")
    return [
        f"- Inside (open toward {ins.opens_toward}, an estimate from rays): {', '.join(bits)}. "
        f"Faces: {ins.faces_outside} outside, {ins.faces_inside} inside, "
        f"{ins.faces_back} on the back (below the floor)."
    ]


# ------------------------------------------------------------------------------------ levels
def _levels(geom: PartGeom) -> list[str]:
    """One line per axis: the positions of its flat faces, which way each faces, and their area."""
    from stepscribe.geometry.occ_utils import interior_uv, outward_normal
    from stepscribe.geometry.surfaces import plane_normal_origin

    found: list[dict[tuple[float, int], float]] = [{}, {}, {}]
    for f in geom.table.faces:
        if f.kind != "plane":
            continue
        n, origin = plane_normal_origin(f.face)
        u, v = interior_uv(f.face)
        out = outward_normal(f.face, u, v)
        if out is None:
            continue
        i = int(np.argmax(np.abs(n)))
        if abs(float(n[i])) < LEVEL_AXIS_COS:
            continue
        sign = 1 if float(out[i]) > 0 else -1
        key = (round(float(origin[i]), LEVEL_POS_ROUND) + 0.0, sign)
        found[i][key] = found[i].get(key, 0.0) + float(f.area)
    lines = []
    for i, axis in enumerate(AXES):
        rows = found[i]
        shown = sorted(sorted(rows, key=lambda k: -rows[k])[:MAX_LEVELS_PER_AXIS])
        text = ", ".join(
            f"{dash(pos)} (faces {'+' if s > 0 else '-'}{axis}, area {fmt(rows[(pos, s)], 1)} mm²)"
            for pos, s in shown
        )
        more = (
            f" Showing the {len(shown)} with the most area of {len(rows)}."
            if len(rows) > len(shown)
            else ""
        )
        lines.append(
            f"- {axis} levels (position, which way the surface faces, its total area): "
            f"{text or 'none'}.{more}"
        )
    return lines


# ----------------------------------------------------------------------------------- features
def _size_text(width: float, length: float, circle: bool) -> str:
    if circle:
        return f"Ø{dash(width)}"
    return f"{dash(width)} × {dash(length)}"


def _rows(part: Part) -> list[tuple[str, str, str, str, str, str, str]]:
    """(id, kind, size, position, depth, box distances, notes) for every positioned feature."""
    rows: list[tuple[str, str, str, str, str, str, str]] = []

    def pos(v: object) -> tuple[float, float, float]:
        return (float(v.x), float(v.y), float(v.z))  # type: ignore[attr-defined]

    for h in part.holes:
        p = pos(h.axis.origin)
        d = (h.axis.direction.x, h.axis.direction.y, h.axis.direction.z)
        d_back = (-d[0], -d[1], -d[2])
        rows.append(
            (
                h.id,
                "hole",
                f"Ø{dash(h.diameter_mm)}",
                _xyz(p),
                "through" if h.is_through else f"depth {dash(h.depth_mm)}",
                _box_distances(part, p),
                f"axis {axis_word(d)}, drilled from the {axis_word(d_back)} side; entry at the position shown",
            )
        )
    for c in part.cutouts:
        lv = c.levels[0]
        p = pos(lv.center)
        rows.append(
            (
                c.id,
                f"{c.role or c.kind} ({c.kind})" if c.role != c.kind else c.kind,
                _size_text(lv.width_mm, lv.length_mm, lv.shape == "circle"),
                _xyz(p),
                "through" if c.total_depth_mm is None else f"depth {dash(c.total_depth_mm)}",
                _box_distances(part, p),
                role_text(c) or "-",
            )
        )
    for s in part.slots:
        if s.cutout_id:
            continue  # already listed as its cut-out
        p = pos(s.center)
        rows.append(
            (
                s.id,
                "slot",
                _size_text(s.width_mm, s.length_mm, False),
                _xyz(p),
                "through" if s.is_through else f"depth {dash(s.depth_mm)}",
                _box_distances(part, p),
                f"long axis {axis_word((s.axis_dir.x, s.axis_dir.y, s.axis_dir.z))}",
            )
        )
    for k in part.pockets:
        if k.cutout_id:
            continue
        rows.append(
            (
                k.id,
                "pocket",
                _size_text(k.outline_size[0], k.outline_size[1], False),
                "-",
                f"depth {dash(k.depth_mm)}",
                "-",
                "position not recorded for this pocket",
            )
        )
    for b in part.bosses:
        p = pos(b.axis.origin)
        rows.append(
            (
                b.id,
                "boss",
                f"Ø{dash(b.diameter_mm)}",
                _xyz(p),
                f"height {dash(b.height_mm)}",
                _box_distances(part, p),
                f"axis {axis_word((b.axis.direction.x, b.axis.direction.y, b.axis.direction.z))}",
            )
        )
    return rows


def _edge_rounding(part: Part) -> list[str]:
    out = []
    fills: dict[float, list[float]] = {}
    for f in part.fillets:
        fills.setdefault(round(f.radius_mm, 2), []).append(f.approx_length_mm)
    for r in sorted(fills):
        out.append(f"{len(fills[r])} × R{dash(r)} (about {fmt(sum(fills[r]), 1)} mm of edge)")
    chamfers: dict[float, list[float]] = {}
    for c in part.chamfers:
        chamfers.setdefault(round(c.distance_mm, 2), []).append(c.approx_length_mm)
    for d in sorted(chamfers):
        out.append(
            f"{len(chamfers[d])} × chamfer {dash(d)} (about {fmt(sum(chamfers[d]), 1)} mm of edge)"
        )
    return out


def dimension_lines(part: Part, geom: PartGeom | None) -> list[str]:
    """The lines of the Dimensions section (Markdown), in a fixed order: overall, levels, features."""
    lines = [*_overall(part)]
    if geom is not None:
        try:
            lines.extend(_levels(geom))
        except Exception as exc:  # noqa: BLE001 - never lose the pack over one list
            lines.append(f"- Levels unavailable ({type(exc).__name__}).")
    rows = _rows(part)
    lines.append("")
    if rows:
        lines += [
            "Distance from the feature centre to the bounding-box faces is given in the order "
            f"{', '.join(BOX_FACES)}. Positions are where a hole enters the part, or the centre of a "
            "cut-out's entry plane.",
            "",
            "| ID | Kind | Size | Position (x, y, z) | Depth | Distance to the box faces | Notes |",
            "|---|---|---|---|---|---|---|",
            *[f"| {' | '.join(r)} |" for r in rows],
        ]
    else:
        lines.append("No holes, cut-outs, slots or bosses were found.")
    rounding = _edge_rounding(part)
    if rounding:
        lines += ["", "Edge rounding: " + "; ".join(rounding) + "."]
    return lines


__all__ = ["dash", "dimension_lines", "dimension_text"]
