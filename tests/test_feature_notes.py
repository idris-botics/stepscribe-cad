# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T043: every cut-out says what it is (groove, notch, pocket, ...) and which way it faces."""

from __future__ import annotations

import pytest

from stepscribe.describe.part_describer import cutout_row
from stepscribe.features.cutouts import axis_word


def _cutouts(analyses, name: str):  # type: ignore[no-untyped-def]
    return analyses(name).report.parts[0].cutouts


def _by_size(cutouts, width: float, length: float):  # type: ignore[no-untyped-def]
    for c in cutouts:
        lv = c.levels[0]
        if lv.width_mm == pytest.approx(width, abs=0.05) and lv.length_mm == pytest.approx(
            length, abs=0.05
        ):
            return c
    raise AssertionError([(c.id, c.levels[0].width_mm, c.levels[0].length_mm) for c in cutouts])


# ------------------------------------------------------------------------------ the axis word
def test_axis_word_names_the_nearest_axis_or_says_oblique() -> None:
    assert axis_word((1.0, 0.0, 0.0)) == "+X"
    assert axis_word((0.0, -1.0, 0.0)) == "-Y"
    assert axis_word((0.0, 0.0, 1.0)) == "+Z"
    assert axis_word((0.9, 0.0, 0.5)).startswith("oblique")
    assert axis_word((0.99, 0.0, 0.1)) == "+X"  # within 10 degrees of the axis
    assert axis_word((0.0, 0.0, 0.0)) == "oblique (0.00, 0.00, 0.00)"


# ------------------------------------------------------------------------------ the roles
def test_a_narrow_groove_up_a_wall_is_a_groove_that_opens_toward_the_wall_edge(analyses) -> None:  # type: ignore[no-untyped-def]
    c = _by_size(_cutouts(analyses, "feature_notes_block"), 0.5, 1.0)
    assert c.kind == "notch" and c.role == "groove"
    assert c.facing in (
        "+Z",
        "-Z",
    )  # it is cut into the top or the bottom face (it runs through both) ...
    assert c.opens_toward == "+X"  # ... and runs out through the +X side


def test_a_short_blind_groove_in_a_wall_faces_the_wall(analyses) -> None:  # type: ignore[no-untyped-def]
    c = _by_size(_cutouts(analyses, "feature_notes_block"), 0.5, 10.0)
    assert c.kind == "recess" and c.role == "groove"
    assert c.facing == "+X" and c.opens_toward is None


def test_a_wide_recess_is_a_pocket(analyses) -> None:  # type: ignore[no-untyped-def]
    c = _by_size(_cutouts(analyses, "feature_notes_block"), 10.0, 10.0)
    assert c.role == "pocket" and c.facing == "+Z"


def test_a_v_cut_in_an_edge_is_a_notch_not_a_groove(analyses) -> None:  # type: ignore[no-untyped-def]
    notches = [
        c for c in _cutouts(analyses, "feature_notes_block") if c.levels[0].shape == "polygon"
    ]
    assert len(notches) == 1
    assert notches[0].role == "notch" and notches[0].facing == "-Y"


def test_a_long_through_cut_is_a_slot(analyses) -> None:  # type: ignore[no-untyped-def]
    (c,) = _cutouts(analyses, "feature_notes_plate")
    assert c.kind == "through" and c.role == "slot" and c.facing == "+Z"


def test_a_stepped_cutout_is_a_step(analyses) -> None:  # type: ignore[no-untyped-def]
    (c,) = _cutouts(analyses, "feature_notes_step")
    assert c.kind == "stepped" and c.role == "step" and c.facing == "+Z"


# ------------------------------------------------------------------------------ the words
def test_the_note_says_the_role_and_the_direction_and_no_purpose(analyses) -> None:  # type: ignore[no-untyped-def]
    part = analyses("feature_notes_block").report.parts[0]
    c = _by_size(part.cutouts, 0.5, 1.0)
    row = cutout_row(c, part)
    assert row["role"] == f"groove, faces {c.facing}, opens toward +X (part axes)"
    for word in ("snap", "latch", "cover", "clip"):
        assert word not in row["role"] and word not in c.description.lower()


def test_a_tiny_depth_is_not_printed_as_zero(analyses) -> None:  # type: ignore[no-untyped-def]
    """The notch of the owner's file printed '0.5 wide x 0.0 deep'."""
    c = _by_size(_cutouts(analyses, "feature_notes_block"), 0.5, 1.0)
    assert "0.0 deep" not in c.description
    from stepscribe.features.cutouts import dimension_text

    assert dimension_text(0.04) == "under 0.05"
    assert dimension_text(0.5) == "0.50"
    assert dimension_text(12.34) == "12.3"
