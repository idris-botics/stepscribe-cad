# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Image type "details" (full set): zoomed views of the small cut-outs of a part, on one sheet.

A whole-part picture shows a feature under 1 mm in a few pixels. Here every small cut-out gets its own
panel: the camera looks straight at the face it is cut into, and its frame is six times the width of the
cut-out, so the width is a sixth of the panel at least. Each panel carries a scale bar and the sizes in mm.
The sheet is a grid of panels (one picture per part, like the other image types).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw

from stepscribe.features.cutouts import dimension_text
from stepscribe.geometry.part_geom import PartGeom
from stepscribe.models.schema import Part, Report
from stepscribe.render.extra_images import ImageSkipped, _item, _size
from stepscribe.render.overlay import _font, draw_text, text_size
from stepscribe.render.raster import render_scene
from stepscribe.render.scene import CameraSpec, SceneItem

SMALL_MM = 3.0  # a cut-out whose narrow side is under this gets a panel
FRAME_PER_WIDTH = 6.0  # the frame is this many times the width of the cut-out
MIN_FRAME_MM = 2.0  # but never narrower than this
MAX_PANELS = 12  # panels on one sheet
COLUMNS = 3
GUIDE = (150, 150, 150)
INK = (20, 20, 20)
SCALE_STEPS = (0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0)


@dataclass(frozen=True)
class Panel:
    """One small cut-out to show, all from the report (no geometry needed to list them)."""

    id: str
    title: str  # "C001 groove, faces +X"
    sizes: str  # "0.50 wide x 1.00 deep"
    centre: tuple[float, float, float]
    normal: tuple[float, float, float]
    width_mm: float


def _narrow(width: float, length: float) -> float:
    return min(width, length)


def detail_panels(part: Part) -> tuple[list[Panel], int]:
    """(panels to draw, how many more small cut-outs there are than fit on the sheet).

    The smallest first, then by ID, so the list is the same on every run."""
    found: list[tuple[float, str, Panel]] = []
    for c in part.cutouts:
        lv = c.levels[0]
        narrow = _narrow(lv.width_mm, lv.length_mm)
        if narrow >= SMALL_MM:
            continue
        role = c.role or c.kind
        title = f"{c.id} {role}" + (f", faces {c.facing}" if c.facing else "")
        depth = (
            "through" if c.total_depth_mm is None else f"depth {dimension_text(c.total_depth_mm)}"
        )
        sizes = f"{dimension_text(lv.width_mm)} x {dimension_text(lv.length_mm)} mm, {depth}"
        n = np.asarray([c.entry_normal.x, c.entry_normal.y, c.entry_normal.z], float)
        if float(np.linalg.norm(n)) < 1e-9:
            continue
        found.append(
            (
                narrow,
                c.id,
                Panel(
                    c.id,
                    title,
                    sizes,
                    (lv.center.x, lv.center.y, lv.center.z),
                    tuple(float(v) for v in n / np.linalg.norm(n)),  # type: ignore[arg-type]
                    narrow,
                ),
            )
        )
    found.sort(key=lambda t: (t[0], t[1]))
    panels = [t[2] for t in found]
    return panels[:MAX_PANELS], max(len(panels) - MAX_PANELS, 0)


def frame_width(panel: Panel) -> float:
    """Width in mm of what the panel shows."""
    return max(panel.width_mm * FRAME_PER_WIDTH, MIN_FRAME_MM)


def scale_bar_mm(frame_mm: float) -> float:
    """A round length (0.1, 0.2, 0.5, 1, ...) of about a quarter of the frame."""
    target = frame_mm / 4.0
    return max((s for s in SCALE_STEPS if s <= target), default=SCALE_STEPS[0])


def _camera(panel: Panel, diag: float, aspect: float) -> CameraSpec:
    centre = np.asarray(panel.centre, float)
    normal = np.asarray(panel.normal, float)
    helper = np.array([0.0, 0.0, 1.0]) if abs(normal[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    right = np.cross(helper, normal)
    right /= np.linalg.norm(right)
    up = np.cross(normal, right)
    half_h = frame_width(panel) / aspect / 2.0
    return CameraSpec(centre + normal * diag * 2.0, centre, up, half_h)


def _draw_panel(
    image: Image.Image,
    box: tuple[int, int, int, int],
    panel: Panel,
    item: SceneItem,
    diag: float,
) -> None:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    cam = _camera(panel, diag, w / h)
    rendered = render_scene([item], cam, (w, h))
    image.paste(rendered.image.convert("RGB"), (x0, y0))
    draw = ImageDraw.Draw(image)
    draw.rectangle(box, outline=GUIDE, width=1)
    font = _font()
    draw_text(draw, (x0 + 8, y0 + 6), panel.title, font)
    _tw, th = text_size(draw, panel.title, font)
    draw_text(draw, (x0 + 8, y0 + 12 + th), panel.sizes, font)
    mm = scale_bar_mm(frame_width(panel))
    px = mm * w / frame_width(panel)
    bx, by = x0 + 12, y1 - 16
    draw.line([(bx, by), (bx + px, by)], fill=INK, width=3)
    draw.line([(bx, by - 6), (bx, by + 6)], fill=INK, width=2)
    draw.line([(bx + px, by - 6), (bx + px, by + 6)], fill=INK, width=2)
    draw_text(draw, (bx + px + 10, by - th // 2 - 2), f"{dimension_text(mm)} mm", font)


def make(
    part: Part,
    geom: PartGeom,
    _report: Report,
    up: str,
    front: str,
    max_side: int,
    notes: list[str] | None = None,
) -> Image.Image | None:
    panels, more = detail_panels(part)
    if not panels:
        raise ImageSkipped(f"no cut-out under {SMALL_MM:g} mm")
    # the panels are drawn at the size they are shown, so a larger --image-max-side gives more pixels
    w, _h = _size(max_side)
    cell_w = w // COLUMNS if len(panels) >= COLUMNS else w // len(panels)
    cell_h = round(cell_w * 3 / 4)
    cols = min(COLUMNS, len(panels))
    rows = math.ceil(len(panels) / cols)
    image = Image.new("RGB", (cols * cell_w, rows * cell_h), "white")
    item = _item(part, geom)
    diag = geom.diagonal or 1.0
    for k, panel in enumerate(panels):
        c, r = k % cols, k // cols
        box = (c * cell_w, r * cell_h, (c + 1) * cell_w, (r + 1) * cell_h)
        _draw_panel(image, box, panel, item, diag)
    if more and notes is not None:
        notes.append(f"detail sheet {part.id}: {more} more small cut-outs are not drawn")
    return image
