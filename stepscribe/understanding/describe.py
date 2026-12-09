# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Text for the understanding layer: ``05_understanding.md``, the compact block for the single-file
pack, and the sentences added to part paragraphs."""

from __future__ import annotations

import re
from collections import Counter

from stepscribe.assembly.file_frames import frame_hedge
from stepscribe.describe.phrases import fmt
from stepscribe.models.schema import (
    KinematicModel,
    KinJoint,
    Part,
    Report,
    RigidGroup,
    Understanding,
    WeakSpot,
)
from stepscribe.understanding.answers import answered_in_own_words, own_words_line
from stepscribe.understanding.process import is_complex_guess

MAX_CORE_SPOTS = 8
MAX_CORE_QUESTIONS = 5


def _cell(text: object) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def _joint_range(joint: KinJoint) -> str:
    if joint.kind == "fixed_uncertain":
        return "not applicable (fixed/moving status uncertain)"
    if joint.kind == "cylindrical":
        return "rotation and translation ranges not represented"
    if joint.range_deg_or_mm is None:
        return "unknown (no designer-specified limit)"

    lower, upper = joint.range_deg_or_mm
    unit = "mm" if joint.kind == "prismatic" else "deg"
    value = f"{fmt(lower)} to {fmt(upper)} {unit}"
    if joint.range_source == "designer":
        return f"{value} (designer-specified limit)"
    if joint.range_source == "motion_check":
        return f"{value} (collision-free sweep; not a mechanical limit)"
    return f"{value} (range source unknown)"


def _link_motion(model: KinematicModel, group: RigidGroup) -> str:
    if group.is_ground:
        return "fixed base"
    if group.id in model.floating_groups:
        return "floating; motion relative to base unknown"

    incoming = [joint for joint in model.joints if joint.child_link == group.id]
    if not incoming:
        return "no parent joint listed; motion relative to base unknown"

    relations = []
    for joint in incoming:
        if joint.kind == "fixed_uncertain":
            relations.append(
                f"fixed/moving status uncertain relative to {joint.parent_link} via {joint.id}"
            )
        else:
            relations.append(f"moves relative to {joint.parent_link} via {joint.id}, {joint.kind}")
    return "; ".join(relations)


def _role_text(label: str) -> str:
    return label.replace("_", " ")


# one phrase per process key, for "Likely made by ..." ("purchased" is said another way: see process_line)
PROCESS_PHRASES = {
    "sheet_metal": "sheet metal bending",
    "laser_or_waterjet": "laser or waterjet cutting",
    "cnc_turned": "turning (on a lathe, or cut from bar)",
    "cnc_milled": "CNC milling",
    "injection_molded": "injection moulding",
    "fdm_3d_printed": "FDM 3D printing",
    "sla_or_sls_printed": "SLA or SLS 3D printing",
    "extruded_profile": "extrusion",
}


def process_line(label: str, src: str) -> str:
    """The sentence about how a part is made; a bought part is "bought, not made"."""
    if label == "purchased":
        return f"Likely bought, not made ({src})."
    return f"Likely made by {PROCESS_PHRASES.get(label, _role_text(label))} ({src})."


def from_name_only(role) -> bool:  # type: ignore[no-untyped-def]
    """True when every piece of evidence for a role is the part's name: the role is then said to be from the name."""
    return bool(role.evidence) and all(e.code.startswith("name:") for e in role.evidence)


def _role_label(role) -> str:  # type: ignore[no-untyped-def]
    return _role_text(role.label) + (" (from the name)" if from_name_only(role) else "")


def leading_role(part: Part):  # type: ignore[no-untyped-def]
    """The role a part paragraph states (the first, when known and at least 0.3 sure), else None."""
    u = part.understanding
    if u is not None and u.roles and u.roles[0].label != "unknown" and u.roles[0].confidence >= 0.3:
        return u.roles[0]
    return None


def role_names_tag(role, tag_label: str) -> bool:  # type: ignore[no-untyped-def]
    """True when the role says the same thing as a recognised-part tag: every word of the role label
    is a word of the tag label ("motor" in "NEMA 17 stepper motor")."""
    words = set(re.findall(r"[a-z0-9]+", tag_label.lower()))
    mine = re.findall(r"[a-z0-9]+", _role_text(role.label).lower())
    return bool(mine) and all(w in words for w in mine)


def understanding_sentences(part: Part, skip_role: bool = False) -> list[str]:
    """Role, process, structure, symmetry and mirror-pair sentences for a part paragraph.

    *skip_role*: the role was already said by a tag of the part (see ``part_describer.level1``)."""
    u = part.understanding
    if u is None:
        return []
    out: list[str] = []
    r = leading_role(part)
    if r is not None and not skip_role:
        out.append(f"Likely: {_role_label(r)} ({r.confidence:.2f}).")
    if is_complex_guess(u.process):
        out.append(
            u.process.ranked[0].evidence[0].text[0].upper()
            + u.process.ranked[0].evidence[0].text[1:]
            + "."
        )
    if u.process.ranked and u.process.ranked[0].label != "unknown":
        p = u.process.ranked[0]
        src = "given by the designer" if u.process.source == "user" else f"{p.confidence:.2f}"
        if u.process.source == "user" or p.confidence >= 0.4:
            out.append(process_line(p.label, src))
    if u.structural_features:
        counts = Counter(f.kind for f in u.structural_features)
        out.append(
            "Structure: "
            + ", ".join(
                f"{n} {_role_text(k)}{'s' if n > 1 else ''}" for k, n in sorted(counts.items())
            )
            + "."
        )
    if u.symmetry.mirror_planes or u.symmetry.rotational:
        out.append(u.symmetry.description.capitalize() + ".")
    if u.mirror_of_part_id:
        out.append(f"Mirror image of {u.mirror_of_part_id}.")
    return out


def _spot_row(w: WeakSpot) -> str:
    return (
        f"| {w.id} | {w.severity} | {_cell(w.message)} | {_cell(w.suggestion or '')} | "
        f"{_cell(w.depends_on_assumption or '')} |"
    )


def spots_table(spots: list[WeakSpot], limit: int | None = None) -> list[str]:
    rows = [
        "| ID | Severity | Finding | Suggestion | Depends on |",
        "|---|---|---|---|---|",
    ]
    rows += [_spot_row(w) for w in (spots[:limit] if limit else spots)]
    if limit and len(spots) > limit:
        rows.append(f"| ... | | {len(spots) - limit} more in 05_understanding.md | | |")
    return rows


def answers_section(u: Understanding, level: int = 2) -> list[str]:
    """Designer answers (confirmed, unsure) and conflicts with the geometry."""
    h = "#" * level
    lines: list[str] = []
    confirmed = [a for a in u.answers if a.status == "answered"]
    unsure = [a for a in u.answers if a.status == "not_sure"]
    qtext = {a.question_id: a.question or a.question_id for a in u.answers}
    qtext.update({q.id: q.text for q in u.questions})
    if confirmed:
        lines.append(f"{h} Confirmed by designer")
        for a in confirmed:
            question = qtext.get(a.question_id, a.question_id)
            if answered_in_own_words(a.value):
                lines.append("- " + own_words_line(question, a.value, a.note))
                continue
            note = f" ({a.note})" if a.note else ""
            lines.append(f"- Confirmed by designer: {question} -> {a.value}{note}")
        lines.append("")
    if unsure:
        lines.append(f"{h} Designer unsure")
        for a in unsure:
            lines.append(f"- Designer unsure: {qtext.get(a.question_id, a.question_id)}")
        lines.append("")
    if u.conflicts:
        lines.append(f"{h} Designer vs. geometry conflicts")
        lines += [f"- {c}" for c in u.conflicts]
        lines.append("")
    return lines


def understanding_core(report: Report) -> str:
    """Compact block that leads the single-file pack: summary, kinematics, weak spots, questions."""
    u = report.understanding
    if u is None:
        return ""
    lines = [
        "## Design understanding (rule-based hypotheses; each has evidence in 05_understanding.md)",
        "",
    ]
    # no "Summary" here: the overview of the same pack already prints it (T032)
    lines += ["### Kinematics", u.kinematics.description]
    for j in u.kinematics.joints:
        lines.append(f"- {j.description} (confidence {j.confidence:.2f})")
    for m in u.kinematics.mechanisms:
        lines.append(f"- {m.id} {m.kind.replace('_', ' ')}: {m.description}")
    if u.weak_spots:
        lines += ["", "### Weak spots", *spots_table(u.weak_spots, MAX_CORE_SPOTS)]
    if u.questions:
        lines += ["", "### Open questions for the designer"]
        lines += [f"{q.priority}. {q.text}" for q in u.questions[:MAX_CORE_QUESTIONS]]
    lines += [""] + answers_section(u, level=3)
    return "\n".join(lines).rstrip() + "\n"


def _process_cell(guess, proc) -> str:  # type: ignore[no-untyped-def]
    if proc is None:
        return ""
    if is_complex_guess(guess):
        return "no guess (complex or free-form geometry)"
    return f"{_role_text(proc.label)} ({proc.confidence:.2f})"


def understanding_markdown(report: Report) -> str:
    """The full ``05_understanding.md``."""
    u = report.understanding
    if u is None:
        return "# Understanding\n\nThe understanding layer was not run.\n"
    k = u.kinematics
    names = (
        {i.id: i.path.rsplit("/", 1)[-1] for i in report.assembly.instances}
        if report.assembly
        else {}
    )
    lines = ["# Understanding: how the design works", ""]
    hedge = frame_hedge(report.warnings)
    learned = report.meta.options.get("ml_models") or []
    if learned:
        lines += ["## Learned role models used", ""]
        lines += [f"- `{m['name']}` ({m['distribution']} {m['version']})" for m in learned]
        lines += ["", "Their suggestions are labelled `ml:<name>` in the evidence.", ""]
    lines += [
        "Everything here is a rule-based hypothesis (no model, no network). Statements start with "
        '"Likely:" where they are inferences; each carries a confidence from 0 to 1 and evidence that '
        "refers to part (PRT), placed part (INS), contact (C), joint (J, KJ), link (L) and mechanism (M) IDs.",
        "",
        "## Design summary",
        u.summary,
        "",
        "## Kinematics",
        *([f"_{hedge}_", ""] if hedge else []),
        k.description,
        "",
        "```mermaid",
        k.mermaid,
        "```",
        "",
    ]
    if k.joints:
        lines += [
            "### Joints",
            "",
            "For a revolute, prismatic or cylindrical joint, the child link moves relative to its parent. "
            "Designer-specified ranges are joint limits; collision-check sweeps are estimates, not "
            "mechanical limits.",
            "",
            "| ID | Kind | Parent | Child | Range / limit | Confidence | Driven by | Evidence |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for j in k.joints:
            ev = "; ".join(e.text for e in j.evidence[:2])
            lines.append(
                f"| {j.id} | {j.kind} | {j.parent_link} | {j.child_link} | {_joint_range(j)} | "
                f"{j.confidence:.2f} | {j.driven_by or ''} | {_cell(ev)} |"
            )
        lines.append("")
    if k.mechanisms:
        lines += [
            "### Mechanisms",
            "",
            "| ID | Kind | Ratio | Input | Output joint | Confidence | Description |",
            "|---|---|---|---|---|---|---|",
        ]
        for m in k.mechanisms:
            ratio = f"{fmt(m.ratio, 2)}:1" if m.ratio else ""
            lines.append(
                f"| {m.id} | {m.kind.replace('_', ' ')} | {ratio} | {m.input_instance_id or ''} | "
                f"{m.output_joint_id or ''} | {m.confidence:.2f} | {_cell(m.description)} |"
            )
        lines.append("")
    lines += [
        "### Links (rigid groups)",
        "",
        "Instances within one link are treated as fixed together. The ground link is modeled as the "
        "fixed base; floating links have no joint evidence connecting them to the base.",
        "",
    ]
    for g in k.links:
        members = ", ".join(f"{i} ({names.get(i, i)})" for i in g.instance_ids)
        lines.append(
            f"- {g.id} ({_link_motion(k, g)}): {members}"
            + (f"; mass {fmt(g.mass_g, 0)} g" if g.mass_g else "")
        )
        for e in g.ground_evidence:
            lines.append(f"  - ground evidence: {e.text}")
    if k.floating_groups:
        lines.append(
            f"- Floating (no fastener or joint evidence linking it to ground): {', '.join(k.floating_groups)}"
        )
    lines.append("")
    if u.subassembly_roles:
        lines += ["### Structures", ""]
        for s in u.subassembly_roles:
            for h in s.roles:
                lines.append(
                    f"- {s.subassembly}: likely {_role_text(h.label)} ({h.confidence:.2f}); {h.evidence[0].text if h.evidence else ''}"
                )
        lines.append("")
    lines += [
        "## Part roles and process",
        "",
        "| Part | Name | Likely role | Confidence | Key evidence | Likely process | Structure | Symmetry |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for p in report.parts:
        pu = p.understanding
        if pu is None:
            continue
        r = pu.roles[0] if pu.roles else None
        ev = r.evidence[0].text if r and r.evidence else ""
        proc = pu.process.ranked[0] if pu.process.ranked else None
        counts = Counter(f.kind for f in pu.structural_features)
        struct = ", ".join(f"{n} {kk}" for kk, n in sorted(counts.items()))
        lines.append(
            f"| {p.id} | {_cell(p.name)} | {_role_label(r) if r else ''} | "
            f"{f'{r.confidence:.2f}' if r else ''} | {_cell(ev)} | "
            f"{_process_cell(pu.process, proc)} | {struct} | "
            f"{_cell(pu.symmetry.description)} |"
        )
    lines.append("")
    if u.load_paths:
        lines += ["## Load paths", ""]
        if hedge:
            lines += [f"_{hedge}_", ""]
        lines += [f"- {lp.id}: {lp.description}" for lp in u.load_paths]
        if u.load_path_note:
            lines += ["", u.load_path_note]
        lines.append("")
    lines += ["## Weak spots", ""]
    lines += spots_table(u.weak_spots) if u.weak_spots else ["No rule fired."]
    lines.append("")
    if u.stability:
        lines += ["## Stability", *([f"_{hedge}_"] if hedge else []), u.stability.description, ""]
    if u.questions:
        lines += ["## Questions for the designer", ""]
        for q in u.questions:
            opts = f" Options: {', '.join(o.label for o in q.options)}." if q.options else ""
            lines.append(f"{q.priority}. [{q.id}] {q.text} (why: {q.why}){opts}")
        lines.append("")
    lines += answers_section(u)
    return "\n".join(lines).rstrip() + "\n"
