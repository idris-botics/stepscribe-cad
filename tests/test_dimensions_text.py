# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T045: one section per part that lists every level and every feature with its numbers."""

from __future__ import annotations

import re

import pytest

from stepscribe.describe.dimensions import dimension_lines


def _lines(analyses, name: str) -> list[str]:  # type: ignore[no-untyped-def]
    a = analyses(name)
    ap = a.parts[0]
    return dimension_lines(ap.part, ap.geom)


def _text(analyses, name: str) -> str:  # type: ignore[no-untyped-def]
    return "\n".join(_lines(analyses, name))


def _row(text: str, ident: str) -> str:
    (row,) = [ln for ln in text.splitlines() if ln.startswith(f"| {ident} ")]
    return row


# --------------------------------------------------------------------------------- overall
def test_overall_size_and_bounds_are_listed_in_part_axes(analyses) -> None:  # type: ignore[no-untyped-def]
    text = _text(analyses, "dimension_block")
    assert "Axis-aligned size (X × Y × Z): 50.00 × 30.00 × 12.00 mm" in text
    assert re.search(r"x from -25\.00 to 25\.00", text)
    assert re.search(r"z from -6\.00 to 6\.00", text)


# ----------------------------------------------------------------------------------- levels
def test_levels_are_listed_along_each_axis(analyses) -> None:  # type: ignore[no-untyped-def]
    text = _text(analyses, "dimension_block")
    z = next(ln for ln in text.splitlines() if ln.startswith("- Z levels"))
    # bottom -6, step top 2 (z = 8 - 6), pocket floor 4, top 6
    for expected in ("-6.00", "2.00", "4.00", "6.00"):
        assert expected in z, (expected, z)


def test_levels_say_which_way_the_surface_faces(analyses) -> None:  # type: ignore[no-untyped-def]
    z = next(
        ln for ln in _text(analyses, "dimension_block").splitlines() if ln.startswith("- Z levels")
    )
    assert "-6.00 (faces -Z" in z and "6.00 (faces +Z" in z


# --------------------------------------------------------------------------------- features
def test_every_pocket_hole_and_notch_has_a_position_and_a_size(analyses) -> None:  # type: ignore[no-untyped-def]
    part = analyses("dimension_block").parts[0].part
    text = _text(analyses, "dimension_block")
    assert len(part.holes) == 3
    for h in part.holes:
        row = _row(text, h.id)
        assert f"Ø{h.diameter_mm:.2f}" in row
        assert re.search(r"\(-?\d+\.\d\d, -?\d+\.\d\d, -?\d+\.\d\d\)", row), row
    for c in part.cutouts:
        row = _row(text, c.id)
        assert re.search(r"\(-?\d+\.\d\d, -?\d+\.\d\d, -?\d+\.\d\d\)", row), row
        assert c.role is not None and c.role in row


def test_a_hole_row_gives_its_depth_and_direction(analyses) -> None:  # type: ignore[no-untyped-def]
    part = analyses("dimension_block").parts[0].part
    text = _text(analyses, "dimension_block")
    blind = next(h for h in part.holes if not h.is_through)
    row = _row(text, blind.id)
    assert "depth 5.00" in row and "axis" in row
    through = next(h for h in part.holes if h.is_through)
    assert "through" in _row(text, through.id)


def test_distance_to_the_box_faces_is_labelled_as_such(analyses) -> None:  # type: ignore[no-untyped-def]
    text = _text(analyses, "dimension_block")
    assert "Distance from the feature centre to the bounding-box faces" in text


# ---------------------------------------------------------------------------- stability
def test_the_list_is_the_same_twice_and_sorted(analyses) -> None:  # type: ignore[no-untyped-def]
    assert _lines(analyses, "dimension_block") == _lines(analyses, "dimension_block")
    text = _text(analyses, "dimension_block")
    z = next(ln for ln in text.splitlines() if ln.startswith("- Z levels"))
    values = [float(v) for v in re.findall(r"(-?\d+\.\d\d) \(faces", z)]
    assert values == sorted(values)


def test_an_unknown_value_is_a_dash_not_a_zero(analyses) -> None:  # type: ignore[no-untyped-def]
    """A pocket with no cut-out record has no position: its cells say '-', not 0.00."""
    from stepscribe.describe.dimensions import dash

    assert dash(None) == "-"
    assert dash(0.0) == "0.00"
    assert dash(0.0123) == "0.01"


def test_a_part_without_features_still_gets_its_size_and_levels(analyses) -> None:  # type: ignore[no-untyped-def]
    text = _text(analyses, "cube_10")
    assert "Axis-aligned size" in text and "Z levels" in text
    assert "No holes, cut-outs, slots or bosses" in text


# ------------------------------------------------------------------------------- the pack
def test_the_part_file_has_a_dimensions_section(step_files, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from typer.testing import CliRunner

    from stepscribe.cli import app

    res = CliRunner().invoke(
        app, ["export", str(step_files["dimension_block"]), "-o", str(tmp_path), "--no-images"]
    )
    assert res.exit_code == 0, res.output
    part = next(tmp_path.glob("*_stepscribe/pack/03_parts/PRT001*.md")).read_text(encoding="utf-8")
    assert "## Dimensions (part axes, mm)" in part
    assert part.index("## Dimensions") < part.index("## Reconstruction")


@pytest.mark.parametrize("name", ["plate_4xM3", "cube_10"])
def test_existing_fixtures_keep_every_old_line(analyses, name: str) -> None:  # type: ignore[no-untyped-def]
    """The new section only adds lines: the part's size line is still there."""
    from stepscribe.describe.part_describer import size_text

    assert size_text(analyses(name).parts[0].part)
