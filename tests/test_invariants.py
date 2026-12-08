# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T035: facts that must hold for any model, checked on every kinematic and assembly fixture.

None of these compares a number with a golden file. Each says something that is true of every
report, so a class of bug (a duplicate ID, a reference to nothing, a mass that does not add up,
a result that changes between two runs) cannot come back unseen.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import pytest
from assembly_fixtures import nested_assembly, two_plates_assembly
from build123d import Pos, Rot

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.models.schema import Report
from stepscribe.pack.robot import build_robot
from stepscribe.pack.urdf import build_urdf
from stepscribe.verify import check_report

MODELS = [
    "four_bar_linkage",
    "arm_6_axis",
    "two_link_arm",
    "mini_mobile_manipulator",
    "wheeled_base",
    "leadscrew_axis",
    "belt_drive_gt2",
    "gear_pair_3to1",
    "nested_assembly",
    "two_plates_assembly",
    "rotated_assembly",
]
OPTIONS = AnalyzeOptions(no_timestamp=True, material="alu")


@pytest.fixture(scope="module")
def reports(step_files: dict[str, Path]):  # type: ignore[no-untyped-def]
    """Each model analysed once for the whole module."""

    @cache
    def get(name: str) -> Report:
        return analyze_full(step_files[name], OPTIONS).report

    return get


def _robot(report: Report) -> dict[str, Any] | None:
    return build_robot(report)


def _with_joints(reports) -> list[str]:  # type: ignore[no-untyped-def]
    return [m for m in MODELS if (_robot(reports(m)) or {}).get("joints")]


# --- identifiers -------------------------------------------------------------------------------


def _failures(report: Report, *ids: str) -> list[str]:
    """What the consistency checks of ``stepscribe verify`` say about *report* for the checks named *ids*."""
    robot = _robot(report)
    urdf = build_urdf(robot) if robot and robot.get("joints") else None
    results = {r.id: r for r in check_report(report, robot, urdf)}
    assert set(ids) <= set(results), ids
    return [f"{i}: {results[i].detail}" for i in ids if results[i].status == "fail"]


@pytest.mark.parametrize("model", MODELS)
def test_instance_paths_and_ids_are_unique(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    ids = ("unique_part_ids", "unique_instance_ids_and_paths", "unique_row_ids", "unique_hole_ids")
    assert not _failures(reports(model), *ids)


@pytest.mark.parametrize("model", MODELS)
def test_every_reference_resolves(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    report = reports(model)
    assert not _failures(report, "references_resolve")
    kin = getattr(report.assembly, "kinematics", None)
    if kin is not None:
        for j in kin.joints:
            assert j.parent_link != j.child_link, j.id


# --- the robot description ---------------------------------------------------------------------


def test_some_models_have_joints(reports) -> None:  # type: ignore[no-untyped-def]
    """The mass tests below are parametrised over these; none of the fixtures may lose its joints."""
    with_joints = _with_joints(reports)
    for name in ("four_bar_linkage", "arm_6_axis", "two_link_arm"):
        assert name in with_joints


def _joint_models() -> list[str]:
    return ["four_bar_linkage", "arm_6_axis", "two_link_arm", "mini_mobile_manipulator"]


@pytest.mark.parametrize("model", _joint_models())
def test_link_masses_add_up(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    assert _robot(reports(model)) is not None
    assert not _failures(reports(model), "link_masses_add_up")


@pytest.mark.parametrize("model", _joint_models())
def test_link_inertia_is_physical(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    assert not _failures(reports(model), "link_inertia_is_physical")


@pytest.mark.parametrize("model", _joint_models())
def test_urdf_is_a_tree_and_validates(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    assert not _failures(reports(model), "urdf_is_a_tree")


@pytest.mark.parametrize("model", MODELS)
def test_confidences_are_between_zero_and_one(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    assert not _failures(reports(model), "confidences_in_range")


# --- repeatability -----------------------------------------------------------------------------


@pytest.mark.parametrize("model", ["two_link_arm", "nested_assembly", "two_plates_assembly"])
def test_analysis_is_repeatable(step_files: dict[str, Path], reports, model: str) -> None:  # type: ignore[no-untyped-def]
    first = reports(model).model_dump_json()
    second = analyze_full(step_files[model], OPTIONS).report.model_dump_json()
    assert first == second


# --- a rigid motion of the whole assembly changes no measurement -------------------------------

_MOTION = Rot(20, 35, 50) * Pos(120, -45, 70)  # one fixed rotation and offset


def _summary(report: Report) -> dict[str, Any]:
    """The measurements that do not depend on where the assembly sits, sorted so order is moot."""
    asm = report.assembly
    assert asm is not None
    parts = {p.id: p for p in report.parts}
    robot = build_robot(report)
    return {
        "volumes": sorted(round(p.mass.volume_mm3, 3) for p in report.parts),
        "holes": sorted(
            (p.name, round(h.diameter_mm, 3), h.is_through) for p in report.parts for h in p.holes
        ),
        "contacts": sorted(
            (parts[{i.id: i for i in asm.instances}[c.instance_a].part_id].name, c.kind)
            for c in asm.contacts
        ),
        "joints": sorted(j["type"] for j in (robot or {}).get("joints", [])),
        "link_masses": sorted(
            round(ln["mass_g"], 4) for ln in (robot or {}).get("links", []) if ln["mass_g"]
        ),
    }


@pytest.mark.parametrize("fixture", [two_plates_assembly, nested_assembly])
def test_rigid_motion_does_not_change_the_measurements(  # type: ignore[no-untyped-def]
    step_files: dict[str, Path], reports, tmp_path: Path, fixture
) -> None:
    name = fixture.__name__
    moved = fixture(tmp_path, place=_MOTION)
    after = analyze_full(moved, OPTIONS).report
    before = reports(name)
    assert _summary(after) == _summary(before)
    assert [c.kind for c in after.assembly.contacts].count("planar_face") == [  # type: ignore[union-attr]
        c.kind
        for c in before.assembly.contacts  # type: ignore[union-attr]
    ].count("planar_face")
