# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T048: zoomed views of the small cut-outs, on one sheet per part."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from image_helpers import fresh, non_white

from stepscribe.describe.image_captions import caption_for
from stepscribe.render import detail_view as dv
from stepscribe.render.detail_view import detail_panels, frame_width, scale_bar_mm
from stepscribe.render.extra_images import (
    ImageSkipped,
    custom_set,
    render_extra_images,
    types_for,
)
from stepscribe.render.overlay import record_text_boxes
from stepscribe.render.raster import render_scene


def _part(analyses, name: str = "feature_notes_block"):  # type: ignore[no-untyped-def]
    return analyses(name).parts[0]


def test_only_cutouts_under_three_mm_get_a_panel_smallest_first(analyses) -> None:  # type: ignore[no-untyped-def]
    ap = _part(analyses)
    panels, more = detail_panels(ap.part)
    assert more == 0 and panels
    narrow = [p.width_mm for p in panels]
    assert narrow == sorted(narrow) and all(w < dv.SMALL_MM for w in narrow)
    big = [c.id for c in ap.part.cutouts if min(c.levels[0].width_mm, c.levels[0].length_mm) >= 3]
    assert big and not set(big) & {p.id for p in panels}  # the 10 x 10 pocket has none
    assert panels == detail_panels(ap.part)[0]  # the same on every run


def test_detail_view_scale_is_fixed_by_the_feature(analyses) -> None:  # type: ignore[no-untyped-def]
    """A 0.5 mm groove is at least 40 pixels across in a 400 pixel wide panel (the real renderer)."""
    ap = _part(analyses)
    panel = next(p for p in detail_panels(ap.part)[0] if p.width_mm == pytest.approx(0.5, abs=0.01))
    assert frame_width(panel) == pytest.approx(3.0)
    w, h = 400, 300
    cam = dv._camera(panel, ap.geom.diagonal, w / h)
    rendered = render_scene([dv._item(ap.part, ap.geom)], cam, (w, h))
    centre = np.asarray(panel.centre)
    normal = np.asarray(panel.normal)
    helper = np.array([0.0, 0.0, 1.0]) if abs(normal[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    right = np.cross(helper, normal)
    right /= np.linalg.norm(right)
    a = rendered.project(centre - right * 0.25)
    b = rendered.project(centre + right * 0.25)
    assert abs(b[0] - a[0]) >= 40.0, (a, b)
    assert abs(b[1] - a[1]) < 1.0  # along the picture's horizontal


def test_the_frame_is_never_narrower_than_two_mm_and_the_bar_is_a_round_length() -> None:
    tiny = dv.Panel("C001", "t", "s", (0, 0, 0), (0, 0, 1), 0.1)
    assert frame_width(tiny) == dv.MIN_FRAME_MM
    for frame in (2.0, 3.0, 12.0, 90.0):
        bar = scale_bar_mm(frame)
        assert bar in dv.SCALE_STEPS and bar <= frame / 4.0


def test_detail_view_marks_scale_and_dimensions(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    analysis = fresh(step_files, "feature_notes_block")
    with record_text_boxes() as texts:
        result = render_extra_images(analysis, tmp_path, custom_set(["details"]), 1200, "+Z", "-Y")
    assert "images/parts/PRT001_details.png" in result.files
    said = [t for t, _b, _s in texts]
    assert any("groove" in t and "faces +X" in t for t in said)  # the title, with the way it faces
    assert any(t.startswith("0.50 x 1.0 mm") for t in said)  # width and depth in mm
    assert any(t.endswith(" mm") and t[0].isdigit() and " x " not in t for t in said)  # the bar
    for _t, box, (cw, ch) in texts:  # nothing is clipped
        assert box[0] >= 0 and box[1] >= 0 and box[2] <= cw and box[3] <= ch
    path = tmp_path / "images/parts/PRT001_details.png"
    assert 0.02 < non_white(path) < 0.99


def test_detail_views_are_capped_and_listed(analyses, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ap = _part(analyses)
    total = len(detail_panels(ap.part)[0])
    assert total >= 2
    monkeypatch.setattr(dv, "MAX_PANELS", 1)
    panels, more = detail_panels(ap.part)
    assert len(panels) == 1 and more == total - 1
    notes: list[str] = []
    dv.make(ap.part, ap.geom, analyses("feature_notes_block").report, "+Z", "-Y", 600, notes)
    assert notes == [f"detail sheet PRT001: {more} more small cut-outs are not drawn"]
    cap = caption_for("images/parts/PRT001_details.png", analyses("feature_notes_block").report)
    assert cap is not None and f"{more} more small cut-outs are not drawn" in cap.what


def test_detail_view_is_deterministic(analyses) -> None:  # type: ignore[no-untyped-def]
    ap = _part(analyses)
    report = analyses("feature_notes_block").report
    a = dv.make(ap.part, ap.geom, report, "+Z", "-Y", 900, [])
    b = dv.make(ap.part, ap.geom, report, "+Z", "-Y", 900, [])
    assert a is not None and b is not None
    assert np.array_equal(np.asarray(a), np.asarray(b))


def test_a_part_with_no_small_cutout_is_skipped_with_a_reason(analyses) -> None:  # type: ignore[no-untyped-def]
    ap = _part(analyses, "cube_10")
    assert detail_panels(ap.part) == ([], 0)
    with pytest.raises(ImageSkipped, match="no cut-out under 3 mm"):
        dv.make(ap.part, ap.geom, analyses("cube_10").report, "+Z", "-Y", 600, [])


def test_the_details_group_makes_the_sheet_and_the_standard_set_does_not() -> None:
    assert types_for(custom_set(["details"])) == ("details",)
    assert "details" in types_for("full") and "details" not in types_for("standard")
