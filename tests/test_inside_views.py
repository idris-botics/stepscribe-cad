# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T067: the sides and the inside the other pictures leave out (bottom, back, left; an opened assembly)."""

from __future__ import annotations

import numpy as np
import pytest

from stepscribe.describe.image_captions import caption_for
from stepscribe.render.extra_images import GROUPS, parse_groups
from stepscribe.render.inside_view import covering_item, make, make_assembly
from stepscribe.render.plan import ASSEMBLY_TYPE_FILES
from stepscribe.render.scene import SceneItem, standard_camera
from stepscribe.render.tessellate import Mesh


def _box(key: str, lo: tuple[float, float, float], hi: tuple[float, float, float]) -> SceneItem:
    v = np.array(
        [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], float
    )
    t = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                  (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])  # fmt: skip
    mesh = Mesh(v, t, np.zeros(len(t), int), [])
    return SceneItem(key, key, key, mesh, np.eye(4), (0.5, 0.5, 0.5))


# ------------------------------------------------------------------------------ the cameras
@pytest.mark.parametrize(
    ("view", "axis", "sign"),
    [
        ("bottom", 2, -1),
        ("back", 1, 1),
        ("left", 0, -1),
        ("top", 2, 1),
        ("front", 1, -1),
        ("right", 0, 1),
    ],
)
def test_each_side_is_seen_from_its_own_direction(view: str, axis: int, sign: int) -> None:
    """With up +Z and front -Y: the camera stands on the named side of the model."""
    cam = standard_camera(view, [_box("a", (0, 0, 0), (10, 10, 10))], "+Z", "-Y")
    offset = np.asarray(cam.position) - np.asarray(cam.focal)
    assert offset[axis] * sign > 0 and abs(offset[axis]) > 0.99 * np.linalg.norm(
        offset
    )  # straight on


def test_the_under_view_is_from_below_and_the_inside_view_from_above() -> None:
    item = [_box("a", (0, 0, 0), (10, 10, 10))]
    under = np.asarray(standard_camera("under", item).position) - np.asarray(
        standard_camera("under", item).focal
    )
    inside = np.asarray(standard_camera("inside", item).position) - np.asarray(
        standard_camera("inside", item).focal
    )
    assert under[2] < 0 and inside[2] > 0 and inside[2] > abs(inside[0])  # steeper than an iso


# ------------------------------------------------------------------------------ which part is the lid
def test_the_lid_is_the_covering_part_that_has_something_under_it() -> None:
    base, lid = _box("A", (0, 0, 0), (60, 40, 17)), _box("B", (0, 0, 8), (60, 40, 22))
    assert covering_item([base, lid], "+Z", "-Y") is lid


def test_a_small_part_on_a_base_is_not_a_lid_and_neither_is_the_base() -> None:
    base, block = _box("A", (0, 0, 0), (60, 40, 17)), _box("B", (10, 10, 17), (16, 16, 22))
    assert (
        covering_item([base, block], "+Z", "-Y") is None
    )  # the block is small; the base has nothing under it


def test_parts_side_by_side_and_a_single_part_have_no_lid() -> None:
    a, b = _box("A", (0, 0, 0), (30, 40, 10)), _box("B", (30, 0, 0), (60, 40, 10))
    assert covering_item([a, b], "+Z", "-Y") is None
    assert covering_item([a], "+Z", "-Y") is None


def test_the_lid_choice_does_not_depend_on_the_order() -> None:
    base, lid = _box("A", (0, 0, 0), (60, 40, 17)), _box("B", (0, 0, 8), (60, 40, 22))
    assert covering_item([lid, base], "+Z", "-Y") is lid


# ------------------------------------------------------------------------------ the pictures
def test_an_opened_picture_of_two_stacked_plates(analyses) -> None:  # type: ignore[no-untyped-def]
    a = analyses("two_plates_assembly")
    ((rel, image),) = make_assembly(a, a.report, "+Z", "-Y", 800)
    assert rel == "images/assembly_opened.png" and rel in ASSEMBLY_TYPE_FILES["opened"]
    assert image.size == (800, 600)
    assert (
        len({image.getpixel((x, y)) for x in range(0, 800, 40) for y in range(0, 600, 40)}) > 3
    )  # not blank


def test_a_single_part_has_nothing_to_open(analyses) -> None:  # type: ignore[no-untyped-def]
    from stepscribe.render.extra_images import ImageSkipped

    a = analyses("plate_4xM3")
    with pytest.raises(ImageSkipped):
        make_assembly(a, a.report, "+Z", "-Y", 800)


def test_the_below_sheet_is_made_for_a_part(analyses) -> None:  # type: ignore[no-untyped-def]
    a = analyses("l_bracket")
    ap = a.parts[0]
    image = make(ap.part, ap.geom, a.report, "+Z", "-Y", 800)
    assert image is not None and max(image.size) <= 800


# ------------------------------------------------------------------------------ the group and the captions
def test_the_inside_group_makes_both_types_and_only_them() -> None:
    assert GROUPS["inside"] == (("below",), ("opened",))
    assert parse_groups("inside") == ["inside"]
    assert "opened" not in GROUPS["assembly"][1]  # --include assembly does not add it


def test_both_pictures_have_captions(analyses) -> None:  # type: ignore[no-untyped-def]
    a = analyses("two_plates_assembly")
    below = caption_for(f"images/parts/{a.report.parts[0].id}_below.png", a.report)
    opened = caption_for("images/assembly_opened.png", a.report)
    assert below is not None and "all six sides" in below.what
    assert opened is not None and "lifted off" in opened.what
