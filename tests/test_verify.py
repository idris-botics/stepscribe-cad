# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T036: ``stepscribe verify``: internal consistency checks over a finished result."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from stepscribe.analysis import AnalyzeOptions
from stepscribe.cli import app
from stepscribe.exporter import export
from stepscribe.verify import NOTE, check_report, run_checks
from stepscribe.verify import checks as checks_module

OPTS = AnalyzeOptions(no_timestamp=True)
runner = CliRunner()


@pytest.fixture(scope="module")
def pack(step_files: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    return Path(
        export(step_files["two_plates_assembly"], tmp_path_factory.mktemp("verify"), OPTS).folder
    )


def _broken(pack: Path, tmp_path: Path) -> Path:
    """A copy of the pack's report with one instance citing part PRT999."""
    data = json.loads((pack / "data" / "report.json").read_text(encoding="utf-8"))
    data["assembly"]["instances"][0]["part_id"] = "PRT999"
    out = tmp_path / "broken" / "data"
    out.mkdir(parents=True)
    (out / "report.json").write_text(json.dumps(data), encoding="utf-8")
    return out.parent


def test_verify_passes_on_a_clean_pack(pack: Path) -> None:
    results = run_checks(pack)
    assert all(r.status in ("pass", "not_applicable") for r in results), [
        (r.id, r.detail) for r in results if r.status == "fail"
    ]
    assert sum(r.status == "pass" for r in results) >= 6


def test_verify_finds_a_broken_reference(pack: Path, tmp_path: Path) -> None:
    by_id = {r.id: r for r in run_checks(_broken(pack, tmp_path))}
    assert by_id["references_resolve"].status == "fail"
    assert "PRT999" in by_id["references_resolve"].detail


def test_verify_command_exit_codes(pack: Path, tmp_path: Path) -> None:
    ok = runner.invoke(app, ["verify", str(pack)])
    assert ok.exit_code == 0, ok.output
    assert NOTE in ok.output.splitlines()[-1]
    bad = runner.invoke(app, ["verify", str(_broken(pack, tmp_path))])
    assert bad.exit_code == 1 and "PRT999" in bad.output
    empty = tmp_path / "empty"
    empty.mkdir()
    assert runner.invoke(app, ["verify", str(empty)]).exit_code == 2


def test_verify_writes_its_results_to_a_file(pack: Path, tmp_path: Path) -> None:
    out = tmp_path / "data" / "verification.json"
    assert runner.invoke(app, ["verify", str(pack), "--json", str(out)]).exit_code == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["note"] == NOTE
    assert {c["status"] for c in written["checks"]} <= {"pass", "fail", "not_applicable"}
    assert [c["id"] for c in written["checks"]][:2] == [
        "unique_part_ids",
        "unique_instance_ids_and_paths",
    ]


def test_a_report_json_alone_is_accepted_and_robot_checks_are_not_applicable(pack: Path) -> None:
    results = {r.id: r for r in run_checks(pack / "data" / "report.json")}
    assert results["link_masses_add_up"].status == "not_applicable"
    assert results["urdf_is_a_tree"].status == "not_applicable"


def test_a_broken_inertia_tensor_fails() -> None:
    robot = {
        "joints": [{}],
        "links": [{"id": "L1", "inertia_g_mm2": [[1, 0, 0], [0, 1, 0], [0, 0, 5]]}],
    }
    r = checks_module.link_inertia_is_physical(robot)
    assert r.status == "fail" and "L1" in r.detail


def test_a_confidence_above_one_fails(pack: Path) -> None:
    from stepscribe.verify import load_result

    report, robot, urdf = load_result(pack)
    report.assembly.relations[0].confidence = 1.5  # type: ignore[union-attr]
    by_id = {r.id: r for r in check_report(report, robot, urdf)}
    assert by_id["confidences_in_range"].status == "fail"


def test_the_module_never_says_correct_accurate_verified_or_secure() -> None:
    """D3: the checks find contradictions; the words must not claim more."""
    tree = ast.parse(Path(checks_module.__file__).read_text(encoding="utf-8"))
    text = " ".join(
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    )
    assert not re.search(r"\b(correct|accurate|verified|secure)\w*", text, re.IGNORECASE)
    assert "do not show" in NOTE
