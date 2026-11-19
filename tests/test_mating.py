# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T049: which feature of one part meets which feature of another, and the gap between them."""

from __future__ import annotations

from pathlib import Path

import pytest

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.assembly import build_instances
from stepscribe.assembly.contacts import part_faces
from stepscribe.assembly.mating import find_mates, fit_class
from stepscribe.pack.writer import write_pack


def _mates(step_files, name: str):  # type: ignore[no-untyped-def]
    a = analyze_full(step_files[name], AnalyzeOptions(no_timestamp=True))
    assert a.report.assembly is not None
    return a, a.report.assembly.mates


def test_groove_and_rib_are_paired_with_a_gap(step_files) -> None:  # type: ignore[no-untyped-def]
    a, mates = _mates(step_files, "groove_rib_assembly")
    assert len(mates) == 1
    m = mates[0]
    assert (m.id, m.kind, m.feature_a) == ("MT001", "groove_rib", "C001")
    base = next(i for i in a.report.assembly.instances if i.part_id == "PRT001")  # type: ignore[union-attr]
    assert m.instance_a == base.id  # the base holds the groove, the cover holds the rib
    assert m.feature_b.startswith("faces F")
    assert m.clearance_mm == pytest.approx(0.10, abs=1e-6)  # 0.5 mm groove, 0.4 mm rib
    assert (m.gap_a_mm, m.gap_b_mm) == (pytest.approx(0.05), pytest.approx(0.05))
    assert m.fit == "clearance"


def test_pin_in_hole_gives_a_diametral_fit(step_files) -> None:  # type: ignore[no-untyped-def]
    a, mates = _mates(step_files, "pin_in_hole_assembly")
    assert len(mates) == 1
    m = mates[0]
    assert m.kind == "pin_hole" and m.feature_a == "H001"
    assert m.clearance_mm == pytest.approx(0.02, abs=1e-6) and m.fit == "clearance"
    assert m.gap_a_mm is None and m.gap_b_mm is None
    assert a.report.parts[0].holes[0].id == "H001"


def test_no_pair_when_nothing_faces(step_files) -> None:  # type: ignore[no-untyped-def]
    _a, mates = _mates(step_files, "groove_rib_far_assembly")  # the cover is 5 mm up
    assert mates == []


def test_table_is_symmetric_in_part_order(step_files) -> None:  # type: ignore[no-untyped-def]
    for name in ("groove_rib_assembly", "pin_in_hole_assembly"):
        a = analyze_full(step_files[name], AnalyzeOptions(no_timestamp=True))
        instances = build_instances(a)
        faces = {i.part_id: part_faces(i.ap.geom) for i in instances}
        forward = find_mates(instances, faces)
        backward = find_mates(list(reversed(instances)), faces)
        assert forward and [m.model_dump() for m in forward] == [m.model_dump() for m in backward]


def test_the_class_comes_from_the_number_only() -> None:
    assert [fit_class(v) for v in (0.5, 0.02, 0.011, 0.01, 0.0, -0.01, -0.011, -0.3)] == [
        "clearance",
        "clearance",
        "clearance",
        "transition",
        "transition",
        "transition",
        "interference",
        "interference",
    ]


def test_a_rib_wider_than_its_groove_is_an_interference(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from assembly_fixtures import Node, write_assembly  # type: ignore[import-not-found]
    from build123d import Box, Location, Pos

    base = Box(40, 30, 10) - Pos(0, 0, 4.5) * Box(0.5, 20, 1.0001)
    cover = Pos(0, 0, 6.5) * Box(40, 30, 3) + Pos(0, 0, 4.5) * Box(0.6, 20, 1.0)
    root = Node(
        "T", children=[Node("Base", "Base", Location()), Node("Cover", "Cover", Location())]
    )
    path = write_assembly(tmp_path / "tight.step", {"Base": base, "Cover": cover}, root)
    a = analyze_full(path, AnalyzeOptions(no_timestamp=True))
    mates = a.report.assembly.mates  # type: ignore[union-attr]
    assert len(mates) == 1 and mates[0].fit == "interference"
    assert mates[0].clearance_mm == pytest.approx(-0.10, abs=1e-6)


def test_the_table_is_printed_in_the_pack_and_says_when_it_is_empty(
    step_files, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    a = analyze_full(step_files["groove_rib_assembly"], AnalyzeOptions(no_timestamp=True))
    folder = write_pack(a, tmp_path / "with", images=False)
    text = (folder / "02_assembly.md").read_text(encoding="utf-8")
    assert "## Mating features" in text
    line = next(ln for ln in text.splitlines() if ln.startswith("- MT001"))
    assert "groove C001 of INS001 (PRT001)" in line and "of INS002 (PRT002)" in line
    assert "width clearance 0.10 mm; 0.05 and 0.05 mm on the two sides (clearance)" in line
    assert "MT001" in (folder / "context_pack.md").read_text(encoding="utf-8")

    far = analyze_full(step_files["groove_rib_far_assembly"], AnalyzeOptions(no_timestamp=True))
    folder = write_pack(far, tmp_path / "far", images=False)
    block = (folder / "02_assembly.md").read_text(encoding="utf-8").split("## Mating features")[1]
    assert block.split("## Fastener joints")[0].strip().endswith("- none found")


def test_report_json_has_no_mates_key_when_there_are_none(step_files) -> None:  # type: ignore[no-untyped-def]
    far = analyze_full(step_files["groove_rib_far_assembly"], AnalyzeOptions(no_timestamp=True))
    assert "mates" not in far.report.model_dump(mode="json")["assembly"]
    near = analyze_full(step_files["groove_rib_assembly"], AnalyzeOptions(no_timestamp=True))
    assert near.report.model_dump(mode="json")["assembly"]["mates"][0]["id"] == "MT001"


def test_a_single_part_has_no_mates(step_files) -> None:  # type: ignore[no-untyped-def]
    a = analyze_full(step_files["cube_10"], AnalyzeOptions(no_timestamp=True))
    assert a.report.assembly is None
