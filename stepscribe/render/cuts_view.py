# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Image type "cuts" (full set): the outline of a part at the heights where its section changes.

One picture per part, a grid of panels. Each panel is the cut of the part by a plane at one change
height (see ``geometry/section_stack.py``), drawn as outlines with the size of the outline and the
number of islands and holes. It is drawn flat with PIL, so it costs no 3D render.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw

from stepscribe.describe.phrases import fmt
from stepscribe.geometry.part_geom import PartGeom
from stepscribe.geometry.section_stack import AXES, StackRow, pick_panels, section_stack
from stepscribe.geometry.sections import section_polylines, section_shape
from stepscribe.models.schema import Part, Report
from stepscribe.render.extra_images import ImageSkipped, _size
from stepscribe.render.overlay import _font, draw_text, text_size

MAX_PANELS = 6  # panels in one picture
COLUMNS = 3
PAD = 14
INK = (20, 20, 20)
GUIDE = (150, 150, 150)


def _draw_panel(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    geom: PartGeom,
    row: StackRow,
    extent: float,
) -> bool:
    x0, y0, x1, y1 = box
    font = _font()
    normal = np.zeros(3)
    normal[row.axis] = 1.0
    sec = section_shape(geom.shape, normal * row.at, normal, extent)
    polys = section_polylines(sec) if sec is not None and not sec.IsNull() else []
    draw.rectangle(box, outline=GUIDE, width=1)
    title = f"{AXES[row.axis]} = {fmt(row.at, 2)} mm"
    draw_text(draw, (x0 + 8, y0 + 6), title, font)
    keep = [i for i in range(3) if i != row.axis]
    # plain ASCII: the label font has no "x" sign or superscript
    notes = [
        f"outline {fmt(row.width, 2)} x {fmt(row.length, 2)} mm",
        f"area {fmt(row.area, 1)} sq mm",
        f"{row.islands} island{'s' if row.islands != 1 else ''}, "
        f"{row.holes} hole{'s' if row.holes != 1 else ''}",
    ]
    _w, th = text_size(draw, title, font)
    line = th + 10
    for k, text in enumerate(notes):
        draw_text(draw, (x0 + 8, y0 + 8 + line * (k + 1)), text, font)
    top = y0 + 20 + line * (len(notes) + 1)
    bottom = y1 - 26
    if not polys:
        return False
    pts = np.vstack(polys)[:, keep]
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    span = np.maximum(hi - lo, 1e-6)
    scale = min((x1 - x0 - 2 * PAD) / span[0], (bottom - top - PAD) / span[1])
    ox = x0 + (x1 - x0 - span[0] * scale) / 2
    oy = bottom - (bottom - top - span[1] * scale) / 2 - PAD / 2

    def to_px(p: np.ndarray) -> tuple[float, float]:
        return (ox + (p[keep[0]] - lo[0]) * scale, oy - (p[keep[1]] - lo[1]) * scale)

    for poly in polys:
        draw.line([to_px(p) for p in poly], fill=INK, width=2)
    label = f"horizontal {AXES[keep[0]]}, vertical {AXES[keep[1]]}"
    draw_text(draw, (x0 + 8, y1 - 22), label, font)
    return True


def make(
    part: Part,
    geom: PartGeom,
    _report: Report,
    up: str,
    front: str,
    max_side: int,
    notes: list[str] | None = None,
) -> Image.Image | None:
    stacks = section_stack(geom)
    rows = pick_panels(stacks, MAX_PANELS)
    if not rows:
        raise ImageSkipped("no cut gave anything to draw")
    w, h = _size(max_side)
    cols = min(COLUMNS, len(rows))
    grid_rows = math.ceil(len(rows) / cols)
    image = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(image)
    cell_w, cell_h = w // cols, h // grid_rows
    extent = 2.0 * geom.diagonal + 1.0
    drawn = 0
    for k, row in enumerate(rows):
        c, r = k % cols, k // cols
        box = (c * cell_w + 2, r * cell_h + 2, (c + 1) * cell_w - 2, (r + 1) * cell_h - 2)
        if _draw_panel(draw, box, geom, row, extent):
            drawn += 1
    if not drawn:
        raise ImageSkipped("no cut gave anything to draw")
    return image
