# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T042: the bill of materials as ``data/bom.csv``, for a spreadsheet."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from stepscribe.analysis import AnalyzeOptions
from stepscribe.exporter import export
from stepscribe.models.schema import BOMLine, Report
from stepscribe.pack.bom_csv import COLUMNS, bom_row, write_bom_csv

OPTS = AnalyzeOptions(no_timestamp=True)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _report(folder: Path) -> Report:
    return Report.model_validate(json.loads((folder / "data" / "report.json").read_text("utf-8")))


@pytest.fixture(scope="module")
def plates(step_files: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    return Path(
        export(step_files["two_plates_assembly"], tmp_path_factory.mktemp("bom"), OPTS).folder
    )


def test_bom_csv_rows_match_the_report(plates: Path) -> None:
    report = _report(plates)
    assert report.assembly is not None
    rows = _rows(plates / "data" / "bom.csv")
    assert list(rows[0]) == COLUMNS
    assert [r["part_id"] for r in rows] == [b.part_id for b in report.assembly.bom]
    assert [r["name"] for r in rows] == [b.name for b in report.assembly.bom]
    assert sum(int(r["quantity"]) for r in rows) == len(report.assembly.instances)
    parts = {p.id: p for p in report.parts}
    for r, b in zip(rows, report.assembly.bom, strict=True):
        assert r["category"] == b.category
        if b.mass_each_g is None:
            assert r["mass_each_g"] == r["mass_total_g"] == ""
        else:
            assert float(r["mass_each_g"]) == pytest.approx(b.mass_each_g, abs=0.001)
            assert float(r["mass_total_g"]) == pytest.approx(b.quantity * b.mass_each_g, abs=0.002)
        want = sorted(parts[b.part_id].bbox.size.model_dump().values())
        assert [float(v) for v in r["size_mm"].split(" x ")] == pytest.approx(want, abs=0.05)


def test_the_export_holds_the_pack_copy_and_lists_the_file(plates: Path) -> None:
    assert (plates / "pack" / "data" / "bom.csv").read_bytes() == (
        plates / "data" / "bom.csv"
    ).read_bytes()
    assert "data/bom.csv" in (plates / "manifest.json").read_text("utf-8")


def test_bom_csv_neutralises_formula_cells() -> None:
    for name in ("=1+1", "@x", "+cmd", "-2+3", "\tx"):
        row = bom_row(BOMLine(part_id="PRT001", name=name, quantity=1, category="fabricated"), None)
        assert row["name"] == "'" + name
    plain = bom_row(
        BOMLine(part_id="PRT001", name="Bracket", quantity=2, category="fabricated"), None
    )
    assert plain["name"] == "Bracket" and plain["quantity"] == "2"
    assert (
        plain["mass_each_g"] == plain["mass_total_g"] == plain["size_mm"] == ""
    )  # not known: empty, never 0


def test_bom_csv_reads_back_with_the_quote(tmp_path: Path, plates: Path) -> None:
    report = _report(plates)
    assert report.assembly is not None
    report.assembly.bom[0].name = "=1+1"
    out = write_bom_csv(report, tmp_path / "bom.csv")
    assert out is not None
    assert _rows(out)[0]["name"] == "'=1+1"
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")  # the byte-order mark spreadsheets need


def test_bom_csv_is_deterministic(step_files: dict[str, Path], tmp_path: Path) -> None:
    a = export(step_files["two_plates_assembly"], tmp_path / "a", OPTS)
    b = export(step_files["two_plates_assembly"], tmp_path / "b", OPTS)
    assert (Path(a.folder) / "data" / "bom.csv").read_bytes() == (
        Path(b.folder) / "data" / "bom.csv"
    ).read_bytes()


def test_single_part_file_has_no_bom_csv(step_files: dict[str, Path], tmp_path: Path) -> None:
    res = export(step_files["plate_4xM3"], tmp_path / "one", OPTS)
    assert not (Path(res.folder) / "data" / "bom.csv").exists()
    assert not (Path(res.folder) / "pack" / "data" / "bom.csv").exists()
