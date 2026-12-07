# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""What a STEP file states and the report does not hold is named in a warning, never dropped without a word."""

from __future__ import annotations

from pathlib import Path

import pytest
from step_data_fixtures import Dim, PartSpec, Tol, write_step_data_fixture

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.io import step_meta
from stepscribe.io.step_reader import read_step


def unread(warnings: list[str]) -> list[str]:
    return [w for w in warnings if "that were not read" in w]


def test_tolerances_and_datums_are_named_in_the_report(tmp_path: Path) -> None:
    spec = PartSpec(
        "Block",
        tols=[Tol("Flatness", 0.05, "top"), Tol("Perpendicularity", 0.1, "side", "A")],
        datums={"A": "bottom"},
    )
    step = write_step_data_fixture(tmp_path / "gdt.step", [spec])
    report = analyze_full(step, AnalyzeOptions(no_timestamp=True)).report
    assert unread(report.warnings) == [
        "the file states 2 geometric tolerance(s) and 1 datum(s) that were not read: "
        "nothing in this report checks or repeats them"
    ]


def test_a_datum_used_by_two_tolerances_is_counted_once(tmp_path: Path) -> None:
    spec = PartSpec(
        "Block",
        tols=[Tol("Parallelism", 0.05, "top", "A"), Tol("Perpendicularity", 0.1, "side", "A")],
        datums={"A": "bottom"},
    )
    step = write_step_data_fixture(tmp_path / "gdt.step", [spec])
    (warning,) = unread(read_step(step).warnings)
    assert "2 geometric tolerance(s) and 1 datum(s)" in warning


def test_a_tolerance_alone_names_no_datum(tmp_path: Path) -> None:
    step = write_step_data_fixture(
        tmp_path / "flat.step", [PartSpec("Block", tols=[Tol("Flatness", 0.05, "top")])]
    )
    (warning,) = unread(read_step(step).warnings)
    assert warning.startswith("the file states 1 geometric tolerance(s) that were not read")


def test_a_file_with_only_dimensions_gets_no_such_warning(tmp_path: Path) -> None:
    step = write_step_data_fixture(
        tmp_path / "dims.step", [PartSpec("Block", "holed", dims=[Dim("distance", 25.0)])]
    )
    model = read_step(step)
    assert model.dimensions and not unread(model.warnings)


def test_dimensions_beyond_the_limit_are_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    step = write_step_data_fixture(
        tmp_path / "many.step",
        [PartSpec("Block", "holed", dims=[Dim("distance", 25.0), Dim("diameter", 6.0)])],
    )
    monkeypatch.setattr(step_meta, "MAX_DIMENSIONS", 1)
    model = read_step(step)
    assert len(model.dimensions) == 1
    (warning,) = unread(model.warnings)
    assert warning.startswith(
        "the file states 1 dimension(s) beyond the first 1 that were not read"
    )
