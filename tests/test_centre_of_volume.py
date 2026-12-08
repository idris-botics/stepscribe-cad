# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T060: with no material, the overview gives the centre of volume, labelled as that and not as the centre of mass."""

from __future__ import annotations

from pathlib import Path

from assembly_fixtures import Node, write_assembly
from build123d import Box, Location, Pos

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.describe.assembly_describer import centre_of_volume_text


def _stack(tmp: Path):  # type: ignore[no-untyped-def]
    protos = {"Big": Box(20, 20, 10), "Small": Box(10, 10, 10)}
    root = Node(
        "stack",
        children=[Node("A", "Big", Pos(0, 0, 5)), Node("B", "Small", Pos(0, 0, 15))],
    )
    return write_assembly(tmp / "stack.step", protos, root)


def test_the_centre_of_volume_weights_each_part_by_its_volume(tmp_path: Path) -> None:
    a = analyze_full(_stack(tmp_path), AnalyzeOptions(understanding=False))
    assert a.report.assembly is not None and a.report.assembly.center_of_mass is None
    # volumes 4000 and 1000 at z 5 and 15: (4000 * 5 + 1000 * 15) / 5000 = 7
    assert centre_of_volume_text(a.report) == "(0.0, 0.0, 7.0)"


def test_the_centre_of_volume_follows_a_placement(tmp_path: Path) -> None:
    protos = {"Big": Box(20, 20, 10)}
    root = Node(
        "two",
        children=[
            Node("A", "Big", Location((40, -10, 5))),
            Node("B", "Big", Location((40, -10, 25))),
        ],
    )
    a = analyze_full(
        write_assembly(tmp_path / "two.step", protos, root), AnalyzeOptions(understanding=False)
    )
    assert centre_of_volume_text(a.report) == "(40.0, -10.0, 15.0)"


def test_with_a_material_the_centre_of_mass_is_used_and_there_is_no_centre_of_volume(
    tmp_path: Path,
) -> None:
    a = analyze_full(_stack(tmp_path), AnalyzeOptions(density=2.7))
    assert a.report.assembly is not None and a.report.assembly.center_of_mass is not None
    assert centre_of_volume_text(a.report) is None


def test_the_overview_says_what_the_number_is(tmp_path: Path) -> None:
    from stepscribe.exporter import export

    res = export(_stack(tmp_path), tmp_path / "out", AnalyzeOptions(no_timestamp=True))
    text = Path(res.full).read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- Centre of volume"))
    assert "(0.0, 0.0, 7.0) mm" in line and "not the centre of mass" in line
    assert "- Centre of mass:" not in text
