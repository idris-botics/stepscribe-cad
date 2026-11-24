# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T035: facts that must hold for any model, checked on every kinematic and assembly fixture.

None of these compares a number with a golden file. Each says something that is true of every
report, so a class of bug (a duplicate ID, a reference to nothing, a mass that does not add up,
a result that changes between two runs) cannot come back unseen.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from assembly_fixtures import nested_assembly, two_plates_assembly
from build123d import Pos, Rot

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.models.schema import Report
from stepscribe.pack.robot import build_robot
from stepscribe.pack.urdf import build_urdf
from stepscribe.robot_check.model import parse_urdf
from stepscribe.robot_check.structural import structural_checks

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


@pytest.mark.parametrize("model", MODELS)
def test_instance_paths_and_ids_are_unique(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    report = reports(model)
    ids = [p.id for p in report.parts]
    assert len(ids) == len(set(ids)), "part IDs repeat"
    asm = report.assembly
    if asm is None:
        return
    inst_ids = [i.id for i in asm.instances]
    paths = [i.path for i in asm.instances]
    assert len(inst_ids) == len(set(inst_ids)), "instance IDs repeat"
    assert len(paths) == len(set(paths)), "instance paths repeat"
    for kind, rows in (
        ("contact", asm.contacts),
        ("fastener joint", asm.fastener_joints),
        ("relation", asm.relations),
        ("mate", asm.mates),
        ("join", asm.joins),
    ):
        names = [r.id for r in rows]
        assert len(names) == len(set(names)), f"{kind} IDs repeat"
    for part in report.parts:
        holes = [h.id for h in part.holes]
        assert len(holes) == len(set(holes)), f"hole IDs repeat in {part.id}"


@pytest.mark.parametrize("model", MODELS)
def test_every_reference_resolves(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    report = reports(model)
    asm = report.assembly
    parts = {p.id: p for p in report.parts}
    holes = {(p.id, h.id) for p in report.parts for h in p.holes}
    if asm is None:
        return
    instances = {i.id: i for i in asm.instances}
    for inst in asm.instances:
        assert inst.part_id in parts, f"{inst.id} names part {inst.part_id}"
        if inst.parent_instance_id is not None:
            assert inst.parent_instance_id in instances, f"{inst.id} has a parent that is not there"
    contacts = {c.id for c in asm.contacts}
    for c in asm.contacts:
        assert {c.instance_a, c.instance_b} <= set(instances), c.id
    for j in asm.fastener_joints:
        assert set(j.instance_ids) <= set(instances), j.id
        for instance_id, hole_id in j.hole_refs:  # an instance ID and a hole ID of its part
            part_id = instances[instance_id].part_id
            assert (part_id, hole_id) in holes, f"{j.id} cites hole {instance_id}.{hole_id}"
    for r in asm.relations:
        assert {r.subject, r.object} <= set(instances) | set(parts), r.id
        assert set(r.via) <= contacts | {j.id for j in asm.fastener_joints}, f"{r.id} via {r.via}"
    for m in asm.mates:
        assert {m.instance_a, m.instance_b} <= set(instances), m.id
    for j in asm.joins:
        assert {j.base_instance, j.cover_instance} <= set(instances), j.id
    known = set(instances) | set(parts) | contacts
    spots = report.understanding.weak_spots if report.understanding is not None else []
    for w in spots:
        for ref in w.refs:
            token = re.match(r"^(INS|PRT|C)\d+", ref)
            if token:
                assert token.group(0) in known, f"{w.id} cites {ref}"
    kin = getattr(asm, "kinematics", None)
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
    report = reports(model)
    robot = _robot(report)
    assert robot is not None and robot["joints"]
    asm = report.assembly
    assert asm is not None
    parts = {p.id: p for p in report.parts}
    by_id = {i.id: i for i in asm.instances}
    links = [ln for ln in robot["links"] if ln["mass_g"] is not None]
    assert links, "no link has a mass"
    total_links = sum(ln["mass_g"] for ln in links)
    in_links = {i["id"] for ln in links for i in ln["instances"]}
    total_parts = sum(parts[by_id[i].part_id].mass.mass_g or 0.0 for i in in_links)
    assert total_links == pytest.approx(
        total_parts, abs=1e-5
    )  # link masses are rounded to 6 decimals
    # the mass-weighted centre of the links is the centre of the instances they hold
    com_links = sum(ln["mass_g"] * np.array(ln["com_mm"]) for ln in links) / total_links
    com_inst = np.zeros(3)
    for i in in_links:
        inst, part = by_id[i], parts[by_id[i].part_id]
        rot = np.array(inst.rotation_matrix, dtype=float)
        c = part.mass.centroid
        centre = rot @ np.array([c.x, c.y, c.z]) + np.array(
            [inst.position.x, inst.position.y, inst.position.z]
        )
        com_inst += (part.mass.mass_g or 0.0) * centre
    com_inst /= total_parts
    assert np.allclose(com_links, com_inst, atol=1e-6)


@pytest.mark.parametrize("model", _joint_models())
def test_link_inertia_is_physical(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    robot = _robot(reports(model))
    assert robot is not None
    for ln in robot["links"]:
        if ln["inertia_g_mm2"] is None:
            continue
        eig = np.linalg.eigvalsh(np.array(ln["inertia_g_mm2"], dtype=float))
        assert eig.min() > 0, ln["id"]
        assert eig.max() <= (eig.sum() - eig.max()) * (1 + 1e-9), ln["id"]


@pytest.mark.parametrize("model", _joint_models())
def test_urdf_is_a_tree_and_validates(reports, model: str) -> None:  # type: ignore[no-untyped-def]
    robot = _robot(reports(model))
    assert robot is not None
    urdf = parse_urdf(build_urdf(robot))
    children = [j.child for j in urdf.joints]
    assert len(children) == len(set(children)), "a link has two parents"
    errors = [f for f in structural_checks(urdf, None, robot) if f.severity == "error"]
    assert not errors, [(f.code, f.message) for f in errors]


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
