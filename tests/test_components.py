# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T051: parts that are inside the design but not in the STEP file (``components:``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.pack.design_context import context_text, load_context
from stepscribe.pack.writer import write_pack
from stepscribe.understanding.components import (
    check_components,
    component_lines,
    parse_components,
)
from stepscribe.understanding.session import Session

# the box: a 38 x 30 pocket 10 deep (C001) and a 9 x 3 opening in the -Y face at x = -5, z = 3 (C002)
BOARD = {"name": "main board", "kind": "board", "size_mm": [40.0, 22.0, 1.6], "z_bottom_mm": 3.0}


def _analysis(step_files, ctx: dict[str, Any] | None):  # type: ignore[no-untyped-def]
    opts = AnalyzeOptions(no_timestamp=True)
    if ctx is not None:
        opts.extra["context"] = ctx
    return analyze_full(step_files["component_box"], opts), opts


def _check(step_files, components: list[Any]):  # type: ignore[no-untyped-def]
    ctx = {"components": components}
    a, _ = _analysis(step_files, ctx)
    return check_components(parse_components(ctx), a.report)


def _pack(tmp_path: Path, step_files, ctx: dict[str, Any]):  # type: ignore[no-untyped-def]
    path = tmp_path / "design_context.yaml"
    path.write_text(yaml.safe_dump(ctx), encoding="utf-8")
    a, opts = _analysis(step_files, load_context(path))
    Session(a, opts, limit=15)
    folder = write_pack(a, tmp_path / "pack", context_file=path)
    return a, folder, (folder / "04_design_context.md").read_text(encoding="utf-8")


def test_components_are_read_and_printed(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    ctx = {
        "components": [
            {**BOARD, "tallest_part_mm": 4.5, "position_mm": [10.0, 8.0]},
            {
                "name": "slide switch",
                "kind": "switch",
                "mounted_on": "main board",
                "lever": {"height_mm": 2.0, "direction": "+X", "travel_mm": 3.0},
            },
            {"name": "button", "kind": "button", "position_mm": [30.0, 15.0], "height_mm": 5.0},
        ]
    }
    a, folder, page = _pack(tmp_path, step_files, ctx)
    assert "## Components inside the design" in page
    row = next(ln for ln in page.splitlines() if ln.startswith("- main board (board)"))
    assert "size 40 x 22 x 1.6 mm" in row and "underside 3 mm above the floor" in row
    assert "tallest part 4.5 mm above the board" in row and "lower corner at x 10, y 8 mm" in row
    assert row.endswith("Stated by the designer.")
    lever = next(ln for ln in page.splitlines() if ln.startswith("- slide switch (switch)"))
    assert "on main board" in lever and "moves along +x" in lever and "travel 3" in lever
    assert "button (button)" in page and "height 5" in page
    assert "component: main board (board)" in (folder / "context_pack.md").read_text(
        encoding="utf-8"
    )
    assert "Components inside the design" not in (
        (folder / "03_parts").glob("PRT001*.md").__next__().read_text(encoding="utf-8")
    )
    assert a.report.parts  # the part itself is unchanged


def test_board_must_fit_inside_the_base(step_files) -> None:  # type: ignore[no-untyped-def]
    lines, warnings = _check(step_files, [BOARD])
    w = next(w for w in warnings if "main board" in w)
    assert "is 2.0 mm wider than the cavity C001 of PRT001" in w
    assert "board 22.0 x 40.0 mm" in w and "cavity 30.0 x 38.0 mm" in w
    assert any("Checked against the largest recess, C001 of PRT001" in ln for ln in lines)

    small = {**BOARD, "size_mm": [36.0, 22.0, 1.6]}
    lines, warnings = _check(step_files, [small])
    assert not [w for w in warnings if "wider" in w]
    assert any(
        "'main board' fits the cavity C001 of PRT001: 8.00 and 2.00 mm to spare" in ln
        for ln in lines
    )


def test_a_board_that_is_too_tall_for_the_cavity_is_reported(step_files) -> None:  # type: ignore[no-untyped-def]
    tall = {**BOARD, "size_mm": [30.0, 20.0, 1.6], "z_bottom_mm": 6.0, "tallest_part_mm": 4.0}
    _lines, warnings = _check(step_files, [tall])
    w = next(w for w in warnings if "tallest part" in w)
    assert "reaches 11.6 mm above the floor" in w and "10.0 mm" in w and "1.6 mm too tall" in w


def test_connector_opening_must_match_a_cutout(step_files) -> None:  # type: ignore[no-untyped-def]
    here = {"name": "usb", "kind": "connector", "opening": {"face": "-y", "centre_mm": [-5.0, 3.0]}}
    lines, warnings = _check(step_files, [here])
    assert not warnings
    assert any("opening of 'usb' matches the cut-out C002 of PRT001" in ln for ln in lines)

    far = {"name": "usb", "kind": "connector", "opening": {"face": "-y", "centre_mm": [20.0, 3.0]}}
    _lines, warnings = _check(step_files, [far])
    assert any(
        "no cut-out on face -Y at 20.0, 3.0 within 2 mm for the opening of 'usb'" in w
        for w in warnings
    )

    wrong_face = {**far, "opening": {"face": "+x", "centre_mm": [-5.0, 3.0]}}
    _lines, warnings = _check(step_files, [wrong_face])
    assert any("no cut-out on face +X" in w for w in warnings)

    near = {"name": "usb", "opening": {"face": "-y", "centre_mm": [-3.5, 4.5]}}
    assert not _check(step_files, [near])[1]  # 1.5 mm off on each axis is still inside the 2 mm


def test_a_cutout_smaller_than_the_stated_opening_is_reported(step_files) -> None:  # type: ignore[no-untyped-def]
    big = {
        "name": "usb",
        "opening": {"face": "-y", "centre_mm": [-5.0, 3.0], "size_mm": [12.0, 3.2]},
    }
    _lines, warnings = _check(step_files, [big])
    w = next(w for w in warnings if "smaller than the opening of 'usb'" in w)
    assert "3.0 mm smaller" in w and "cut-out 3.0 x 9.0 mm" in w and "opening 3.2 x 12.0 mm" in w
    ok = {**big, "opening": {**big["opening"], "size_mm": [9.0, 3.0]}}
    assert not _check(step_files, [ok])[1]


def test_lever_height_against_the_cover(step_files) -> None:  # type: ignore[no-untyped-def]
    switch = {
        "name": "slide switch",
        "kind": "switch",
        "mounted_on": "main board",
        "lever": {"height_mm": 6.5, "direction": "+x"},
    }
    small = {**BOARD, "size_mm": [30.0, 20.0, 1.6]}  # top face at 4.6 mm; the lever reaches 11.1 mm
    lines, warnings = _check(step_files, [small, switch])
    w = next(w for w in warnings if "lever" in w)
    assert "reaches 11.1 mm above the floor" in w
    assert "the cover's inner face is at 10.0 mm" in w and "1.1 mm too tall" in w

    low = {**switch, "lever": {"height_mm": 4.0}}
    lines, warnings = _check(step_files, [small, low])
    assert not [w for w in warnings if "lever" in w]
    assert any("clearance 1.40 mm" in ln for ln in lines)


def test_bad_values_are_reported_and_not_used(step_files) -> None:  # type: ignore[no-untyped-def]
    comps = parse_components(
        {
            "components": [
                {
                    "name": "a",
                    "size_mm": [-3, 2, 1],
                    "colour": "red",
                    "kind": "gizmo",
                    "lever": {"direction": "up", "height_mm": "tall"},
                    "opening": {"face": "-y", "centre_mm": [1], "size_mm": [0, 2]},
                },
                {"name": "A"},
                {"kind": "board"},
            ]
        }
    )
    assert [c.name for c in comps.items] == ["a"]
    a = comps.items[0]
    assert a.size_mm is None and a.kind == "other"
    assert a.lever is not None and a.lever.direction is None and a.lever.height_mm is None
    assert a.opening is not None and a.opening.centre_mm is None and a.opening.size_mm is None
    said = "\n".join(comps.problems)
    for needle in (
        "'a' size_mm[0] is -3, which is negative; not used",
        "'a' has an unknown key 'colour'",
        "kind 'gizmo' is not one of",
        "lever direction 'up' is not one of",
        "lever height_mm must be a number (mm), not 'tall'",
        "opening centre_mm must be 2 numbers",
        "opening size_mm[0] is 0, which is not above zero",
        "the name 'A' is used twice",
        "entry 3 has no name",
    ):
        assert needle in said, needle
    ctx = {"components": [{"name": "a", "size_mm": [-3, 2, 1]}]}
    a_full, _ = _analysis(step_files, ctx)
    s = Session(a_full, AnalyzeOptions(no_timestamp=True, extra={"context": ctx}), limit=15)
    assert any("size_mm[0] is -3," in w for w in s.analysis.report.warnings)


def test_a_structural_mistake_is_refused_with_a_message_that_names_it(tmp_path: Path) -> None:
    for text, needle in (
        ("components: board\n", "components: must be a list"),
        ("components: [one]\n", "components 1 must be a mapping"),
    ):
        path = tmp_path / "c.yaml"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match=needle):
            load_context(path)


def test_no_recess_means_not_checked_not_wrong(step_files) -> None:  # type: ignore[no-untyped-def]
    lines, warnings = _check(step_files, [{**BOARD, "inside": "NoSuchPart"}])
    assert not [w for w in warnings if "wider" in w]
    assert any(
        ln.startswith("Not checked: main board ('NoSuchPart' matches no part)") for ln in lines
    )


def test_nothing_changes_without_the_section(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    a, folder, page = _pack(tmp_path, step_files, {"purpose": "a test box"})
    assert "Components inside the design" not in page
    assert not [w for w in a.report.warnings if w.startswith("components:")]
    assert component_lines({"purpose": "x"}, a.report) == []
    assert "component" not in context_text({"purpose": "x"})


def test_the_export_and_the_warnings_carry_the_components(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """The single-file export writes the page by a second path; both must show the section."""
    from typer.testing import CliRunner

    from stepscribe.cli import app

    ctx = tmp_path / "design_context.yaml"
    ctx.write_text(yaml.safe_dump({"components": [BOARD]}), encoding="utf-8")
    out = tmp_path / "out"
    res = CliRunner().invoke(
        app,
        [
            "export",
            str(step_files["component_box"]),
            "-o",
            str(out),
            "--context",
            str(ctx),
            "--no-images",
        ],
    )
    assert res.exit_code == 0, res.output
    root = next(out.glob("*_stepscribe"))
    full = next(root.glob("*_FULL.md")).read_text(encoding="utf-8")
    assert "Components inside the design" in full and "wider than the cavity C001 of PRT001" in full
    page = (root / "pack" / "04_design_context.md").read_text(encoding="utf-8")
    assert "Components inside the design" in page


def test_the_example_file_loads_without_a_problem() -> None:
    root = Path(__file__).resolve().parent.parent
    ctx = load_context(root / "examples" / "components.yaml")
    comps = parse_components(ctx)
    assert [c.name for c in comps.items] == [
        "main board",
        "slide switch",
        "usb connector",
        "button",
    ]
    assert comps.problems == []


def test_a_bare_on_key_is_explained(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("components:\n  - name: sw\n    on: board\n", encoding="utf-8")
    comps = parse_components(load_context(path))
    assert any("write mounted_on:" in p for p in comps.problems)


def test_a_check_that_fails_is_also_a_warning_of_the_report(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    a, _folder, _page = _pack(tmp_path, step_files, {"components": [BOARD]})
    assert any(
        "the board 'main board' is 2.0 mm wider than the cavity C001" in w
        for w in a.report.warnings
    )
    again = Session(
        a, AnalyzeOptions(no_timestamp=True, extra={"context": {"components": [BOARD]}}), limit=15
    )
    again.pipe.finish(again.answers, again.context)
    assert len([w for w in a.report.warnings if "wider than the cavity" in w]) == 1  # not repeated
