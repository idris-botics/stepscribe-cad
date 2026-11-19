# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Mass distribution of parts, links and the whole assembly, and the text of its pack section.

Principal moments, principal axes and radii of gyration about the centre of mass, from geometry and
density. A value is given only for a valid closed solid with a known material or density; anything
else says ``not computed: <reason>``. The numbers are estimates and the text says so.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from stepscribe.describe.phrases import fmt
from stepscribe.geometry.density_range import HOLLOW_SENTENCE
from stepscribe.geometry.designer_mass import DENSITY_DERIVED
from stepscribe.geometry.designer_mass import LABEL as DESIGNER_LABEL
from stepscribe.ids import id_key
from stepscribe.models.schema import Instance, Part, Report
from stepscribe.understanding.process import complex_geometry_reason
from stepscribe.understanding.rigid_body import (
    STATIC_LABEL,
    Body,
    G,
    Payload,
    combine,
    principal_inertia,
)

ASSUMPTIONS = [
    "Mass and inertia are estimated from CAD volume and the material or density named for each part; "
    "they are not measured values.",
    "Each part is taken as a solid of uniform density. Hollow, cast, welded or assembled-from-sheet parts, "
    "and models that are simplified outer skins, are not like that; the mass and inertia of such parts "
    "will not match the real part.",
    "A density guessed from a part name is a guess; the line says which parts rest on one.",
    HOLLOW_SENTENCE,
    "Moments are about the centre of mass, in the axes named; radii of gyration are k = sqrt(I / m).",
]


def _vec(v: Any) -> np.ndarray:
    return np.array([v.x, v.y, v.z], dtype=float)


def part_reason(part: Part) -> str | None:
    """Why the part's inertia is not computed, or None when it is."""
    if not part.is_valid_solid or part.topology.solids < 1:
        return "not a valid closed solid"
    if part.mass.mass_g is None or part.mass.inertia_tensor_g_mm2 is None:
        return "material or density unknown"
    return None


def part_body(part: Part) -> Body | str:
    """The part in its own frame: its mass, centroid and the inertia about it; or the reason."""
    reason = part_reason(part)
    if reason:
        return f"not computed: {reason}"
    assert part.mass.mass_g is not None and part.mass.inertia_tensor_g_mm2 is not None
    return Body(
        part.mass.mass_g, _vec(part.mass.centroid), np.array(part.mass.inertia_tensor_g_mm2, float)
    )


def _placed(part: Part, inst: Instance) -> Body | str:
    body = part_body(part)
    if isinstance(body, str):
        return body
    rot = np.array(inst.rotation_matrix, dtype=float)
    return Body(
        body.mass_g,
        rot @ body.com_mm + _vec(inst.position),
        rot @ body.inertia_g_mm2 @ rot.T,
    )


def reliable_body(part: Part, inst: Instance) -> Body | str:
    """As :func:`_placed`, but a part whose geometry is complex or free-form is refused too: its volume,
    and so its mass, is not that of a real solid. Used for loads, where a wrong mass changes the answer."""
    if complex_geometry_reason(part) is not None:
        return (
            "not computed: complex or free-form geometry (its volume is not that of a real solid)"
        )
    return _placed(part, inst)


def _combined(bodies: list[Body | str]) -> Body | str:
    reasons = sorted({b for b in bodies if isinstance(b, str)})
    if reasons or not bodies:
        return reasons[0] if reasons else "not computed: no parts"
    return combine([b for b in bodies if isinstance(b, Body)])


def link_body(report: Report, instance_ids: list[str], reliable: bool = False) -> Body | str:
    """Mass, centre and inertia of the instances of one link, in the file's axes; or a reason."""
    assert report.assembly is not None
    parts = {p.id: p for p in report.parts}
    by_id = {i.id: i for i in report.assembly.instances}
    make = reliable_body if reliable else _placed
    return _combined([make(parts[by_id[i].part_id], by_id[i]) for i in instance_ids])


def assembly_body(report: Report) -> Body | str:
    assert report.assembly is not None
    ids = [i.id for i in report.assembly.instances]
    return link_body(report, ids)


def principal_dict(body: Body | str) -> dict[str, Any]:
    """Moments (ascending), axes (rows) and radii of gyration of a body, or the refusal."""
    if isinstance(body, str):
        return {"status": "not computed", "reason": body.removeprefix("not computed: ")}
    p = principal_inertia(body.inertia_g_mm2, body.mass_g)
    return {
        "status": "computed",
        "mass_g": body.mass_g,
        "com_mm": body.com_mm.tolist(),
        "moments_g_mm2": p.moments_g_mm2.tolist(),
        "axes": p.axes.tolist(),
        "radii_of_gyration_mm": p.radii_mm.tolist(),
    }


def payload_from_context(ctx: dict[str, Any]) -> tuple[Payload | None, str | None]:
    """The designer's ``payload:`` as ``(payload, None)``, ``(None, None)`` when absent, or
    ``(None, why it was ignored)``. ``mass_kg`` > 0; ``offset_mm`` three numbers (file axes) from the
    last joint's axis point, default zero."""
    raw = ctx.get("payload")
    if raw is None:
        return None, None
    if not isinstance(raw, dict):
        return None, "payload ignored: it must be a mapping with mass_kg and offset_mm"
    try:
        mass = float(raw["mass_kg"])
        offset = [float(v) for v in raw.get("offset_mm", [0, 0, 0])]
    except (KeyError, TypeError, ValueError):
        return None, "payload ignored: mass_kg must be a number and offset_mm three numbers"
    if (
        len(offset) != 3
        or not math.isfinite(mass)
        or mass <= 0
        or not all(map(math.isfinite, offset))
    ):
        return None, "payload ignored: mass_kg must be above 0 and offset_mm three finite numbers"
    return Payload(mass, np.array(offset)), None


def step_material_ids(report: Report) -> list[str]:
    """Parts whose mass uses the material the STEP file states: unverified, CAD tools often assign a default
    material to every part."""
    return sorted((p.id for p in report.parts if p.mass.material_source == "step_file"), key=id_key)


def _part_range_field(part: Part) -> dict[str, Any]:
    """``range`` of a computed part whose density is an assumption (a uniform scaling of its density)."""
    from stepscribe.understanding.mass_range import factors

    body, fr = part_body(part), factors(part)
    if isinstance(body, str) or fr is None or part.mass.density_range is None:
        return {}
    p = principal_inertia(body.inertia_g_mm2, body.mass_g)
    return {
        "range": {
            "mass_g": [body.mass_g * fr[0], body.mass_g * fr[1]],
            "moments_g_mm2": [[float(m) * fr[0], float(m) * fr[1]] for m in p.moments_g_mm2],
            "radii_of_gyration_mm": [
                [float(k), float(k)] for k in p.radii_mm
            ],  # k does not depend on density
            "reason": part.mass.density_range.reason,
            "parts": [part.id],
        }
    }


def _body_range_field(report: Report, instance_ids: list[str]) -> dict[str, Any]:
    from stepscribe.understanding.mass_range import body_range

    r = body_range(report, instance_ids)
    return {} if r is None else {"range": r}


def _link_designer_fields(report: Report, instance_ids: list[str]) -> dict[str, Any]:
    used = link_designer_parts(report, instance_ids)
    return {"mass_from_designer_parts": used, "mass_label": DESIGNER_LABEL} if used else {}


def _designer_fields(part: Part) -> dict[str, Any]:
    """The label of a mass the designer gave, or the note that it was not used; empty without one."""
    dm = part.mass.designer_mass
    if dm is None:
        return {}
    if dm.used:
        out: dict[str, Any] = {
            "mass_source": "designer",
            "mass_label": dm.note,
            "mass_given_g": dm.given_g,
        }
        if dm.ratio_note:
            out["mass_ratio_note"] = dm.ratio_note
        if part.mass.material_source == "designer_mass":
            out["density_note"] = DENSITY_DERIVED
        return out
    return {"designer_mass_not_used": dm.note}


def link_designer_parts(report: Report, instance_ids: list[str]) -> list[str]:
    """Ids of the parts, among the instances of one link, whose mass the designer gave and that was used."""
    assert report.assembly is not None
    parts = {p.id: p for p in report.parts}
    by_id = {i.id: i for i in report.assembly.instances}
    ids = {by_id[i].part_id for i in instance_ids}
    return sorted(
        pid for pid in ids if (dm := parts[pid].mass.designer_mass) is not None and dm.used
    )


def mass_distribution(report: Report) -> dict[str, Any]:
    """Principal inertia of every part, of every link (robots) and of the assembly (>= 2 bodies)."""
    parts = [
        {
            "id": p.id,
            "material_source": p.mass.material_source,
            **principal_dict(part_body(p)),
            **_designer_fields(p),
            **_part_range_field(p),
        }
        for p in report.parts
    ]
    out: dict[str, Any] = {
        "label": "estimate from geometry and density; not measured",
        "assumptions": ASSUMPTIONS,
        "units": {"length": "mm", "mass": "g", "inertia": "g*mm^2"},
        "parts": parts,
    }
    asm = report.assembly
    if asm is not None:
        out["assembly"] = {
            **principal_dict(assembly_body(report)),
            **_body_range_field(report, [i.id for i in asm.instances]),
        }
        if report.understanding is not None:
            out["links"] = [
                {
                    "id": g.id,
                    **principal_dict(link_body(report, g.instance_ids)),
                    **_link_designer_fields(report, g.instance_ids),
                    **_body_range_field(report, g.instance_ids),
                }
                for g in report.understanding.kinematics.links
            ]
    from_step = step_material_ids(report)
    if from_step:
        out["material_from_step_file"] = from_step

    given = sorted(
        p.id for p in report.parts if p.mass.designer_mass is not None and p.mass.designer_mass.used
    )
    if given:
        out["mass_from_designer"] = given
    guessed = sorted(
        (p.id for p in report.parts if p.mass.material_source == "name_guess"), key=id_key
    )
    if guessed:
        out["density_guessed_from_name"] = guessed
    return out


def _vec_text(v: list[float], nd: int = 3) -> str:
    return "(" + ", ".join(fmt(x, nd) for x in v) + ")"


def _principal_lines(label: str, d: dict[str, Any]) -> list[str]:
    lines = _moment_lines(label, d)
    if d.get("designer_mass_not_used"):
        lines.append(f"  - {d['designer_mass_not_used']}")
    if d.get("range") and d["status"] == "computed":
        r = d["range"]
        lines.append(
            f"  - {r.get('label', 'low to high')} ({r['reason']}): mass {_span(r['mass_g'])} g; principal moments "
            + ", ".join(_span(m, 1) for m in r["moments_g_mm2"])
            + " g*mm^2; radii of gyration "
            + ", ".join(_span(k, 2) for k in r["radii_of_gyration_mm"])
            + " mm"
        )
    if d.get("density_note"):
        lines.append(f"  - {d['density_note']}")
    if d.get("mass_ratio_note"):
        lines.append(f"  - {d['mass_ratio_note']}")
    if d.get("mass_from_designer_parts"):
        lines.append(
            "  - includes a mass from the designer for: " + ", ".join(d["mass_from_designer_parts"])
        )
    return lines


def _span(pair: list[float], nd: int = 3) -> str:
    """'low to high', or the one value when the two read the same."""
    lo, hi = fmt(pair[0], nd), fmt(pair[1], nd)
    return lo if lo == hi else f"{lo} to {hi}"


def _moment_lines(label: str, d: dict[str, Any]) -> list[str]:
    if d["status"] != "computed":
        return [f"- {label}: not computed: {d['reason']}"]
    mom = d["moments_g_mm2"]
    k = d["radii_of_gyration_mm"]
    lines = [
        f"- {label}: mass {fmt(d['mass_g'])} g"
        + (" (" + DESIGNER_LABEL + ")" if d.get("mass_label") else "")
        + f", centre of mass {_vec_text(d['com_mm'], 1)} mm; "
        f"principal moments {', '.join(fmt(m, 1) for m in mom)} g*mm^2; "
        f"radii of gyration {', '.join(fmt(x, 2) for x in k)} mm"
    ]
    for m, ax in zip(mom, d["axes"], strict=True):
        lines.append(f"  - moment {fmt(m, 1)} about axis {_vec_text(ax)}")
    return lines


def down_label(up_axis: str) -> str:
    """The axis label gravity points along: the opposite of the up axis ('+Z' -> '-Z')."""
    return ("-" if up_axis[0] == "+" else "+") + up_axis[1]


def gravity_note(up_axis: str) -> str:
    """Which way gravity points, as a fact (how the up axis is set is in docs/mass_distribution.md)."""
    return (
        f"Gravity ({fmt(G, 5)} m/s^2) is taken along the file's {down_label(up_axis)} axis "
        f"(up axis used: {up_axis})."
    )


def mass_markdown(
    dist: dict[str, Any], robot: dict[str, Any] | None, payload_note: str | None = None
) -> str:
    """The pack section: principal inertia of the assembly, links and parts, and static joint loads."""
    lines = ["## Mass distribution and static load (estimates)", ""]
    lines += [f"- {a}" for a in ASSUMPTIONS]
    lines.append("")
    if "assembly" in dist:
        lines += _principal_lines("Assembly", dist["assembly"])
    for link in dist.get("links", []):
        lines += _principal_lines(f"Link {link['id']}", link)
    for part in dist["parts"]:
        lines += _principal_lines(f"Part {part['id']}", part)
    if dist.get("material_from_step_file"):
        lines.append(
            "- Material stated in the STEP file, not verified (CAD tools often assign a default material to every part, check it), used for the mass of: "
            + ", ".join(dist["material_from_step_file"])
        )
    if dist.get("density_guessed_from_name"):
        lines.append(
            "- Density assumed from the part name (a guess) for: "
            + ", ".join(dist["density_guessed_from_name"])
        )
    loads = (robot or {}).get("static_holding_loads")
    if loads:
        lines += ["", f"### Joint loads: {STATIC_LABEL}", ""]
        if loads["payload"]:
            p = loads["payload"]
            lines.append(
                f"- Payload (given by the designer): {fmt(p['mass_kg'])} kg at {_vec_text(p['offset_mm'], 1)} mm "
                "from the last joint's axis point, in the file's axes."
            )
        elif payload_note:
            lines.append(f"- {payload_note}")
        else:
            lines.append("- No payload given: the arm's own weight only.")
        lines.append("- " + gravity_note(loads["up_axis"]))
        lines.append(
            "- Sign: each value is what the joint must supply to hold the pose (torque in N*m, force in N "
            "for a prismatic joint), that is minus what gravity applies about the joint's positive axis."
        )
        for j in loads["joints"]:
            if j["value"] is None:
                lines.append(f"- {j['joint']} ({j['type']}): {j['reason']}")
            else:
                lines.append(
                    f"- {j['joint']} ({j['type']}): holding {fmt(j['value'], 3)} {j['unit']} "
                    f"(magnitude {fmt(abs(j['value']), 3)} {j['unit']}); the sign is the direction "
                    "about the joint's positive axis"
                )
                if j.get("value_range"):
                    v = j["value_range"]
                    lines.append(
                        f"  - low to high ({v['reason']}): {_span([v['min'], v['max']])} {j['unit']}"
                    )
    elif payload_note:
        lines += ["", f"- {payload_note}"]
    return "\n".join(lines) + "\n"
