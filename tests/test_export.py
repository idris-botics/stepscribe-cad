# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Portable export: layout, IDs, budgets, caps, determinism, caching."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest

import stepscribe.exporter as exporter
from stepscribe.analysis import AnalyzeOptions
from stepscribe.describe.budget import estimate_tokens
from stepscribe.exporter import ExportResult, export
from stepscribe.exporter_text import retitle, slug, table_of_contents, uniquify_headings

OPTS = AnalyzeOptions(no_timestamp=True)


@pytest.fixture(scope="module")
def plates(step_files: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> ExportResult:
    out = tmp_path_factory.mktemp("export_plates")
    return export(step_files["two_plates_assembly"], out, OPTS)


@pytest.fixture(scope="module")
def arm(step_files: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> ExportResult:
    out = tmp_path_factory.mktemp("export_arm")
    return export(step_files["mini_mobile_manipulator"], out, OPTS, images=False)


def _report(result: ExportResult) -> dict[str, Any]:
    return json.loads((Path(result.folder) / "data" / "report.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_layout(plates: ExportResult) -> None:
    folder = Path(plates.folder)
    name = plates.name
    for rel in (
        f"{name}_FULL.md",
        f"{name}_COMPACT.md",
        f"{name}_SMALL.md",
        "MANIFEST.md",
        "manifest.json",
        "images",
        "chat_bundle",
        "pack/00_READ_ME_FIRST.md",
        "pack/01_overview.md",
        "pack/03_parts",
        "data/report.json",
        "data/report.schema.json",
    ):
        assert (folder / rel).exists(), rel
    assert plates.zip and Path(plates.zip).is_file()
    assert not list(folder.rglob("*review*"))


def test_full_names_every_part_weak_spot_and_question(arm: ExportResult) -> None:
    text = Path(arm.full).read_text(encoding="utf-8")
    report = _report(arm)
    for part in report["parts"]:
        assert re.search(rf"^#+ {part['id']} ", text, re.M), part["id"]
    u = report["understanding"]
    for w in u["weak_spots"]:
        assert w["id"] in text, w["id"]
    for q in u["questions"]:
        assert q["id"] in text, q["id"]
    assert "Reconstruction" in text


def test_headings_are_unique(arm: ExportResult) -> None:
    text = Path(arm.full).read_text(encoding="utf-8")
    anchors: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"^#{1,6} +(.*)$", line)
        if m:
            anchors.append(slug(m.group(1)))
    assert len(anchors) == len(set(anchors))


def test_image_links_resolve_and_are_described(plates: ExportResult) -> None:
    folder = Path(plates.folder)
    text = Path(plates.full).read_text(encoding="utf-8")
    links = re.findall(r"!\[[^\]]*\]\((images/[^)]+)\)", text)
    assert links
    for rel in links:
        assert (folder / rel).is_file(), rel
    assert "Isometric view of the whole assembly" in text
    assert "images/parts/PRT001_axis.png" in text


def test_zip_holds_exactly_the_folder(plates: ExportResult) -> None:
    folder = Path(plates.folder)
    with zipfile.ZipFile(plates.zip) as zf:
        names = sorted(zf.namelist())
    expected = sorted(
        f"{folder.name}/{p.relative_to(folder).as_posix()}"
        for p in folder.rglob("*")
        if p.is_file() and p.name != exporter.STAMP
    )
    assert names == expected


def test_small_stays_inside_its_budget(
    step_files: dict[str, Path], tmp_path: Path, arm: ExportResult
) -> None:
    assert estimate_tokens(Path(arm.small).read_text(encoding="utf-8")) <= 12000
    tight = export(
        step_files["mini_mobile_manipulator"],
        tmp_path,
        OPTS,
        small_budget_tokens=900,
        images=False,
    )
    tokens = estimate_tokens(Path(tight.small).read_text(encoding="utf-8"))
    assert 200 < tokens <= 900 * 1.05
    text = Path(tight.small).read_text(encoding="utf-8")
    assert "## Reconstruction" not in text and "Reconstruction (" not in text


def test_chat_bundle_respects_its_caps(step_files: dict[str, Path], tmp_path: Path) -> None:
    res = export(
        step_files["two_plates_assembly"],
        tmp_path,
        OPTS,
        chat_max_images=2,
        chat_max_mb=0.04,
        make_zip=False,
    )
    bundle = Path(res.folder) / "chat_bundle"
    total = sum(f.stat().st_size for f in bundle.iterdir())
    assert total <= 0.04 * 1_000_000
    assert len([f for f in bundle.iterdir() if f.suffix == ".png"]) <= 2
    assert res.dropped_images
    manifest = Path(res.manifest).read_text(encoding="utf-8")
    assert "Left out of the chat bundle" in manifest
    assert res.zip is None


def test_exported_markdown_is_clean(plates: ExportResult, arm: ExportResult) -> None:
    for result in (plates, arm):
        for md in Path(result.folder).glob("*.md"):
            raw = md.read_bytes()
            assert b"\r" not in raw, md.name
            text = raw.decode("utf-8")
            assert not re.search(
                r"</?[a-zA-Z][^>\n]*>", re.sub(r"```.*?```", "", text, flags=re.S)
            ), md.name


def test_full_is_deterministic_and_golden(plates: ExportResult, golden) -> None:  # type: ignore[no-untyped-def]
    golden("two_plates_assembly_FULL.md", Path(plates.full).read_text(encoding="utf-8"))


def test_second_export_does_no_geometry_work(
    step_files: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = export(step_files["two_plates_assembly"], tmp_path, OPTS, images=False)
    assert not first.cached

    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("geometry work on a cached export")

    monkeypatch.setattr(exporter, "analyze_full", boom)
    again = export(step_files["two_plates_assembly"], tmp_path, OPTS, images=False)
    assert again.cached and again.full == first.full
    assert exporter.cached_export(step_files["two_plates_assembly"], tmp_path, OPTS, images=False)
    # a different budget is a different export
    assert (
        exporter.cached_export(
            step_files["two_plates_assembly"],
            tmp_path,
            OPTS,
            images=False,
            small_budget_tokens=500,
        )
        is None
    )


def test_refuses_to_overwrite_a_foreign_folder(step_files: dict[str, Path], tmp_path: Path) -> None:
    clash = tmp_path / "two_plates_assembly_stepscribe"
    clash.mkdir()
    (clash / "mine.txt").write_text("keep me", encoding="utf-8")
    with pytest.raises(ValueError, match="not a stepscribe export"):
        export(step_files["two_plates_assembly"], tmp_path, OPTS, images=False)
    assert (clash / "mine.txt").exists()


def test_embedded_images_option(step_files: dict[str, Path], tmp_path: Path) -> None:
    res = export(step_files["two_plates_assembly"], tmp_path, OPTS, embed_images=True)
    embedded = Path(res.folder) / "two_plates_assembly_FULL_embedded.md"
    assert "data:image/png;base64," in embedded.read_text(encoding="utf-8")


def test_python_api_is_exposed() -> None:
    import stepscribe

    assert callable(stepscribe.export)


def test_markdown_helpers() -> None:
    md = "# A\n\n## Holes\n\n```\n# not a heading\n```\n\n## Holes\n"
    assert retitle(md, 3, prefix="PRT001").splitlines()[0] == "### A"
    assert "#### PRT001: Holes" in retitle(md, 3, prefix="PRT001")
    assert "# not a heading" in retitle(md, 3, prefix="PRT001")
    assert "## Holes (2)" in uniquify_headings(md)
    assert slug("Part roles & process (2)") == "part-roles--process-2"
    assert "- [Holes](#holes)" in table_of_contents(md)


def test_two_inputs_with_one_stem_get_two_exports(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from typer.testing import CliRunner

    from stepscribe.cli import app

    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "a.step").write_bytes(step_files["cube_10"].read_bytes())
    (folder / "a.stp").write_bytes(step_files["plate_4xM3"].read_bytes())
    out = tmp_path / "out"
    r = CliRunner().invoke(app, ["export", str(folder), "-o", str(out), "--no-images"])
    assert r.exit_code == 0, r.output
    assert sorted(p.name for p in out.glob("*_stepscribe")) == ["a_stepscribe", "a_stp_stepscribe"]
    report = json.loads(
        (out / "a_stp_stepscribe" / "pack" / "data" / "report.json").read_text(encoding="utf-8")
    )
    assert len(report["parts"][0]["holes"]) == 4  # the plate, not the cube


# ------------------------------------------------------------------------------ one export at a time per folder (audit V06)
def test_the_lock_is_released_after_an_export(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    export(step_files["cube_10"], tmp_path, AnalyzeOptions(no_timestamp=True), images=False)
    assert list(tmp_path.glob(".*.lock")) == []


def test_a_second_export_gives_up_with_a_clear_message_when_the_folder_stays_busy(  # type: ignore[no-untyped-def]
    step_files, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exporter, "LOCK_WAIT_S", 0.5)
    (tmp_path / ".cube_10_stepscribe.lock").write_text("1")  # another export holds it
    with pytest.raises(exporter.ExportBusy, match="already writing"):
        export(step_files["cube_10"], tmp_path, AnalyzeOptions(no_timestamp=True), images=False)
    assert (tmp_path / ".cube_10_stepscribe.lock").exists()  # not ours to remove


def test_a_lock_left_by_a_killed_run_is_taken_over(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    import os
    import time

    lock = tmp_path / ".cube_10_stepscribe.lock"
    lock.write_text("1")
    old = time.time() - exporter.LOCK_STALE_S - 60
    os.utime(lock, (old, old))
    result = export(
        step_files["cube_10"], tmp_path, AnalyzeOptions(no_timestamp=True), images=False
    )
    assert Path(result.folder).is_dir() and not lock.exists()


def test_two_exports_at_once_both_succeed_and_leave_no_error_log(
    step_files, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    import subprocess
    import sys

    cmd = [sys.executable, "-m", "stepscribe", "export", str(step_files["cube_10"]), "-o", str(tmp_path / "out"),
           "--no-timestamp", "--no-images", "--no-cache"]  # fmt: skip
    procs = [
        subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8"
        )
        for _ in range(3)
    ]
    outputs = [(p.communicate(timeout=600)[0], p.returncode) for p in procs]
    assert all(code == 0 for _o, code in outputs), outputs
    assert list((tmp_path / "out").glob("stepscribe_error_*.log")) == []
    assert list((tmp_path / "out").glob(".*.lock")) == []
    assert (tmp_path / "out" / "cube_10_stepscribe" / "data" / "report.json").is_file()


# ------------------------------------------------------------------------------ an interrupted export (Phase 3, item 9)
def _interrupt_midway(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ctrl-C while the export is half built: the pack is written, the Markdown files are not all there."""

    def stop(*args: object, **kwargs: object) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(exporter, "compose_small", stop)


def test_an_interrupted_export_leaves_nothing_half_written_and_the_next_run_works(  # type: ignore[no-untyped-def]
    step_files, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opts = AnalyzeOptions(no_timestamp=True)
    with monkeypatch.context() as m:
        _interrupt_midway(m)
        with pytest.raises(KeyboardInterrupt):
            export(step_files["cube_10"], tmp_path, opts, images=False)
    assert [
        p.name for p in tmp_path.iterdir()
    ] == []  # no folder, no zip, no lock, no working folder
    result = export(step_files["cube_10"], tmp_path, opts, images=False)
    assert (Path(result.folder) / "data" / "report.json").is_file()


def test_an_interrupted_export_keeps_the_previous_good_export(  # type: ignore[no-untyped-def]
    step_files, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opts = AnalyzeOptions(no_timestamp=True)
    first = export(step_files["cube_10"], tmp_path, opts, images=False)
    assert first.zip is not None
    before = {p: p.read_bytes() for p in sorted(Path(first.folder).rglob("*")) if p.is_file()}
    zipped = Path(first.zip).read_bytes()
    with monkeypatch.context() as m:
        _interrupt_midway(m)
        with pytest.raises(KeyboardInterrupt):
            export(step_files["cube_10"], tmp_path, opts, images=False, use_cache=False)
    assert {
        p: p.read_bytes() for p in sorted(Path(first.folder).rglob("*")) if p.is_file()
    } == before
    assert Path(first.zip).read_bytes() == zipped
    again = export(step_files["cube_10"], tmp_path, opts, images=False)
    assert again.cached and again.folder == first.folder


def test_the_working_folder_of_a_killed_run_is_cleared_and_paths_point_to_the_final_folder(  # type: ignore[no-untyped-def]
    step_files, tmp_path: Path
) -> None:
    left = exporter.working_folder(tmp_path, "cube_10")
    (left / "cube_10_stepscribe").mkdir(parents=True)
    (left / "cube_10_stepscribe" / "half.md").write_text("half")
    result = export(
        step_files["cube_10"], tmp_path, AnalyzeOptions(no_timestamp=True), images=False
    )
    assert not left.exists()
    final = tmp_path / "cube_10_stepscribe"
    assert Path(result.folder) == final and not (final / "half.md").exists()
    assert result.zip is not None and Path(result.zip) == tmp_path / "cube_10_stepscribe.zip"
    for path in [
        result.full,
        result.compact,
        result.small,
        result.manifest,
        result.manifest_json,
        *result.chat_bundle,
    ]:
        assert Path(path).is_file() and final in Path(path).parents
    assert str(left) not in (final / exporter.STAMP).read_text("utf-8")


def test_a_long_export_keeps_its_lock_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lock is taken over when it is older than LOCK_STALE_S, so a live export must keep its own young."""
    import os
    import time

    monkeypatch.setattr(exporter, "LOCK_BEAT_S", 0.05)
    lock = tmp_path / ".x_stepscribe.lock"
    with exporter._folder_lock(tmp_path, "x"):
        old = time.time() - exporter.LOCK_STALE_S - 60
        os.utime(lock, (old, old))
        deadline = time.monotonic() + 10
        while lock.stat().st_mtime < time.time() - 60 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert lock.stat().st_mtime > time.time() - 60
    assert not lock.exists()


def test_an_export_does_not_remove_a_lock_that_is_no_longer_its_own(tmp_path: Path) -> None:
    lock = tmp_path / ".x_stepscribe.lock"
    with exporter._folder_lock(tmp_path, "x"):
        lock.write_text("another run")
    assert lock.read_text() == "another run"
