# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Internal consistency checks over a finished result (T036).

Each check reads the loaded report (and ``robot.json`` and the URDF text when a robot was described) and looks for a
contradiction inside it: an ID that repeats, a reference to nothing, link masses that do not add up to the part masses,
an inertia tensor that no body could have, a joint tree with two parents, a confidence outside 0 to 1.

What a pass means is only that no contradiction was found. The checks do not compare the result with the CAD system it
came from. A check that has nothing to look at (no robot, no assembly) is ``not_applicable``, never ``fail``.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np

from stepscribe.models.schema import Report

Status = Literal["pass", "fail", "not_applicable"]
NOTE = (
    "These checks find contradictions inside the result. "
    "They do not show that the result matches your CAD system."
)
MAX_LISTED = 5  # problems named in one detail line


@dataclass(frozen=True)
class CheckResult:
    id: str
    title: str
    status: Status
    detail: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _ok(cid: str, title: str, detail: str) -> CheckResult:
    return CheckResult(cid, title, "pass", detail)


def _na(cid: str, title: str, why: str) -> CheckResult:
    return CheckResult(cid, title, "not_applicable", why)


def _problems(cid: str, title: str, problems: list[str], looked_at: str) -> CheckResult:
    if not problems:
        return _ok(cid, title, f"no contradiction found in {looked_at}")
    shown = "; ".join(problems[:MAX_LISTED])
    more = f" (and {len(problems) - MAX_LISTED} more)" if len(problems) > MAX_LISTED else ""
    return CheckResult(cid, title, "fail", shown + more)


def _repeats(values: list[str]) -> list[str]:
    return sorted(v for v, n in Counter(values).items() if n > 1)


# ---------------------------------------------------------------- identifiers
def unique_part_ids(report: Report) -> CheckResult:
    cid, title = "unique_part_ids", "Part IDs are unique"
    dup = _repeats([p.id for p in report.parts])
    return _problems(
        cid, title, [f"part ID {d} repeats" for d in dup], f"{len(report.parts)} parts"
    )


def unique_instance_ids_and_paths(report: Report) -> CheckResult:
    cid, title = "unique_instance_ids_and_paths", "Instance IDs and paths are unique"
    asm = report.assembly
    if asm is None:
        return _na(cid, title, "no assembly")
    problems = [f"instance ID {d} repeats" for d in _repeats([i.id for i in asm.instances])]
    problems += [f"instance path {d} repeats" for d in _repeats([i.path for i in asm.instances])]
    return _problems(cid, title, problems, f"{len(asm.instances)} instances")


def unique_row_ids(report: Report) -> CheckResult:
    cid, title = "unique_row_ids", "Contact, joint, relation, mate and join IDs are unique"
    asm = report.assembly
    if asm is None:
        return _na(cid, title, "no assembly")
    rows = (
        ("contact", asm.contacts),
        ("fastener joint", asm.fastener_joints),
        ("relation", asm.relations),
        ("mate", asm.mates),
        ("join", asm.joins),
    )
    problems = [f"{kind} ID {d} repeats" for kind, r in rows for d in _repeats([x.id for x in r])]
    return _problems(cid, title, problems, f"{sum(len(r) for _, r in rows)} rows")


def unique_hole_ids(report: Report) -> CheckResult:
    cid, title = "unique_hole_ids", "Hole IDs are unique within each part"
    problems = [
        f"hole ID {d} repeats in {p.id}"
        for p in report.parts
        for d in _repeats([h.id for h in p.holes])
    ]
    return _problems(cid, title, problems, f"{sum(len(p.holes) for p in report.parts)} holes")


# ---------------------------------------------------------------- references
def references_resolve(report: Report) -> CheckResult:
    cid, title = "references_resolve", "Every reference names something that exists"
    asm = report.assembly
    parts = {p.id: p for p in report.parts}
    holes = {(p.id, h.id) for p in report.parts for h in p.holes}
    problems: list[str] = []
    checked = 0
    instances: dict[str, Any] = {}
    contacts: set[str] = set()
    joint_ids: set[str] = set()
    if asm is not None:
        instances = {i.id: i for i in asm.instances}
        contacts = {c.id for c in asm.contacts}
        joint_ids = {j.id for j in asm.fastener_joints}
        for inst in asm.instances:
            checked += 1
            if inst.part_id not in parts:
                problems.append(f"{inst.id} names part {inst.part_id}, which is not there")
            if inst.parent_instance_id is not None and inst.parent_instance_id not in instances:
                problems.append(f"{inst.id} has a parent that is not there")
        for c in asm.contacts:
            checked += 1
            if not {c.instance_a, c.instance_b} <= set(instances):
                problems.append(f"{c.id} names an instance that is not there")
        for j in asm.fastener_joints:
            checked += 1
            if not set(j.instance_ids) <= set(instances):
                problems.append(f"{j.id} names an instance that is not there")
                continue
            for instance_id, hole_id in j.hole_refs:
                if (instances[instance_id].part_id, hole_id) not in holes:
                    problems.append(
                        f"{j.id} names hole {instance_id}.{hole_id}, which is not there"
                    )
        for r in asm.relations:
            checked += 1
            if not {r.subject, r.object} <= set(instances) | set(parts):
                problems.append(f"{r.id} names a subject or object that is not there")
            if not set(r.via) <= contacts | joint_ids:
                problems.append(f"{r.id} cites {r.via}, which is not there")
        for m in asm.mates:
            checked += 1
            if not {m.instance_a, m.instance_b} <= set(instances):
                problems.append(f"{m.id} names an instance that is not there")
        for j2 in asm.joins:
            checked += 1
            if not {j2.base_instance, j2.cover_instance} <= set(instances):
                problems.append(f"{j2.id} names an instance that is not there")
    known = set(instances) | set(parts) | contacts
    spots = report.understanding.weak_spots if report.understanding is not None else []
    for w in spots:
        for ref in w.refs:
            checked += 1
            token = re.match(r"^(INS|PRT|C)\d+", ref)
            if token and token.group(0) not in known:
                problems.append(f"{w.id} cites {ref}, which is not there")
    return _problems(cid, title, problems, f"{checked} references")


# ---------------------------------------------------------------- numbers
def _confidences(node: Any, path: str = "") -> Iterator[tuple[str, float]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if (
                key == "confidence"
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
            ):
                yield path or "report", float(value)
            else:
                yield from _confidences(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _confidences(value, f"{path}[{i}]")


def confidences_in_range(report: Report) -> CheckResult:
    cid, title = "confidences_in_range", "Every confidence is between 0 and 1"
    seen = list(_confidences(report.model_dump()))
    problems = [f"{where} has confidence {v:g}" for where, v in seen if not 0.0 <= v <= 1.0]
    return _problems(cid, title, problems, f"{len(seen)} confidence values")


# ---------------------------------------------------------------- the robot description
def _links_with_mass(robot: dict[str, Any]) -> list[dict[str, Any]]:
    return [ln for ln in robot.get("links", []) if ln.get("mass_g") is not None]


def link_masses_add_up(report: Report, robot: dict[str, Any] | None) -> CheckResult:
    cid, title = "link_masses_add_up", "Link masses add up to the masses of their parts"
    if not robot or not robot.get("joints") or report.assembly is None:
        return _na(cid, title, "no robot description with joints")
    links = _links_with_mass(robot)
    if not links:
        return _na(cid, title, "no link has a mass")
    parts = {p.id: p for p in report.parts}
    by_id = {i.id: i for i in report.assembly.instances}
    in_links = {i["id"] for ln in links for i in ln["instances"]}
    if not in_links <= set(by_id):
        return CheckResult(cid, title, "fail", "a link holds an instance that is not in the report")
    total_links = sum(ln["mass_g"] for ln in links)
    total_parts = sum(parts[by_id[i].part_id].mass.mass_g or 0.0 for i in in_links)
    problems: list[str] = []
    if abs(total_links - total_parts) > 1e-5:  # link masses are rounded to 6 decimals
        problems.append(f"links hold {total_links:.6f} g, their parts {total_parts:.6f} g")
    if total_parts > 0:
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
        if not np.allclose(com_links, com_inst, atol=1e-6):
            dist = float(np.linalg.norm(com_links - com_inst))
            problems.append(
                f"the centre of mass of the links is {dist:.6f} mm from that of the instances"
            )
    return _problems(cid, title, problems, f"{len(links)} links")


def link_inertia_is_physical(robot: dict[str, Any] | None) -> CheckResult:
    cid, title = "link_inertia_is_physical", "Link inertia tensors could belong to a real body"
    if not robot or not robot.get("joints"):
        return _na(cid, title, "no robot description with joints")
    problems: list[str] = []
    n = 0
    for ln in robot.get("links", []):
        if ln.get("inertia_g_mm2") is None:
            continue
        n += 1
        eig = np.linalg.eigvalsh(np.array(ln["inertia_g_mm2"], dtype=float))
        if eig.min() <= 0:
            problems.append(f"{ln['id']} has a principal moment that is not above 0")
        elif eig.max() > (eig.sum() - eig.max()) * (1 + 1e-9):
            problems.append(f"{ln['id']} has a principal moment above the sum of the other two")
    if n == 0:
        return _na(cid, title, "no link has an inertia tensor")
    return _problems(cid, title, problems, f"{n} links")


def urdf_is_a_tree(robot: dict[str, Any] | None, urdf_text: str | None) -> CheckResult:
    cid, title = "urdf_is_a_tree", "The URDF is a tree and has no structural error"
    if not robot or not robot.get("joints"):
        return _na(cid, title, "no robot description with joints")
    from stepscribe.pack.urdf import build_urdf
    from stepscribe.robot_check.model import parse_urdf
    from stepscribe.robot_check.structural import structural_checks

    urdf = parse_urdf(urdf_text if urdf_text is not None else build_urdf(robot))
    problems: list[str] = []
    children = [str(j.child) for j in urdf.joints]
    problems += [f"link {d} has two parents" for d in _repeats(children)]
    problems += [
        f"{f.code}: {f.message}"
        for f in structural_checks(urdf, None, robot)
        if f.severity == "error"
    ]
    return _problems(cid, title, problems, f"{len(urdf.joints)} joints")


# ---------------------------------------------------------------- running them
_REPORT_CHECKS: list[Callable[[Report], CheckResult]] = [
    unique_part_ids,
    unique_instance_ids_and_paths,
    unique_row_ids,
    unique_hole_ids,
    references_resolve,
    confidences_in_range,
]


def check_report(
    report: Report, robot: dict[str, Any] | None = None, urdf_text: str | None = None
) -> list[CheckResult]:
    """Every check, in a fixed order. *robot* and *urdf_text* are used when given."""
    results = [check(report) for check in _REPORT_CHECKS]
    results.append(link_masses_add_up(report, robot))
    results.append(link_inertia_is_physical(robot))
    results.append(urdf_is_a_tree(robot, urdf_text))
    return results


def _first(candidates: list[Path]) -> Path | None:
    return next((c for c in candidates if c.is_file()), None)


def load_result(path: Path) -> tuple[Report, dict[str, Any] | None, str | None]:
    """The report, and the robot description and URDF text when present, of a pack, an export or a ``report.json``.

    Raises ``FileNotFoundError`` when there is no ``report.json`` and ``ValueError`` when it cannot be read.
    """
    path = Path(path)
    report_path = (
        path
        if path.is_file()
        else _first([path / "data" / "report.json", path / "pack" / "data" / "report.json"])
    )
    if report_path is None:
        raise FileNotFoundError(f"no report.json in {path}")
    try:
        report = Report.model_validate(json.loads(report_path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{report_path} cannot be read as a report: {exc}") from exc
    root = report_path.parent.parent if report_path.parent.name == "data" else report_path.parent
    robot_path = _first([root / "robot.json"])
    urdf_path = _first([root / "robot.urdf"])
    robot = None
    if robot_path is not None:
        try:
            robot = json.loads(robot_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"{robot_path} cannot be read: {exc}") from exc
    urdf_text = urdf_path.read_text(encoding="utf-8") if urdf_path is not None else None
    return report, robot, urdf_text


def run_checks(path: str | Path) -> list[CheckResult]:
    """Load the result at *path* (a pack or export folder, or a ``report.json``) and run every check."""
    report, robot, urdf_text = load_result(Path(path))
    return check_report(report, robot, urdf_text)


_MARK = {"pass": "passed", "fail": "FAILED", "not_applicable": "not applicable"}


def checks_block(results: list[CheckResult]) -> str:
    """The "Checks run on this result" section of ``00_READ_ME_FIRST.md`` (D3 wording: internal consistency, no claim of correctness)."""
    n = {s: sum(1 for r in results if r.status == s) for s in _MARK}
    lines = [
        "## Checks run on this result",
        "",
        "These are internal consistency checks, run on this result when the pack was written. "
        + NOTE,
        "",
        f"{n['pass']} passed, {n['fail']} failed, {n['not_applicable']} not applicable. "
        "A pass means no contradiction was found in what the check looked at; it is not a statement that a value is right. "
        "`stepscribe verify` runs the same checks again on a pack.",
        "",
    ]
    lines += [f"- **{r.title}**: {_MARK[r.status]}. {r.detail}" for r in results]
    return "\n".join(lines) + "\n"
