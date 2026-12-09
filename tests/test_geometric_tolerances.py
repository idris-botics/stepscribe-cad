# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Geometric tolerances and datums a STEP file states: read, tied to faces, repeated, never checked or dropped."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from OCP.Interface import Interface_Static
from step_data_fixtures import Dim, PartSpec, Tol, write_step_data_fixture

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.io import step_apply, step_meta
from stepscribe.io.report_writer import report_to_json
from stepscribe.io.step_reader import read_step
from stepscribe.pack.writer import write_pack

BLOCK = PartSpec(
    "Block",
    tols=[Tol("Flatness", 0.05, "top"), Tol("Perpendicularity", 0.1, "side", "A")],
    datums={"A": "bottom"},
)


def analyse(path: Path):  # type: ignore[no-untyped-def]
    return analyze_full(path, AnalyzeOptions(no_timestamp=True))


def face_height(analysis, face_id: str) -> tuple[float, float]:  # type: ignore[no-untyped-def]
    """(x, z) of the centroid of a face of the first part."""
    centre = analysis.parts[0].geom.table.by_id(face_id).centroid
    return round(float(centre[0]), 3), round(float(centre[2]), 3)


@pytest.fixture(scope="module")
def block(tmp_path_factory) -> Path:  # type: ignore[no-untyped-def]
    return write_step_data_fixture(tmp_path_factory.mktemp("gdt") / "block.step", [BLOCK])


def test_tolerances_and_datums_are_read_and_tied_to_their_faces(block: Path) -> None:
    analysis = analyse(block)
    data = analysis.report.parts[0].from_step
    assert data is not None
    flat, perp = sorted(data.tolerances, key=lambda t: t.kind)
    assert (flat.kind, flat.value_mm, flat.zone, flat.datums) == ("flatness", 0.05, "width", [])
    assert (perp.kind, perp.value_mm, perp.datums) == ("perpendicularity", 0.1, ["A"])
    assert face_height(analysis, flat.face_ids[0])[1] == 5.0  # the top
    assert face_height(analysis, perp.face_ids[0])[0] == 25.0  # the side
    (datum,) = data.datums
    assert datum.name == "A" and face_height(analysis, datum.face_ids[0])[1] == 0.0  # the bottom
    assert sorted(t.id for t in data.tolerances) == ["GDT001", "GDT002"]
    assert not [w for w in analysis.report.warnings if "tolerance" in w or "datum" in w]


def test_the_part_file_repeats_them_as_statements_that_are_not_checked(
    block: Path, tmp_path: Path
) -> None:
    folder = write_pack(analyse(block), tmp_path)
    md = next((folder / "03_parts").glob("PRT001_*.md")).read_text("utf-8")
    lines = [x for x in md.splitlines() if x.startswith("- From the STEP file:")]
    text = "\n".join(lines)
    assert re.search(r"datum `A` on F\d+\.", text)
    assert re.search(r"flatness tolerance GDT00\d on F\d+, 0\.05 mm\.", text)
    assert re.search(r"perpendicularity tolerance GDT00\d on F\d+, 0\.1 mm, to datum `A`\.", text)
    assert "none of them is checked" in text and "Likely" not in text


def test_zone_material_condition_and_modifiers_are_not_lost(tmp_path: Path) -> None:
    spec = PartSpec(
        "Block",
        tols=[
            Tol("Position", 0.2, "top", "A", zone="Diameter", material="M"),
            Tol("ProfileOfSurface", 0.4, "side", modifier="Common_Zone"),
        ],
        datums={"A": "bottom"},
    )
    data = (
        analyse(write_step_data_fixture(tmp_path / "mods.step", [spec])).report.parts[0].from_step
    )
    assert data is not None
    by_kind = {t.kind: t for t in data.tolerances}
    position = by_kind["position"]
    assert (position.zone, position.material_condition) == ("diameter", "maximum")
    assert by_kind["profile_of_surface"].modifiers == ["common_zone"]


def test_values_stated_in_inches_come_out_in_millimetres(tmp_path: Path) -> None:
    Interface_Static.SetCVal_s("write.step.unit", "INCH")
    try:
        step = write_step_data_fixture(
            tmp_path / "inch.step", [PartSpec("Block", tols=[Tol("Flatness", 0.05, "top")])]
        )
    finally:
        Interface_Static.SetCVal_s("write.step.unit", "MM")
    text = step.read_text("latin-1")
    inch = re.search(r"#(\d+) = \( CONVERSION_BASED_UNIT\('INCH'", text)
    assert inch
    text, changed = re.subn(
        r"(LENGTH_MEASURE_WITH_UNIT\(LENGTH_MEASURE\(5\.E-02\),)#\d+\)",
        lambda m: f"{m.group(1)}#{inch.group(1)})",
        text,
    )
    assert changed == 1
    step.write_text(text, encoding="latin-1")
    (tolerance,) = read_step(step).tolerances
    assert tolerance.value == pytest.approx(0.05 * 25.4)


def test_a_file_without_them_is_written_as_before(tmp_path: Path) -> None:
    step = write_step_data_fixture(
        tmp_path / "dims.step", [PartSpec("Block", "holed", dims=[Dim("distance", 25.0)])]
    )
    (part,) = json.loads(report_to_json(analyse(step).report))["parts"]
    assert "dimensions" in part["from_step"]
    assert not {"tolerances", "datums"} & set(part["from_step"])


def test_what_cannot_be_tied_to_a_face_is_counted(
    block: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(step_apply, "match_face", lambda face, geom: None)
    report = analyse(block).report
    assert (
        "2 geometric tolerance(s) and 1 datum(s) in the file could not be tied to faces of a part "
        "and are not in this report"
    ) in report.warnings


def test_a_datum_used_by_two_tolerances_is_listed_once(tmp_path: Path) -> None:
    spec = PartSpec(
        "Block",
        tols=[Tol("Parallelism", 0.05, "top", "A"), Tol("Perpendicularity", 0.1, "side", "A")],
        datums={"A": "bottom"},
    )
    data = analyse(write_step_data_fixture(tmp_path / "two.step", [spec])).report.parts[0].from_step
    assert data is not None and [d.name for d in data.datums] == ["A"]
    assert len(data.datums[0].face_ids) == 1


def test_a_datum_name_is_cleaned_like_any_text_from_the_file(tmp_path: Path) -> None:
    hostile = "<script>alert(1)</script>"
    spec = PartSpec(
        "Block", tols=[Tol("Parallelism", 0.05, "top", hostile)], datums={hostile: "bottom"}
    )
    report = analyse(write_step_data_fixture(tmp_path / "hostile.step", [spec])).report
    assert "<script>" not in report_to_json(report)


def test_several_files_keep_their_own_tolerances(tmp_path: Path) -> None:
    for name, value in (("a.step", 0.05), ("b.step", 0.2)):
        write_step_data_fixture(
            tmp_path / name, [PartSpec(name[0].upper(), tols=[Tol("Flatness", value, "top")])]
        )
    report = analyze_full(
        [tmp_path / "a.step", tmp_path / "b.step"], AnalyzeOptions(no_timestamp=True)
    ).report
    found = {
        p.name: [t.value_mm for t in p.from_step.tolerances] for p in report.parts if p.from_step
    }
    assert found == {"A": [0.05], "B": [0.2]}


def test_what_lies_beyond_the_limit_is_named(block: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step_meta, "MAX_TOLERANCES", 1)
    model = read_step(block)
    assert len(model.tolerances) == 1
    assert any(
        w.startswith("the file states 1 geometric tolerance(s) beyond the first 1")
        for w in model.warnings
    )
