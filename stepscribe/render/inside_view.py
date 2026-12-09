# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Image types "below" and "opened" (full set, group ``inside``): the sides and the inside the other pictures leave out.

- ``below`` (one sheet per part): the bottom, back and left views with the overall sizes drawn. With the front,
  right and top views of the ``views`` sheet, all six sides of the part are shown.
- ``opened`` (one picture per assembly): the part that covers the others is lifted off. On the left, what is under it,
  seen from high above and in front, so the inside of a housing shows; on the right, the lifted part alone, seen from
  below, so its underside shows.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from stepscribe.assembly.spatial import frame
from stepscribe.geometry.part_geom import PartGeom
from stepscribe.models.schema import Part, Report
from stepscribe.render.extra_images import ImageSkipped, _size, _title
from stepscribe.render.raster import render_scene
from stepscribe.render.scene import SceneItem, standard_camera
from stepscribe.render.three_view import three_views

if TYPE_CHECKING:
    from stepscribe.api import Analysis

SIDES = ("bottom", "back", "left")
MIN_COVER_FRACTION = 0.4  # a covering part spans at least this much of the assembly's footprint


def make(
    part: Part,
    geom: PartGeom,
    _report: Report,
    up: str,
    front: str,
    max_side: int,
    _notes: list[str] | None = None,
) -> Image.Image | None:
    """The bottom, back and left views of one part."""
    return three_views(part, geom, up, front, max_side, views=SIDES)


def covering_item(items: list[SceneItem], up: str, front: str) -> SceneItem | None:
    """The part that closes the others from above, or None.

    The highest part (by its centre along the up axis) that has another part below it and whose footprint,
    seen from above, spans at least ``MIN_COVER_FRACTION`` of the whole assembly's footprint. Deterministic: ties go to the smaller key.
    """
    if len(items) < 2:
        return None
    u, right, f = frame(up, front)
    lo = np.min([i.bounds()[0] for i in items], axis=0)
    hi = np.max([i.bounds()[1] for i in items], axis=0)
    area_all = float(np.ptp([lo @ right, hi @ right]) * np.ptp([lo @ f, hi @ f])) or 1.0
    heights = {i.key: float(0.5 * (i.bounds()[0] + i.bounds()[1]) @ u) for i in items}
    best: tuple[float, str, SceneItem] | None = None
    for it in items:
        a, b = it.bounds()
        span_r, span_f = abs((b - a) @ right), abs((b - a) @ f)
        if span_r * span_f / area_all < MIN_COVER_FRACTION:
            continue
        if not any(heights[it.key] > h + 1e-6 for k, h in heights.items() if k != it.key):
            continue  # nothing is under it: it is the base, not a lid
        key = (-heights[it.key], str(it.key), it)
        if best is None or key[:2] < best[:2]:
            best = key
    return None if best is None else best[2]


def make_assembly(
    analysis: Analysis, report: Report, up: str, front: str, max_side: int
) -> list[tuple[str, Image.Image]]:
    from stepscribe.render import build_scene

    if report.assembly is None:
        raise ImageSkipped("a single part has no inside to open")
    items = build_scene(analysis)
    lid = covering_item(items, up, front)
    if lid is None:
        raise ImageSkipped("no part covers the others, so there is nothing to lift off")
    rest = [i for i in items if i.key != lid.key]
    w, h = _size(max_side)
    half = (w // 2, h)
    left = render_scene(rest, standard_camera("inside", rest, up, front, half[0] / half[1]), half)
    right = render_scene([lid], standard_camera("under", [lid], up, front, half[0] / half[1]), half)
    name = lid.part_id
    sheet = Image.new("RGB", (w, h), (255, 255, 255))
    sheet.paste(_title(left.image, f"{name} lifted off: inside"), (0, 0))
    sheet.paste(_title(right.image, f"{name} from below"), (half[0], 0))
    return [("images/assembly_opened.png", sheet)]
