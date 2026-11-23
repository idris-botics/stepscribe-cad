# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""How a cover goes onto a base: the direction it travels, how far it goes in, the gaps, what holds it.

A **base** is a placed part with an open cavity (its ``inside`` facts, see features/inside.py). A
**cover** is another placed part that lies over that opening: its box overlaps the opening in plan
and it comes down to the rim of the base. Everything is measured on the placed parts, in the assembly
frame, from the vertices of their triangulations:

- ``closes_toward``: the way the cover travels to go on, the opposite of the way the cavity opens;
- ``overlap_depth_mm``: how far the cover reaches below the rim into the cavity (a lip), 0 for a cover
  that only rests on the rim;
- the gap between the lip and the walls of the cavity at the two ends of each plan axis, and the
  smallest of them as ``clearance_mm`` (negative means the lip is in the wall);
- ``skirt_over_outside``: the cover reaches below the rim outside the base (a cap that fits over it).

The fit word comes from the smallest gap only (``rests``, ``interference``, ``close`` under 0.1 mm,
``slip`` under 0.5 mm, ``loose`` above). Whether a cover is held by a snap, friction or glue cannot be
told from the shape; the fastener joints found between the two are listed as ``held_by`` and the mates (groove and rib,
pin and hole) between them as ``mates``; the rest is left unsaid.
"""

from __future__ import annotations

from typing import Literal

import numpy as np

from stepscribe.assembly.tree import InstanceData
from stepscribe.features.cutouts import axis_word
from stepscribe.models.schema import AssemblyInfo, FastenerJoint, Mate, PartJoin, Vec3

LIP_MIN_MM = 0.3  # a cover reaching less than this below the rim is resting on it
PLAN_TOL_MM = 0.05  # a point this far outside the cavity's box still counts as inside it
MIN_PLAN_OVERLAP = 0.5  # of the opening, the share the cover's box must cover
REACH_MM = 2.0  # the cover's lowest point is within this of the rim or below it
CLOSE_MM = 0.1
SLIP_MM = 0.5
MAX_JOINS = 100


def _points(inst: InstanceData) -> np.ndarray | None:
    """All triangle vertices of an instance in the assembly frame."""
    mesh = inst.ap.geom.trimesh
    if mesh is None:
        return None
    v = np.vstack([mesh.v0, mesh.v0 + mesh.e1, mesh.v0 + mesh.e2])
    out: np.ndarray = v @ inst.rotation.T + inst.matrix[:3, 3]
    return out


def fit_word(
    smallest_gap_mm: float | None,
) -> Literal["rests", "loose", "slip", "close", "interference"]:
    """The word for the smallest side gap of a lip (None: nothing goes in, the cover rests)."""
    if smallest_gap_mm is None:
        return "rests"
    if smallest_gap_mm < -PLAN_TOL_MM:
        return "interference"
    if smallest_gap_mm < CLOSE_MM:
        return "close"
    if smallest_gap_mm < SLIP_MM:
        return "slip"
    return "loose"


def _held_by(base: InstanceData, cover: InstanceData, fasteners: list[FastenerJoint]) -> list[str]:
    pair = {base.id, cover.id}
    return [f"fastener joint {j.id}" for j in fasteners if pair <= set(j.instance_ids)]


def _mates_between(base: InstanceData, cover: InstanceData, mates: list[Mate]) -> list[str]:
    pair = {base.id, cover.id}
    return [m.id for m in mates if {m.instance_a, m.instance_b} == pair]


def _one(
    base: InstanceData,
    cover: InstanceData,
    pb: np.ndarray,
    fasteners: list[FastenerJoint],
    mates: list[Mate],
) -> PartJoin | None:
    ins = base.ap.part.inside
    if ins is None:
        return None
    r = base.rotation
    n = r @ np.array([ins.opening_normal.x, ins.opening_normal.y, ins.opening_normal.z])
    la = r @ np.array([ins.length_axis.x, ins.length_axis.y, ins.length_axis.z])
    wa = r @ np.array([ins.width_axis.x, ins.width_axis.y, ins.width_axis.z])
    c = base.to_global_point(np.array([ins.rim_centre.x, ins.rim_centre.y, ins.rim_centre.z]))
    half_l, half_w = ins.inner_length_mm / 2.0, ins.inner_width_mm / 2.0
    d = pb - c
    a, b, h = d @ la, d @ wa, d @ n
    # the cover must lie over the opening: its box covers most of it in plan, and it is on the open side
    over_a = min(float(a.max()), half_l) - max(float(a.min()), -half_l)
    over_b = min(float(b.max()), half_w) - max(float(b.min()), -half_w)
    if over_a <= 0 or over_b <= 0:
        return None
    if over_a * over_b < MIN_PLAN_OVERLAP * (4 * half_l * half_w):
        return None
    if float(h.max()) <= 0.0 or float(h.min()) > REACH_MM:  # c is on the rim of the walls
        return None
    below = h < -LIP_MIN_MM
    in_plan = (np.abs(a) <= half_l + PLAN_TOL_MM) & (np.abs(b) <= half_w + PLAN_TOL_MM)
    lip = below & in_plan
    skirt = below & ~in_plan
    lip_depth = float(-h[lip].min()) if lip.any() else 0.0
    skirt_depth = float(-h[skirt].min()) if skirt.any() else 0.0
    kind = (
        "lip_and_skirt"
        if lip.any() and skirt.any()
        else "lip_in_cavity"
        if lip.any()
        else "skirt_over_outside"
        if skirt.any()
        else "rests_on_rim"
    )
    gaps: tuple[float, float, float, float] | None = None
    if lip.any():
        gaps = tuple(  # type: ignore[assignment]
            0.0 if -PLAN_TOL_MM <= g < 0.0 else g  # touching the wall, to the tolerance of the test
            for g in (
                float(a[lip].min()) + half_l,
                half_l - float(a[lip].max()),
                float(b[lip].min()) + half_w,
                half_w - float(b[lip].max()),
            )
        )
    smallest = min(gaps) if gaps else None
    depth = max(lip_depth, skirt_depth)
    closes = -n
    return PartJoin(
        id="",
        base_instance=base.id,
        cover_instance=cover.id,
        opens_toward=Vec3(
            x=round(float(n[0]), 6) + 0.0,
            y=round(float(n[1]), 6) + 0.0,
            z=round(float(n[2]), 6) + 0.0,
        ),
        closes_toward=axis_word(closes),
        kind=kind,
        overlap_depth_mm=round(depth, 2),
        gap_length_low_mm=round(gaps[0], 2) if gaps else None,
        gap_length_high_mm=round(gaps[1], 2) if gaps else None,
        gap_width_low_mm=round(gaps[2], 2) if gaps else None,
        gap_width_high_mm=round(gaps[3], 2) if gaps else None,
        clearance_mm=round(smallest, 2) if smallest is not None else None,
        fit=fit_word(smallest),
        held_by=_held_by(base, cover, fasteners),
        mates=_mates_between(base, cover, mates),
        evidence=(
            f"the cover's lowest point is {-float(h.min()):.2f} mm below the rim of the walls; "
            f"its box covers {100 * over_a * over_b / (4 * half_l * half_w):.0f} % of the opening"
        ),
    )


def find_joins(
    instances: list[InstanceData], fasteners: list[FastenerJoint], mates: list[Mate]
) -> list[PartJoin]:
    """The joins of covers to bases among the placed parts, in a fixed order."""
    bases = [i for i in instances if i.ap.part.inside is not None]
    if not bases:
        return []
    points: dict[str, np.ndarray | None] = {}

    def pts(inst: InstanceData) -> np.ndarray | None:
        if inst.id not in points:
            points[inst.id] = _points(inst)
        return points[inst.id]

    out: list[PartJoin] = []
    for base in bases:
        pa = pts(base)
        if pa is None:
            continue
        for cover in instances:
            if cover is base or cover.part_id == base.part_id:
                continue
            ci = cover.ap.part.inside
            bi = base.ap.part.inside
            if ci is not None and bi is not None and ci.free_volume_mm3 > bi.free_volume_mm3:
                continue  # the bigger cavity is the base, not this one
            pb = pts(cover)
            if pb is None:
                continue
            found = _one(base, cover, pb, fasteners, mates)
            if found is not None:
                out.append(found)
    out.sort(key=lambda j: (j.base_instance, j.cover_instance))
    out = out[:MAX_JOINS]
    for n, j in enumerate(out, 1):
        j.id = f"JN{n:03d}"
    return out


def _mm(value: float | None) -> str:
    from stepscribe.describe.phrases import fmt

    return "-" if value is None else fmt(value, 2)


def join_sentence(j: PartJoin, parts: dict[str, str] | None = None) -> str:
    """One plain line for a join; *parts* maps an instance ID to its part ID."""
    from stepscribe.describe.phrases import fmt

    def who(instance: str) -> str:
        part = (parts or {}).get(instance)
        return f"{instance} ({part})" if part else instance

    head = (
        f"{j.id}: {who(j.cover_instance)} goes onto {who(j.base_instance)} moving {j.closes_toward}"
    )
    if j.kind == "rests_on_rim":
        body = "and rests on the rim of its opening"
    else:
        what = {
            "lip_in_cavity": "with a part of it reaching into the cavity",
            "skirt_over_outside": "with a part of it reaching down over the outside",
            "lip_and_skirt": "with a part of it reaching into the cavity and a part down over the outside",
        }[j.kind]
        body = f"{what}, {fmt(j.overlap_depth_mm, 1)} mm below the rim"
        if j.clearance_mm is not None:
            body += (
                f"; gaps to the cavity walls {_mm(j.gap_length_low_mm)} and {_mm(j.gap_length_high_mm)} mm "
                f"along its length, {_mm(j.gap_width_low_mm)} and {_mm(j.gap_width_high_mm)} mm across "
                f"(smallest {_mm(j.clearance_mm)} mm: {j.fit} fit)"
            )
    held = (
        f"; held by {', '.join(j.held_by)}"
        if j.held_by
        else "; what holds it (screws, a snap, friction) is not shown by the shape"
    )
    meets = f"; its tabs, grooves or pins with the base are {', '.join(j.mates)}" if j.mates else ""
    return f"{head} {body}{held}{meets}."


def assembly_order(a: AssemblyInfo, part_names: dict[str, str] | None = None) -> list[str]:
    """The order the parts go together, read from the joins only: each base first, then the covers
    that go onto it, with what the measured facts say holds them. Anything the shape cannot say is
    marked as a guess. Empty when the design has no join."""
    if not a.joins:
        return []
    part_of = {i.id: i.part_id for i in a.instances}

    def who(instance: str) -> str:
        name = (part_names or {}).get(part_of.get(instance, ""))
        return f"{instance} ({name})" if name else instance

    covers = {j.cover_instance for j in a.joins}
    roots = sorted({j.base_instance for j in a.joins} - covers)
    if not roots:  # a loop of covers: start from the first base listed
        roots = [a.joins[0].base_instance]
    ordered: list[PartJoin] = []
    seen = set(roots)
    frontier = list(roots)
    while frontier:
        nxt = []
        for base in frontier:
            for j in a.joins:
                if j.base_instance == base and j.id not in {o.id for o in ordered}:
                    ordered.append(j)
                    if j.cover_instance not in seen:
                        seen.add(j.cover_instance)
                        nxt.append(j.cover_instance)
        frontier = nxt
    ordered += [j for j in a.joins if j.id not in {o.id for o in ordered}]
    lines = []
    for r in roots:
        first = next(j for j in a.joins if j.base_instance == r)
        way = axis_word((first.opens_toward.x, first.opens_toward.y, first.opens_toward.z))
        lines.append(f"Start with {who(r)}, the base; its cavity opens toward {way}.")
    for n, j in enumerate(ordered, 1):
        step = f"{'Then' if n > 1 else 'Next'} fit {who(j.cover_instance)} onto {who(j.base_instance)}, moving it {j.closes_toward}"
        if j.kind == "rests_on_rim":
            step += "; it lies on the rim"
        else:
            step += f"; it reaches {j.overlap_depth_mm:.1f} mm below the rim"
            if j.clearance_mm is not None:
                step += f" with {j.clearance_mm:.2f} mm of gap at the tightest ({j.fit} fit)"
        if j.held_by:
            step += f"; {', '.join(j.held_by)} holds it"
        else:
            step += (
                "; no screw was found between them, so a snap or friction is a guess "
                "(the shape does not say)"
            )
        lines.append(step + ".")
    others = sorted(
        i.id
        for i in a.instances
        if i.id not in seen and i.id not in {j.base_instance for j in a.joins}
    )
    if others:
        lines.append(
            f"{len(others)} other part{'s' if len(others) != 1 else ''} "
            f"{'take' if len(others) != 1 else 'takes'} no part in a cover join and "
            f"{'are' if len(others) != 1 else 'is'} not placed in this order: "
            f"{', '.join(others[:12])}{' ...' if len(others) > 12 else ''}."
        )
    return lines
