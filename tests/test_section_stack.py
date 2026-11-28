# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T044: cross-sections at every height where the shape changes, along X, Y and Z."""

from __future__ import annotations

import pytest

from stepscribe.geometry.section_stack import AXES, section_lines, section_stack


def _stacks(analyses, name: str = "section_block"):  # type: ignore[no-untyped-def]
    return section_stack(analyses(name).parts[0].geom)


def _near(values, target: float, tol: float = 0.02) -> bool:  # type: ignore[no-untyped-def]
    return any(abs(v - target) <= tol for v in values)


def test_stack_finds_every_change_height(analyses) -> None:  # type: ignore[no-untyped-def]
    z = _stacks(analyses)[2].change_heights
    # the step at -5, the groove from 0 to 1, the V notch starting at 10 - sqrt(2)
    for expected in (-5.0, 0.0, 1.0, 10 - 2**0.5):
        assert _near(z, expected), (expected, z)
    assert len(z) == 4, z  # and no others
    assert all(b - a >= 0.05 for a, b in zip(z, z[1:], strict=False))


def test_stack_table_lists_outline_per_height(analyses) -> None:  # type: ignore[no-untyped-def]
    z = _stacks(analyses)[2]
    low, step, groove, above, notch = z.rows
    # below the step: the full 40 x 30 outline
    assert (round(low.width, 2), round(low.length, 2)) == (40.0, 30.0)
    assert round(low.area, 1) == 1200.0
    # in the step the +X side is cut back by 2 mm
    assert round(step.width, 2) == 38.0 and round(step.length, 2) == 30.0
    assert round(step.area, 1) == 1140.0
    # in the groove the +Y wall is 2 mm shallower
    assert round(groove.length, 2) == 28.0
    assert round(groove.area, 1) == 38.0 * 28.0
    assert (low.islands, low.holes) == (1, 0)
    assert above.lo == pytest.approx(1.0, abs=0.01)
    assert notch.lo == pytest.approx(10 - 2**0.5, abs=0.01)
    assert notch.area < above.area


def test_stack_is_deterministic_and_rounded(analyses) -> None:  # type: ignore[no-untyped-def]
    a = section_lines(_stacks(analyses))
    b = section_lines(_stacks(analyses))
    assert a == b
    for st in _stacks(analyses):
        for r in st.rows:
            assert r.lo == round(r.lo, 2) and r.hi == round(r.hi, 2) and r.at == round(r.at, 2)


def test_stack_covers_all_three_axes(analyses) -> None:  # type: ignore[no-untyped-def]
    x, y, z = _stacks(analyses)
    assert (x.axis, y.axis, z.axis) == (0, 1, 2) and AXES == "XYZ"
    assert _near(x.change_heights, 18.0)  # the step
    assert _near(y.change_heights, 13.0)  # where the groove begins in the +Y wall
    assert _near(y.change_heights, -15 + 2**0.5)  # where the V notch ends inside the block


def test_a_plain_block_has_one_row_per_axis_and_no_change(analyses) -> None:  # type: ignore[no-untyped-def]
    for st in _stacks(analyses, "cube_10"):
        assert len(st.rows) == 1 and st.change_heights == ()
        assert st.rows[0].area == pytest.approx(100.0, abs=0.01)


def test_holes_are_counted(analyses) -> None:  # type: ignore[no-untyped-def]
    # a plate with four through holes: a cut across the plate shows four openings
    plate = _stacks(analyses, "plate_4xM3")
    assert any(r.holes == 4 for st in plate for r in st.rows), [
        (r.axis, r.holes) for st in plate for r in st.rows
    ]


def test_text_says_what_it_shows_and_what_it_left_out(analyses) -> None:  # type: ignore[no-untyped-def]
    text = "\n".join(section_lines(_stacks(analyses)))
    assert "**Z cuts**" in text and "**X cuts**" in text and "**Y cuts**" in text
    assert "Change heights along Z: -5.00, 0.00, 1.00, 8.59." in text
    assert "| -10.00 | -5.00 |" in text


def test_more_rows_than_the_cap_say_how_many_were_left_out(monkeypatch, analyses) -> None:  # type: ignore[no-untyped-def]
    import stepscribe.geometry.section_stack as ss

    monkeypatch.setattr(ss, "MAX_ROWS_PER_AXIS", 2)
    z = ss.axis_stack(analyses("section_block").parts[0].geom, 2)
    assert len(z.rows) == 2 and z.dropped == 3
    assert "3 more rows were left out" in "\n".join(ss.section_lines([z]))


# ------------------------------------------------------------------------- pack and pictures
def test_the_table_is_written_for_the_full_set_and_for_the_sections_group_only() -> None:
    from stepscribe.render.extra_images import custom_set, wants_section_table

    assert wants_section_table("full") and wants_section_table(custom_set(["sections"]))
    for s in ("basic", "standard", custom_set(["holes", "dimensions"])):
        assert not wants_section_table(s)


def test_panels_are_the_biggest_changes_and_ordered(analyses) -> None:  # type: ignore[no-untyped-def]
    from stepscribe.geometry.section_stack import pick_panels

    stacks = _stacks(analyses)
    three = pick_panels(stacks, 3)
    assert len(three) == 3 and three == pick_panels(stacks, 3)
    assert [(r.axis, r.at) for r in three] == sorted((r.axis, r.at) for r in three)
    assert len(pick_panels(_stacks(analyses, "cube_10"), 6)) == 1  # no change: one cut


def test_the_cut_sheet_is_drawn_and_captioned(step_files, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from image_helpers import fresh, non_white

    from stepscribe.describe.image_captions import caption_for
    from stepscribe.pack.writer import write_pack

    folder = write_pack(
        fresh(step_files, "section_block"),
        tmp_path / "cuts",
        images=True,
        image_set="custom:sections",
    )
    path = folder / "images/parts/PRT001_cuts.png"
    assert path.is_file() and 0.01 < non_white(path) < 0.9
    part = next((folder / "03_parts").glob("PRT001*.md")).read_text(encoding="utf-8")
    assert "### Cross-sections (part axes, mm)" in part
    assert "Change heights along Z: -5.00, 0.00, 1.00, 8.59." in part
    assert "## Dimensions (part axes, mm)" in part  # the heading carries the table too
    assert "Axis-aligned size (X × Y × Z)" not in part  # but the dimension lists were not chosen
    index = (folder / "images" / "INDEX.md").read_text("utf-8")
    assert "PRT001_cuts.png" in index and "largest change are shown" in index
    report = fresh(step_files, "section_block").report
    cap = caption_for("images/parts/PRT001_cuts.png", report)
    assert cap is not None and cap.kind == "cross-section sheet"


def test_the_standard_set_has_neither_table_nor_sheet(step_files, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from image_helpers import extras, pack

    folder = pack(step_files, tmp_path, "section_block", "standard")
    assert "images/parts/PRT001_cuts.png" not in extras(folder)
    part = next((folder / "03_parts").glob("PRT001*.md")).read_text(encoding="utf-8")
    assert "Cross-sections" not in part
