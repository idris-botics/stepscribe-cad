# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T038: ``stepscribe diff OLD NEW`` and the MCP ``diff`` tool say the same thing."""

from __future__ import annotations

from pathlib import Path

import pytest
from assembly_fixtures import Node, write_assembly
from build123d import Box, Cylinder, Location, Pos
from typer.testing import CliRunner

from stepscribe.cli import app
from stepscribe.mcp import tools


def _diff(old: Path, new: Path, *extra: str):  # type: ignore[no-untyped-def]
    return CliRunner().invoke(app, ["diff", str(old), str(new), *extra])


@pytest.fixture(autouse=True)
def fresh_cache(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STEPSCRIBE_CACHE", str(tmp_path_factory.mktemp("cli_diff_cache")))
    tools.clear_cache()


def test_diff_of_a_file_with_itself_says_no_change(step_files) -> None:  # type: ignore[no-untyped-def]
    res = _diff(step_files["diff_v1"], step_files["diff_v1"])
    assert res.exit_code == 0, res.output
    lines = [ln for ln in res.output.splitlines() if ln.strip()]
    assert len(lines) == 1 and lines[0].startswith("No differences found")


def test_diff_names_a_moved_hole(step_files) -> None:  # type: ignore[no-untyped-def]
    res = _diff(step_files["diff_v1"], step_files["diff_v2"])
    assert res.exit_code == 0, res.output
    assert "Plate" in res.output and "moved" in res.output and "30" in res.output


def test_diff_names_a_moved_part(step_files) -> None:  # type: ignore[no-untyped-def]
    res = _diff(step_files["diff_v1"], step_files["diff_v3"])
    assert res.exit_code == 0, res.output
    moved = [ln for ln in res.output.splitlines() if "Motor" in ln and "moved" in ln]
    assert len(moved) == 1 and "200.0 mm" in moved[0] and "INS" in moved[0]


def _versions(tmp_path: Path) -> tuple[Path, Path]:
    plate = Box(60, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6)
    base = {"P": plate}
    old = write_assembly(
        tmp_path / "old.step",
        base,
        Node("Top", children=[Node("P", "P", Location())]),
    )
    new = write_assembly(
        tmp_path / "new.step",
        {**base, "R": Cylinder(8, 20)},
        Node("Top", children=[Node("P", "P", Location()), Node("R", "R", Pos(0, 80, 0))]),
    )
    return old, new


def test_diff_is_antisymmetric(tmp_path: Path) -> None:
    old, new = _versions(tmp_path)
    forward, back = _diff(old, new), _diff(new, old)
    assert forward.exit_code == 0 and back.exit_code == 0
    assert "Added part R" in forward.output and "Removed part R" not in forward.output
    assert "Removed part R" in back.output and "Added part R" not in back.output


def test_mcp_diff_and_cli_diff_agree(step_files) -> None:  # type: ignore[no-untyped-def]
    old, new = step_files["diff_v1"], step_files["diff_v2"]
    cli = _diff(old, new)
    tools.export_pack(str(old))
    tools.export_pack(str(new))
    assert cli.output.strip() == tools.diff(str(old), str(new)).strip()


def test_the_text_can_be_written_to_a_file(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    target = tmp_path / "changes.txt"
    res = _diff(step_files["diff_v1"], step_files["diff_v3"], "--out", str(target))
    assert res.exit_code == 0, res.output
    assert "Motor" in target.read_text(encoding="utf-8")


def test_a_missing_or_unreadable_file_exits_2(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    assert _diff(tmp_path / "nope.step", step_files["diff_v1"]).exit_code == 2
    junk = tmp_path / "junk.step"
    junk.write_text("this is not a STEP file", encoding="utf-8")
    res = _diff(junk, step_files["diff_v1"])
    assert res.exit_code == 2 and "junk.step" in res.output


# ------------------------------------------------------------------------------ audit: a part that grew
def _two_versions(tmp_path: Path, first, second) -> list[str]:  # type: ignore[no-untyped-def]
    from build123d import export_step

    from stepscribe.analysis import AnalyzeOptions
    from stepscribe.api import analyze_full
    from stepscribe.compare.describe import describe_changes

    (tmp_path / "v1").mkdir()
    (tmp_path / "v2").mkdir()
    a, b = tmp_path / "v1" / "plate.step", tmp_path / "v2" / "plate.step"
    export_step(first, str(a))
    export_step(second, str(b))
    opts = AnalyzeOptions(no_timestamp=True, understanding=False)
    return describe_changes(analyze_full(a, opts).report, analyze_full(b, opts).report)


def test_a_hole_that_stayed_put_is_not_moved_when_the_part_grows(tmp_path: Path) -> None:
    lines = _two_versions(
        tmp_path,
        Box(60, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6),
        Box(80, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6),
    )
    assert any("size" in ln for ln in lines)
    assert not any("moved" in ln for ln in lines), lines


def test_a_part_moved_as_a_whole_shows_no_moved_hole(tmp_path: Path) -> None:
    plate = Box(60, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6)
    lines = _two_versions(tmp_path, plate, Pos(100, 0, 0) * plate)
    assert not any("moved" in ln for ln in lines), lines


def test_a_hole_that_moved_in_a_part_that_grew_is_still_seen(tmp_path: Path) -> None:
    lines = _two_versions(
        tmp_path,
        Box(60, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6),
        Box(80, 40, 5) - Pos(10, 0, 0) * Cylinder(2, 6),
    )
    assert any("hole dia 4.0 moved 30.0 mm" in ln for ln in lines), lines


# ------------------------------------------------------------------------------ audit: diff reuses an earlier analysis
def test_diff_uses_a_cached_report_instead_of_analysing(  # type: ignore[no-untyped-def]
    step_files, analyses, monkeypatch: pytest.MonkeyPatch
) -> None:
    import stepscribe.api as api
    from stepscribe import cache

    def refuse(*_a, **_k):  # type: ignore[no-untyped-def]
        raise AssertionError("diff analysed a file that has a cached report")

    reports = {
        str(step_files["diff_v1"]): analyses("diff_v1").report,
        str(step_files["diff_v2"]): analyses("diff_v2").report,
    }
    monkeypatch.setattr(
        cache, "load_report", lambda path, _opts, context=None: reports.get(str(path))
    )
    monkeypatch.setattr(api, "analyze_full", refuse)
    res = _diff(step_files["diff_v1"], step_files["diff_v2"])
    assert res.exit_code == 0, res.output
    assert "hole dia 4.0 moved 30.0 mm" in " ".join(res.output.split())


def test_diff_analyses_a_file_that_has_no_cached_report(
    step_files, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    from stepscribe import cache

    monkeypatch.setattr(cache, "load_report", lambda *_a, **_k: None)
    res = _diff(step_files["diff_v1"], step_files["diff_v3"])
    assert res.exit_code == 0 and "Motor" in res.output
