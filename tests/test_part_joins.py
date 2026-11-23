# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T069: how a cover goes onto a base (direction, reach into the cavity, gaps, fit word, what holds it)."""

from __future__ import annotations

from pathlib import Path

import pytest
from assembly_fixtures import Node, write_assembly
from build123d import Box, Location, Pos, Shape

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.assembly.joining import fit_word, join_sentence


def _base() -> Shape:
    """40 x 30 x 20, open on top, walls and floor 2 mm; the rim is at z = +10."""
    return Box(40, 30, 20) - Pos(0, 0, 2) * Box(36, 26, 20)


def _lid(lip: float, gap: float = 0.2) -> Shape:
    """A 2 mm plate on the rim with, if *lip* > 0, a block of that depth hanging into the cavity."""
    plate = Pos(0, 0, 11) * Box(40, 30, 2)
    if lip <= 0:
        return plate
    return plate + Pos(0, 0, 10 - lip / 2) * Box(36 - 2 * gap, 26 - 2 * gap, lip)


def _report(tmp_path: Path, cover: Shape, at: float = 0.0, held: bool = False):  # type: ignore[no-untyped-def]
    root = Node(
        "Box",
        children=[Node("Base", "Base", Location()), Node("Lid", "Lid", Pos(0, 0, at))],
    )
    path = write_assembly(tmp_path / "box.step", {"Base": _base(), "Lid": cover}, root)
    return analyze_full(path, AnalyzeOptions(no_timestamp=True)).report


def test_a_lid_with_a_lip_reports_direction_reach_gaps_and_fit(tmp_path: Path) -> None:
    rep = _report(tmp_path, _lid(3.0))
    assert rep.assembly is not None and len(rep.assembly.joins) == 1
    j = rep.assembly.joins[0]
    assert j.id == "JN001" and j.kind == "lip_in_cavity"
    assert j.closes_toward == "-Z"
    assert j.overlap_depth_mm == pytest.approx(3.0, abs=0.1)
    for gap in (j.gap_length_low_mm, j.gap_length_high_mm, j.gap_width_low_mm, j.gap_width_high_mm):
        assert gap == pytest.approx(0.2, abs=0.06)
    assert j.clearance_mm == pytest.approx(0.2, abs=0.06)
    assert j.fit == "slip"
    base = next(i for i in rep.assembly.instances if i.path.endswith("Base"))
    assert j.base_instance == base.id and j.cover_instance != base.id


def test_a_snug_lip_is_a_close_fit_and_a_wide_one_is_loose(tmp_path: Path) -> None:
    close = _report(tmp_path, _lid(3.0, gap=0.05)).assembly
    assert close is not None and close.joins[0].fit == "close"
    loose = _report(tmp_path, _lid(3.0, gap=1.0)).assembly
    assert loose is not None and loose.joins[0].fit == "loose"


def test_a_flat_lid_rests_on_the_rim(tmp_path: Path) -> None:
    rep = _report(tmp_path, _lid(0.0))
    assert rep.assembly is not None and len(rep.assembly.joins) == 1
    j = rep.assembly.joins[0]
    assert (j.kind, j.fit, j.overlap_depth_mm, j.clearance_mm) == (
        "rests_on_rim",
        "rests",
        0.0,
        None,
    )
    assert j.gap_length_low_mm is None


def test_a_cover_far_above_is_not_joined(tmp_path: Path) -> None:
    rep = _report(tmp_path, _lid(0.0), at=30.0)
    assert rep.assembly is not None and rep.assembly.joins == []
    assert "joins" not in rep.assembly.model_dump()


def test_a_part_lying_inside_the_cavity_is_not_a_cover(tmp_path: Path) -> None:
    inner = Pos(0, 0, -4) * Box(20, 10, 4)  # on the floor, far below the rim
    rep = _report(tmp_path, inner)
    assert rep.assembly is not None and rep.assembly.joins == []


def test_the_sentence_and_the_pack_text_say_it(tmp_path: Path) -> None:
    rep = _report(tmp_path, _lid(3.0))
    assert rep.assembly is not None
    text = join_sentence(rep.assembly.joins[0])
    assert "goes onto" in text and "moving -Z" in text and "3.0 mm below the rim" in text
    assert "slip fit" in text and "not shown by the shape" in text
    assert rep.assembly.joins[0].held_by == []  # nothing in the file says what holds it
    assert "MT001" in text  # the lip against the cavity wall is also a groove-and-rib mate


def test_fit_words_by_the_smallest_gap() -> None:
    assert fit_word(None) == "rests"
    assert fit_word(-0.2) == "interference"
    assert fit_word(-0.03) == "close"  # inside the tolerance of the plan test: touching
    assert fit_word(0.05) == "close"
    assert fit_word(0.2) == "slip"
    assert fit_word(0.8) == "loose"


def test_the_assembly_order_reads_base_first_then_the_cover(tmp_path: Path) -> None:
    from stepscribe.assembly.joining import assembly_order
    from stepscribe.describe.assembly_describer import assembly_core_context

    rep = _report(tmp_path, _lid(3.0))
    assert rep.assembly is not None
    lines = assembly_order(rep.assembly, {p.id: p.name for p in rep.parts})
    assert lines[0].startswith("Start with INS001") and "opens toward +Z" in lines[0]
    assert lines[1].startswith("Next fit INS002") and "moving it -Z" in lines[1]
    assert "3.0 mm below the rim" in lines[1] and "slip fit" in lines[1]
    assert "a guess" in lines[1]  # nothing in the file says what holds it
    assert assembly_core_context(rep)["order"] == lines


def test_no_order_without_a_join(tmp_path: Path) -> None:
    from stepscribe.assembly.joining import assembly_order

    rep = _report(tmp_path, _lid(0.0), at=30.0)
    assert rep.assembly is not None and assembly_order(rep.assembly) == []
