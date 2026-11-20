# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""robot.json: the kinematic model as data for a robot description (a draft, never a verdict).

Built from the report alone. Lengths are mm, masses g, angles degrees, inertia g*mm^2, all in
the file's frame, with every joint at zero in the pose stored in the file. Nothing here is
measured from the real robot: masses come from CAD volume and an assumed density, and joint
limits are given only when the designer wrote them in design_context.yaml.
"""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np

from stepscribe.assembly.file_frames import frame_hedge
from stepscribe.geometry.designer_mass import LABEL as DESIGNER_LABEL
from stepscribe.models.schema import AxisLabel, KinJoint, Part, Report
from stepscribe.understanding.kinematics import feeder_joint_ids
from stepscribe.understanding.mass_distribution import (
    ASSUMPTIONS,
    down_label,
    gravity_note,
    link_body,
    link_designer_parts,
    principal_dict,
)
from stepscribe.understanding.mass_range import body_range, joint_ranges
from stepscribe.understanding.process import complex_geometry_reason
from stepscribe.understanding.rigid_body import STATIC_LABEL, G, JointSpec, Payload, holding_loads

FORMAT = "stepscribe-robot"
FORMAT_VERSION = "0.1"
PARALLEL = 1e-6


def _vec(v: Any) -> np.ndarray:
    return np.array([v.x, v.y, v.z], dtype=float)


def _round(x: Any, nd: int = 6) -> Any:
    if isinstance(x, (float, np.floating)):
        return round(float(x), nd) + 0.0
    if isinstance(x, np.ndarray):
        return _round(x.tolist(), nd)
    if isinstance(x, dict):
        return {k: _round(v, nd) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_round(v, nd) for v in x]
    return x


def _up(label: AxisLabel) -> np.ndarray:
    v = np.zeros(3)
    v["XYZ".index(label[1])] = 1.0 if label[0] == "+" else -1.0
    return v


def _link_mass(report: Report, ids: list[str]) -> dict[str, Any]:
    """Mass, centre of mass and inertia about it (global axes) of the instances of one link."""
    asm = report.assembly
    assert asm is not None
    parts = {p.id: p for p in report.parts}
    by_id = {i.id: i for i in asm.instances}
    rows: list[tuple[float, np.ndarray, np.ndarray]] = []
    unknown: list[str] = []
    for iid in ids:
        inst = by_id[iid]
        part = parts[inst.part_id]
        m = part.mass.mass_g
        if m is None or part.mass.inertia_tensor_g_mm2 is None:
            unknown.append(part.name)
            continue
        rot = np.array(inst.rotation_matrix, dtype=float)
        centre = rot @ _vec(part.mass.centroid) + _vec(inst.position)
        inertia = rot @ np.array(part.mass.inertia_tensor_g_mm2, dtype=float) @ rot.T
        rows.append((m, centre, inertia))
    out: dict[str, Any] = {"mass_g": None, "com_mm": None, "inertia_g_mm2": None}
    if unknown or not rows:
        out["unknown_mass_of"] = sorted(set(unknown))
        return out
    total = sum(m for m, _, _ in rows)
    com = sum(m * c for m, c, _ in rows) / total
    inertia = np.zeros((3, 3))
    for m, c, i in rows:
        d = c - com
        inertia += i + m * (float(d @ d) * np.eye(3) - np.outer(d, d))
    out.update(mass_g=total, com_mm=com, inertia_g_mm2=inertia)
    return out


def _closest_points(
    p1: np.ndarray, d1: np.ndarray, p2: np.ndarray, d2: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Closest points of two lines; for parallel lines the foot of p1 on the second line."""
    n = np.cross(d1, d2)
    nn = float(n @ n)
    if nn < PARALLEL:
        return p1, p2 + d2 * float((p1 - p2) @ d2)
    r = p2 - p1
    t = float(np.cross(r, d2) @ n) / nn
    s = float(np.cross(r, d1) @ n) / nn
    return p1 + d1 * t, p2 + d2 * s


def effective_axis(j: KinJoint) -> np.ndarray:
    """The unit axis arrow of a joint as the designer's sign convention reads it.

    Positive rotation is counter-clockwise looking along the arrow toward its origin (right-hand
    rule); a joint the designer says turns the other way gets the reversed arrow.
    """
    v = _vec(j.axis.direction)
    v = v / np.linalg.norm(v)
    flipped = (j.kind == "revolute" and j.positive_direction == "cw") or (
        j.kind == "prismatic" and j.positive_direction == "-"
    )
    return -v if flipped else v  # type: ignore[no-any-return]


def _signed_angle(a: np.ndarray, b: np.ndarray, about: np.ndarray) -> float:
    return math.degrees(math.atan2(float(np.cross(a, b) @ about), float(a @ b)))


def joint_frames(
    joints: list[KinJoint], base_link: str, up: np.ndarray
) -> tuple[list[np.ndarray], list[dict[str, Any]]]:
    """Joint origins (on their own axis, at the common perpendicular to the previous axis).

    The first joint keeps its detected axis point. Later joints use the foot of the common
    perpendicular from the previous joint's axis (for parallel axes, the foot of the previous
    origin). Also the DH-style numbers between consecutive axes.
    """
    origins: list[np.ndarray] = []
    rows: list[dict[str, Any]] = []
    parent_of_link: dict[str, int] = {}
    axes = [effective_axis(j) for j in joints]
    for k, j in enumerate(joints):
        raw = _vec(j.axis.origin)
        z = axes[k]
        prev_k = parent_of_link.get(j.parent_link)
        if j.parent_link == base_link or prev_k is None:
            prev_origin, prev_axis = np.zeros(3), up
            foot_prev = prev_origin + prev_axis * float((raw - prev_origin) @ prev_axis)
            q = raw
            p = foot_prev
        else:
            prev_origin, prev_axis = origins[prev_k], axes[prev_k]
            p, q = _closest_points(prev_origin, prev_axis, raw, z)
        a = float(np.linalg.norm(q - p))
        if a > 1e-9:
            x = (q - p) / a
        else:
            cr = np.cross(prev_axis, z)
            x = cr / np.linalg.norm(cr) if float(cr @ cr) > PARALLEL else None  # type: ignore[assignment]
        alpha = 0.0 if x is None else _signed_angle(prev_axis, z, x)
        rows.append(
            {
                "joint_index": k,
                "a_mm": a,
                "alpha_deg": alpha,
                "d_mm": float((p - prev_origin) @ prev_axis),
            }
        )
        origins.append(q)
        parent_of_link[j.child_link] = k
    return origins, rows


def _limits(j: KinJoint) -> dict[str, Any]:
    unit = "mm" if j.kind == "prismatic" else "deg"
    if j.range_deg_or_mm is not None and j.range_source == "designer":
        lo, hi = j.range_deg_or_mm
        return {"lower": lo, "upper": hi, "unit": unit, "source": "design_context.yaml"}
    return {"lower": None, "upper": None, "unit": unit, "source": "unknown"}


def _complex_geometry(part: Part) -> bool:
    """The rule that also withholds a process guess (process_rules.yaml, complex_geometry)."""
    return complex_geometry_reason(part) is not None


def build_robot(report: Report, payload: Payload | None = None) -> dict[str, Any] | None:
    """The robot description as a dict, or None when the model has no revolute or prismatic joint.

    *payload* is the designer's optional mass at the end of the chain, used for the static holding loads."""
    u, asm = report.understanding, report.assembly
    if u is None or asm is None:
        return None
    kin = u.kinematics
    movers = [j for j in kin.joints if j.kind in ("revolute", "prismatic")]
    if not movers:
        return None
    base = next((g.id for g in kin.links if g.is_ground), kin.links[0].id)
    names = {i.id: i.path.rsplit("/", 1)[-1] for i in asm.instances}
    parts = {p.id: p for p in report.parts}
    inst_part = {i.id: i.part_id for i in asm.instances}

    links: list[dict[str, Any]] = []
    complex_bodies: list[str] = []
    for g in kin.links:
        row: dict[str, Any] = {
            "id": g.id,
            "description": g.description,
            "is_base": g.id == base,
            "instances": [{"id": i, "name": names[i]} for i in g.instance_ids],
        }
        row.update(_link_mass(report, g.instance_ids))
        row["mass_is_estimate"] = True
        step_ids = sorted(
            {
                inst_part[i]
                for i in g.instance_ids
                if parts[inst_part[i]].mass.material_source == "step_file"
            }
        )
        if step_ids:  # absent unless a part of the link uses the material the STEP file states
            row["mass_material_from_step_file"] = step_ids
        row["principal_inertia"] = principal_dict(link_body(report, g.instance_ids))
        spread = body_range(report, g.instance_ids)
        if spread is not None:  # absent unless a part of the link has an uncertain density
            row["mass_range"] = {
                "min": spread["mass_g"][0],
                "max": spread["mass_g"][1],
                "reason": spread["reason"],
                **({"label": spread["label"]} if spread.get("approximate") else {}),
            }
            row["principal_inertia"]["range"] = spread
        given = link_designer_parts(report, g.instance_ids)
        if given:  # absent unless the designer gave a mass for one of the link's parts
            row["mass_from_designer_parts"] = given
            row["mass_label"] = DESIGNER_LABEL
        low = sorted(
            {
                parts[inst_part[i]].name
                for i in g.instance_ids
                if _complex_geometry(parts[inst_part[i]])
            }
        )
        if low:
            row["mass_reliability"] = "low: some bodies have complex or free-form geometry"
            complex_bodies += low
        links.append(row)

    origins, dh_rows = joint_frames(movers, base, _up(asm.up_axis))
    # the topology word leaves out the joints that only feed a transmission; so does the "serial chain" flag
    feeders = feeder_joint_ids(kin)
    chain = [j for j in movers if j.id not in feeders]
    if len(chain) != len(
        movers
    ):  # DH numbers between the axes of the mechanism itself, not its drive input
        dh_rows = joint_frames(chain, base, _up(asm.up_axis))[1] if chain else []
    joints: list[dict[str, Any]] = []
    prev_origin_of_link: dict[str, np.ndarray] = {}
    hangs_from_a_joint = {base}  # a joint into a link that already has a parent closes a loop
    for k, j in enumerate(movers):
        o = origins[k]
        parent_o = prev_origin_of_link.get(j.parent_link, np.zeros(3))
        closes_loop = j.child_link in hangs_from_a_joint
        joints.append(
            {
                "id": j.id,
                "type": j.kind,
                "parent": j.parent_link,
                "child": j.child_link,
                "axis": effective_axis(j),
                "axis_flipped": bool(float(effective_axis(j) @ _vec(j.axis.direction)) < 0.0),
                "origin_mm": o,
                "evidence_point_mm": _vec(j.axis.origin),
                "origin_in_parent_mm": o - parent_o,
                "limits": _limits(j),
                "positive_direction": j.positive_direction,
                "driven_by": j.driven_by,
                "declared_by_designer": j.declared_by_designer,
                "confidence": j.confidence,
                "evidence": [e.text for e in j.evidence],
                **({"closes_loop": True} if closes_loop else {}),  # absent for an open chain
            }
        )
        if not closes_loop:  # the first joint into a link is its parent in the tree
            hangs_from_a_joint.add(j.child_link)
            prev_origin_of_link[j.child_link] = o
    loops = [j["id"] for j in joints if j.get("closes_loop")]

    specs = [
        JointSpec(
            j["id"],
            j["type"],
            j["parent"],
            j["child"],
            j["origin_mm"],
            j["axis"],
            j.get("closes_loop", False),
        )
        for j in joints
    ]
    bodies = {g.id: link_body(report, g.instance_ids, reliable=True) for g in kin.links}
    held = holding_loads(specs, bodies, _up(asm.up_axis), payload)
    ranges = joint_ranges(
        report,
        {g.id: g.instance_ids for g in kin.links},
        specs,
        {h.joint: h.value for h in held},
        _up(asm.up_axis),
        payload,
    )
    static_loads: dict[str, Any] = {
        "label": STATIC_LABEL,
        "estimate": "estimate from geometry and density; not measured",
        "assumptions": ASSUMPTIONS,
        "unit_note": "N*m for a revolute joint; for a prismatic joint the value is a force in N",
        "pose": "the pose stored in the file (all joint angles zero)",
        "gravity_m_s2": G,
        "up_axis": asm.up_axis,
        "units": {"revolute": "N*m", "prismatic": "N"},
        "gravity_direction": down_label(asm.up_axis),
        "gravity_note": gravity_note(asm.up_axis),
        "sign": "the value is what the joint must supply to hold the pose: minus the gravity load "
        "along the joint's positive axis",
        "payload": None
        if payload is None
        else {"mass_kg": payload.mass_kg, "offset_mm": payload.offset_mm},
        "joints": [
            {
                "joint": h.joint,
                "type": h.kind,
                "value": h.value,
                "unit": h.unit,
                "reason": h.reason,
                **({"value_range": ranges[h.joint]} if h.joint in ranges else {}),
            }
            for h in held
        ],
    }
    serial = (
        bool(chain)
        and all(chain[i].child_link == chain[i + 1].parent_link for i in range(len(chain) - 1))
        and chain[0].parent_link == base
    )
    warnings = [
        "Masses and inertias are estimates from CAD volume and an assumed density, not measured.",
        "Models of this kind are often hollow or simplified outer skins: link masses and inertias "
        "taken from them are not reliable. Check them against the datasheet before use.",
    ]
    hedge = frame_hedge(report.warnings)
    if hedge:
        warnings.insert(0, hedge)
    n_none = sum(link["mass_g"] is None for link in links)
    if n_none == len(links):
        warnings.insert(
            0,
            "No material is set, so link masses, centres of mass and inertias are unknown: pass "
            "--material or set `material:` in design_context.yaml.",
        )
    elif n_none:
        warnings.insert(
            0,
            f"{n_none} of {len(links)} links have no mass because their parts have no material: pass "
            "--material or set `material:` in design_context.yaml (a part can be given its own under `parts:`).",
        )
    from_step = sorted(
        {pid for link in links for pid in link.get("mass_material_from_step_file", [])}
    )
    if from_step:
        warnings.append(
            "Link masses use the material the STEP file states for these parts, which is not verified "
            "(CAD tools often assign a default material to every part, check it; or set `material:` "
            "in design_context.yaml): " + ", ".join(from_step)
        )

    given_parts = sorted(
        {pid for link in links for pid in link.get("mass_from_designer_parts", [])}
    )
    if given_parts:
        warnings.append(f"{DESIGNER_LABEL.capitalize()}: " + ", ".join(given_parts) + ".")
    for p in report.parts:
        dm = p.mass.designer_mass
        if dm is not None and not dm.used:
            warnings.append(f"{p.id}: {dm.note}")
    if complex_bodies:
        warnings.append(
            "These bodies have complex or free-form geometry, so their volume may not be that of a real "
            "solid and their mass is doubtful: " + ", ".join(sorted(set(complex_bodies)))
        )
    if loops:
        warnings.append(
            f"{len(loops)} joint(s) close a loop and are not in robot.urdf (a URDF is one tree): "
            f"{', '.join(loops)}. Add them in your simulator as a constraint."
        )
    single = [j["id"] for j in joints if not j["declared_by_designer"] and j["confidence"] < 0.6]
    if single:
        warnings.append(
            f"The axis of {', '.join(single)} rests on one reading of the geometry; confirm it."
        )
    if any(j["limits"]["source"] == "unknown" for j in joints):
        warnings.append("Joint limits are unknown unless given in design_context.yaml.")
    data: dict[str, Any] = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "status": "DRAFT: generated from CAD geometry; needs human verification before any use",
        "source": asm.root_name,
        "units": {"length": "mm", "mass": "g", "angle": "deg", "inertia": "g*mm^2"},
        "pose_note": "all joint angles are zero in the pose stored in the file; link frames are "
        "parallel to the file's axes",
        "base_link": base,
        "links": links,
        "joints": joints,
        "static_holding_loads": static_loads,
        "dh_style": {
            "serial_chain": serial,
            "note": "a, alpha and d are measured between consecutive joint axes (the first against "
            "the up axis through the file origin); theta offsets are zero in the file pose and "
            "are not derived",
            "rows": [
                {
                    "joint": chain[r["joint_index"]].id,
                    **{k: v for k, v in r.items() if k != "joint_index"},
                }
                for r in dh_rows
            ]
            if serial
            else [],
        },
        "warnings": warnings,
    }
    if loops:  # absent for an open chain, so the file of every open-chain model is unchanged
        data["loop_closures"] = loops
    return _round(data)  # type: ignore[no-any-return]


def reached_links(robot: dict[str, Any]) -> set[str]:
    """The base link and every link reached from it through joints (a joint counts only when its parent is
    reached: a mechanism that nothing ties to the base is not part of the tree)."""
    reached = {robot["base_link"]}
    grew = True
    while grew:
        grew = False
        for j in robot["joints"]:
            if j.get("closes_loop"):
                continue  # a loop-closing joint is not part of the tree
            if j["parent"] in reached and j["child"] not in reached:
                reached.add(j["child"])
                grew = True
    return reached


def joints_in_tree(robot: dict[str, Any]) -> list[dict[str, Any]]:
    """The joints a URDF can hold: those whose parent link is reached from the base, and that do not close a loop."""
    reached = reached_links(robot)
    return [j for j in robot["joints"] if j["parent"] in reached and not j.get("closes_loop")]


def unconnected_group_ids(robot: dict[str, Any]) -> list[str]:
    """Ids of the rigid groups that no joint connects to the base link: a URDF is one tree, so they cannot be
    placed in it. They stay in robot.json."""
    reached = reached_links(robot)
    return [link["id"] for link in robot["links"] if link["id"] not in reached]


def robot_json(report: Report, payload: Payload | None = None) -> str | None:
    """robot.json text (stable key order, two-space indent), or None for a non-robot."""
    data = build_robot(report, payload)
    if data is None:
        return None
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
