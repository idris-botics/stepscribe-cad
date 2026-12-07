# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""What a STEP file states beyond the reading limits is named in a warning, never dropped without a word."""

from __future__ import annotations

from pathlib import Path

import pytest
from step_data_fixtures import Dim, PartSpec, write_step_data_fixture

from stepscribe.io import step_meta
from stepscribe.io.step_reader import read_step


def unread(warnings: list[str]) -> list[str]:
    return [w for w in warnings if "that were not read" in w]


def test_a_file_within_the_limits_gets_no_such_warning(tmp_path: Path) -> None:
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
