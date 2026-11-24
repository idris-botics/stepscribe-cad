# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""V07: a STEP file with raw non-UTF-8 text gets a warning; names are never repaired or rewritten."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.cli import app
from stepscribe.io.step_text import NON_UTF8_WARNING, has_non_utf8_text, non_utf8_warning

ASSEMBLY = "two_plates_assembly"  # its prototype is named 'Plate'


def _variant(step_files: dict[str, Path], tmp_path: Path, name: bytes, label: str) -> Path:
    """The fixture with every ``'Plate'`` replaced by *name* (raw bytes) in the file."""
    data = step_files[ASSEMBLY].read_bytes()
    assert b"'Plate'" in data
    out = tmp_path / f"{label}.step"
    out.write_bytes(data.replace(b"'Plate'", b"'" + name + b"'"))
    return out


def test_latin1_bytes_give_the_warning(step_files: dict[str, Path], tmp_path: Path) -> None:
    path = _variant(step_files, tmp_path, "Üni".encode("latin-1"), "latin1")
    assert has_non_utf8_text(path)
    assert non_utf8_warning(path) == NON_UTF8_WARNING
    report = analyze_full(path, AnalyzeOptions(no_timestamp=True)).report
    assert NON_UTF8_WARNING in report.warnings


@pytest.mark.parametrize(
    ("label", "name"),
    [
        ("utf8", "Üni".encode()),
        ("x2", rb"\X2\00DC\X0\ni"),
        ("x1", rb"\X\DCni"),
        ("ascii", b"Plain"),
    ],
)
def test_utf8_and_escape_coded_names_give_no_warning(
    step_files: dict[str, Path], tmp_path: Path, label: str, name: bytes
) -> None:
    path = _variant(step_files, tmp_path, name, label)
    assert not has_non_utf8_text(path)
    assert non_utf8_warning(path) is None
    report = analyze_full(path, AnalyzeOptions(no_timestamp=True)).report
    assert not any("UTF-8" in w for w in report.warnings)


def test_the_warning_is_only_a_warning_the_name_is_left_as_read(
    step_files: dict[str, Path], tmp_path: Path
) -> None:
    clean = _variant(step_files, tmp_path, b"Plain", "clean")
    bad = _variant(step_files, tmp_path, "Üni".encode("latin-1"), "bad")
    a = analyze_full(clean, AnalyzeOptions(no_timestamp=True)).report
    b = analyze_full(bad, AnalyzeOptions(no_timestamp=True)).report
    # same shapes, same count; nothing but the warning is added and no name is rewritten to "Üni"
    assert len(a.parts) == len(b.parts)
    assert all("Üni" not in p.name for p in b.parts)
    assert [w for w in b.warnings if w not in a.warnings] == [NON_UTF8_WARNING]


def test_the_command_line_warns_on_stderr(step_files: dict[str, Path], tmp_path: Path) -> None:
    path = _variant(step_files, tmp_path, "Üni".encode("latin-1"), "cli")
    res = CliRunner().invoke(
        app,
        ["export", str(path), "-o", str(tmp_path / "out"), "--no-timestamp", "--no-cache"],
    )
    assert res.exit_code == 0, res.output
    assert "not valid UTF-8" in res.stderr


def test_the_pack_says_so_in_the_read_me(step_files: dict[str, Path], tmp_path: Path) -> None:
    path = _variant(step_files, tmp_path, "Üni".encode("latin-1"), "pack")
    res = CliRunner().invoke(
        app, ["pack", str(path), "-o", str(tmp_path / "out"), "--no-timestamp", "--no-images"]
    )
    assert res.exit_code == 0, res.output
    readme = next((tmp_path / "out").glob("*_context_pack")) / "00_READ_ME_FIRST.md"
    assert "not valid UTF-8" in readme.read_text(encoding="utf-8")
