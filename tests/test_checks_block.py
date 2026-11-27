# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""D3: the "Checks run on this result" block at the end of ``00_READ_ME_FIRST.md``."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from stepscribe.analysis import AnalyzeOptions
from stepscribe.exporter import export
from stepscribe.verify.checks import NOTE, CheckResult, checks_block, run_checks

OPTS = AnalyzeOptions(no_timestamp=True)
HEADING = "## Checks run on this result"
BANNED = re.compile(r"\b(verified|accurate|secure|guarantee\w*|proves?)\b", re.I)


def _readme(folder: Path) -> str:
    return (folder / "00_READ_ME_FIRST.md").read_text("utf-8")


@pytest.fixture(scope="module")
def plates(step_files: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    return Path(
        export(step_files["two_plates_assembly"], tmp_path_factory.mktemp("cb"), OPTS).folder
    )


def test_the_block_is_last_in_the_read_me_and_says_what_it_does_not_show(plates: Path) -> None:
    text = _readme(plates / "pack")
    assert text.count(HEADING) == 1
    block = text.split(HEADING)[1]
    assert "internal consistency checks" in block
    assert NOTE in block
    assert "not a statement that a value is right" in block
    assert not BANNED.search(block)
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_the_block_lists_every_check_the_command_runs(plates: Path) -> None:
    block = _readme(plates / "pack").split(HEADING)[1]
    results = run_checks(plates)
    assert len(results) == 9
    for r in results:
        assert f"- **{r.title}**" in block
    assert f"{sum(r.status == 'pass' for r in results)} passed" in block


def test_a_single_part_pack_has_the_block_too(step_files: dict[str, Path], tmp_path: Path) -> None:
    res = export(step_files["plate_4xM3"], tmp_path / "one", OPTS)
    assert HEADING in _readme(Path(res.folder) / "pack")


def test_the_block_is_deterministic(step_files: dict[str, Path], tmp_path: Path) -> None:
    a = export(step_files["two_plates_assembly"], tmp_path / "a", OPTS)
    b = export(step_files["two_plates_assembly"], tmp_path / "b", OPTS)
    assert _readme(Path(a.folder) / "pack") == _readme(Path(b.folder) / "pack")


def test_a_failed_check_is_named_as_failed() -> None:
    block = checks_block(
        [
            CheckResult("a", "Part IDs are unique", "pass", "no contradiction found in 2 parts"),
            CheckResult("b", "References resolve", "fail", "R001 names PRT009"),
            CheckResult("c", "URDF is a tree", "not_applicable", "no robot"),
        ]
    )
    assert "1 passed, 1 failed, 1 not applicable" in block
    assert "- **References resolve**: FAILED. R001 names PRT009" in block
    assert not BANNED.search(block)
