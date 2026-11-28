# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Cross-sections of a part at every height where its shape changes, along each of X, Y and Z.

The heights are not guessed on a grid. A cross-section can only change where a face begins or
ends along the axis, so the candidate heights are the positions of the faces' ends. The part is
cut once inside every stretch between two such positions, and neighbouring stretches that give
the same section are joined. All numbers are measured, in the part's own axes, in millimetres.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_WIRE
from OCP.TopExp import TopExp_Explorer

from stepscribe.describe.phrases import fmt
from stepscribe.geometry.occ_utils import as_face, bbox_of
from stepscribe.geometry.part_geom import PartGeom
from stepscribe.geometry.sections import section_shape

AXES = "XYZ"
POS_ROUND = 2  # heights are given to 0.01 mm
MIN_STRETCH_MM = 0.05  # a stretch shorter than this is not cut (it is the same change height)
SAME_FRACTION = 0.005  # sections closer than 0.5 percent in area and extent are the same section
MAX_ROWS_PER_AXIS = 24
MAX_CUTS_PER_AXIS = 150  # the most cuts made along one axis (a bound on the run time)


@dataclass(frozen=True)
class StackRow:
    """One stretch of the axis over which the section does not change."""

    axis: int  # 0, 1, 2
    lo: float  # where the stretch starts, mm
    hi: float  # where it ends, mm
    at: float  # the position it was cut at (the middle), mm
    area: float  # mm²
    width: float  # extent of the section along the first of the other two axes, mm
    length: float  # extent along the second, mm
    islands: int  # separate pieces of material in the section
    holes: int  # openings inside those pieces


@dataclass(frozen=True)
class AxisStack:
    axis: int
    rows: tuple[StackRow, ...]
    change_heights: tuple[float, ...]  # where one row ends and the next begins
    dropped: int = 0  # rows left out because of the cap
    skipped_stretches: int = 0  # stretches not cut because the axis needed too many cuts


def f2(value: float) -> str:
    return fmt(value, 2)


def _count(shape, kind) -> int:  # type: ignore[no-untyped-def]
    n = 0
    ex = TopExp_Explorer(shape, kind)
    while ex.More():
        n += 1
        ex.Next()
    return n


def _measure(
    geom: PartGeom, axis: int, at: float, extent: float
) -> tuple[float, float, float, int, int] | None:
    """(area, width, length, islands, holes) of the section at *at*, or None when empty."""
    normal = np.zeros(3)
    normal[axis] = 1.0
    sec = section_shape(geom.shape, normal * at, normal, extent)
    if sec is None or sec.IsNull():
        return None
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(sec, props)
    area = float(props.Mass())
    if area <= 1e-6:
        return None
    lo, hi = bbox_of(sec)
    keep = [i for i in range(3) if i != axis]
    islands = _count(sec, TopAbs_FACE)
    wires = _count(sec, TopAbs_WIRE)
    return (
        area,
        float(hi[keep[0]] - lo[keep[0]]),
        float(hi[keep[1]] - lo[keep[1]]),
        islands,
        max(wires - islands, 0),
    )


def _face_ends(geom: PartGeom, axis: int) -> list[float]:
    """Sorted distinct positions (0.01 mm) where a face of the part begins or ends along *axis*."""
    ends: set[float] = set()
    for f in geom.table.faces:
        lo, hi = bbox_of(as_face(f.face))
        ends.add(round(float(lo[axis]), POS_ROUND) + 0.0)
        ends.add(round(float(hi[axis]), POS_ROUND) + 0.0)
    return sorted(ends)


def _same(a: tuple[float, float, float, int, int], b: tuple[float, float, float, int, int]) -> bool:
    if a[3] != b[3] or a[4] != b[4]:
        return False
    for x, y in zip(a[:3], b[:3], strict=True):
        if abs(x - y) > SAME_FRACTION * max(abs(x), abs(y), 1e-9) and abs(x - y) > 0.01:
            return False
    return True


def axis_stack(geom: PartGeom, axis: int) -> AxisStack:
    """The sections along one axis: one row per stretch over which the section stays the same."""
    ends = _face_ends(geom, axis)
    stretches = [(a, b) for a, b in zip(ends, ends[1:], strict=False) if b - a >= MIN_STRETCH_MM]
    skipped = 0
    if len(stretches) > MAX_CUTS_PER_AXIS:
        keep = sorted(sorted(stretches, key=lambda s: s[0] - s[1])[:MAX_CUTS_PER_AXIS])
        skipped = len(stretches) - len(keep)
        stretches = keep
    extent = 2.0 * geom.diagonal + 1.0
    rows: list[StackRow] = []
    last: tuple[float, float, float, int, int] | None = None
    for a, b in stretches:
        at = round(0.5 * (a + b), POS_ROUND) + 0.0
        m = _measure(geom, axis, at, extent)
        if m is None:
            last = None
            continue
        if rows and last is not None and abs(rows[-1].hi - a) < 1e-6 and _same(last, m):
            r = rows[-1]
            rows[-1] = StackRow(axis, r.lo, b, r.at, r.area, r.width, r.length, r.islands, r.holes)
        else:
            rows.append(StackRow(axis, a, b, at, m[0], m[1], m[2], m[3], m[4]))
        last = m
    dropped = 0
    if len(rows) > MAX_ROWS_PER_AXIS:
        # keep the rows that differ most from the one before them
        def jump(i: int) -> float:
            return abs(rows[i].area - rows[i - 1].area) if i else float("inf")

        best = sorted(sorted(range(len(rows)), key=lambda i: -jump(i))[:MAX_ROWS_PER_AXIS])
        dropped = len(rows) - len(best)
        rows = [rows[i] for i in best]
    changes = tuple(
        round(r.lo, POS_ROUND) + 0.0
        for prev, r in zip(rows, rows[1:], strict=False)
        if abs(prev.hi - r.lo) < 1e-6
    )
    return AxisStack(axis, tuple(rows), changes, dropped, skipped)


def section_stack(geom: PartGeom) -> list[AxisStack]:
    """The stacks along X, Y and Z (in that order)."""
    return [axis_stack(geom, i) for i in range(3)]


def pick_panels(stacks: list[AxisStack], count: int) -> list[StackRow]:
    """Up to *count* rows to draw: the ones whose section differs most from the row before.

    The first row of each axis is never a change, so it is not picked unless nothing else is.
    The result is ordered by axis, then position, so it is the same on every run.
    """
    scored: list[tuple[float, int, float, StackRow]] = []
    for st in stacks:
        for i, r in enumerate(st.rows):
            if i == 0:
                continue
            prev = st.rows[i - 1]
            jump = abs(r.area - prev.area) / max(prev.area, 1e-9)
            scored.append((jump, r.axis, r.at, r))
    scored.sort(key=lambda t: (-t[0], t[1], t[2]))
    chosen = [t[3] for t in scored[:count]]
    if not chosen:  # a part with no change anywhere: one cut through the middle of the longest axis
        rows = [st.rows[0] for st in stacks if st.rows]
        chosen = sorted(rows, key=lambda r: -(r.hi - r.lo))[:1]
    return sorted(chosen, key=lambda r: (r.axis, r.at))


# --------------------------------------------------------------------------------------- text
def section_lines(stacks: list[AxisStack]) -> list[str]:
    """Markdown for the "Cross-sections" part of a part file."""
    lines = [
        "Each row is a stretch along one axis over which the cut stays the same. The cut is taken "
        "in the middle of the stretch and shows the size of the outline in the other two axes, "
        "its area, the separate pieces of material in it (islands) and the openings inside them "
        "(holes). The change heights are where one row ends and the next begins.",
    ]
    for st in stacks:
        axis = AXES[st.axis]
        others = [AXES[i] for i in range(3) if i != st.axis]
        lines += ["", f"**{axis} cuts** (outline {others[0]} × {others[1]}, mm)"]
        if not st.rows:
            lines.append("")
            lines.append("No cut was made along this axis.")
            continue
        lines += [
            "",
            f"| {axis} from | {axis} to | Cut at | Outline | Area (mm²) | Islands | Holes |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in st.rows:
            lines.append(
                f"| {f2(r.lo)} | {f2(r.hi)} | {f2(r.at)} | {f2(r.width)} × {f2(r.length)} "
                f"| {fmt(r.area, 1)} | {r.islands} | {r.holes} |"
            )
        lines.append("")
        lines.append(
            f"Change heights along {axis}: "
            + (", ".join(f2(h) for h in st.change_heights) if st.change_heights else "none")
            + "."
        )
        if st.dropped:
            lines.append(
                f"{st.dropped} more rows were left out to keep this table short; "
                f"the {len(st.rows)} shown have the largest change in area."
            )
        if st.skipped_stretches:
            lines.append(
                f"{st.skipped_stretches} very short stretches were not cut (the axis has too many "
                "faces); the longest stretches were cut."
            )
    return lines


__all__ = [
    "AxisStack",
    "StackRow",
    "axis_stack",
    "pick_panels",
    "section_lines",
    "section_stack",
]
