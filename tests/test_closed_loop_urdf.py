# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T001: a model with a closed loop gets a URDF that is one tree; the joint left out is named."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from typer.testing import CliRunner

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.cli import app
from stepscribe.pack.robot import build_robot
from stepscribe.pack.urdf import build_urdf


@pytest.fixture(scope="module")
def four_bar(step_files):  # type: ignore[no-untyped-def]
    return analyze_full(
        step_files["four_bar_linkage"], AnalyzeOptions(no_timestamp=True, material="alu")
    ).report


def test_each_link_has_one_parent(four_bar) -> None:  # type: ignore[no-untyped-def]
    root = ET.fromstring(build_urdf(build_robot(four_bar)))
    children = [j.find("child").get("link") for j in root.findall("joint")]  # type: ignore[union-attr]
    assert children and len(children) == len(set(children)), children


def test_validate_robot_has_no_structural_error(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "pack",
            str(step_files["four_bar_linkage"]),
            "-o",
            str(tmp_path),
            "--material",
            "alu",
            "--no-timestamp",
            "--no-images",
        ],
    )
    assert res.exit_code == 0, res.output
    urdf = next(tmp_path.glob("*_context_pack")) / "robot.urdf"
    checked = runner.invoke(app, ["validate-robot", str(urdf)])
    assert "S015" not in checked.output, checked.output
    assert "Structural validity: VALID" in checked.output, checked.output


def test_robot_json_names_the_loop_closure(four_bar) -> None:  # type: ignore[no-untyped-def]
    robot = build_robot(four_bar)
    assert robot is not None
    closures = robot["loop_closures"]
    assert closures and all(isinstance(c, str) for c in closures)
    flagged = {j["id"] for j in robot["joints"] if j.get("closes_loop")}
    assert set(closures) == flagged
    movers = [
        j
        for j in four_bar.understanding.kinematics.joints
        if j.kind in ("revolute", "prismatic")  # type: ignore[union-attr]
    ]
    assert len(robot["joints"]) == len(movers)  # robot.json keeps every joint


def test_urdf_header_names_the_joint_left_out(four_bar) -> None:  # type: ignore[no-untyped-def]
    robot = build_robot(four_bar)
    assert robot is not None
    text = build_urdf(robot)
    header = text.split("-->", 1)[0]
    assert "close a loop" in header
    assert all(c in header for c in robot["loop_closures"])
    assert any("close a loop" in w for w in robot["warnings"])


def test_open_chain_is_unchanged(step_files) -> None:  # type: ignore[no-untyped-def]
    report = analyze_full(
        step_files["arm_6_axis"], AnalyzeOptions(no_timestamp=True, material="steel")
    ).report
    robot = build_robot(report)
    assert robot is not None
    assert "loop_closures" not in robot
    assert not any("closes_loop" in j for j in robot["joints"])
    assert "close a loop" not in build_urdf(robot)
