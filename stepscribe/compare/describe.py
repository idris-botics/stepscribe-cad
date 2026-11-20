# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""What changed between two versions of a design, as plain lines (the text of ``stepscribe diff`` and MCP ``diff``).

Built on the matcher of ``compare/match.py``. The sections come in this order: parts added, removed, renamed,
changed (volume, size, holes); instances moved or turned and pairs that start or stop touching; quantities;
fastener joints; weak spots new and gone; total mass. A section longer than ``MAX_LINES`` says "and N more".

IDs are not stable between versions, so a part is cited with the ID of each side whenever the two differ, or
when several parts of one name make the name ambiguous ("Bracket (PRT002 in the old file, PRT003 in the new)").
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np

from stepscribe.compare.match import Match, match_reports
from stepscribe.describe.part_describer import shape_label
from stepscribe.describe.phrases import fmt
from stepscribe.models.schema import Part, Report

NO_DIFFERENCES = "No differences found in parts, positions, quantities or joints."

MAX_LINES = 30  # of one section; then "... and N more"
MAX_HOLE_LINES = 10  # of one part
POSITION_TOL_MM = 0.01
ROTATION_TOL = 1e-6
MASS_TOL = 0.005  # relative; below this the total mass is not said to have changed


def _capped(lines: list[str], limit: int = MAX_LINES) -> list[str]:
    if len(lines) <= limit:
        return lines
    return [*lines[:limit], f"- ... and {len(lines) - limit} more."]


def _count(parts: list[Part]) -> Counter[str]:
    return Counter(p.name for p in parts)


def _cite(name: str, a_id: str | None, b_id: str | None, many: bool = False) -> str:
    """The name, with the ID of each side when they differ or the name is shared."""
    if a_id and b_id and a_id != b_id:
        return f"{name} ({a_id} in the old file, {b_id} in the new)"
    only = a_id or b_id
    return f"{name} ({only})" if many and only else name


# ------------------------------------------------------------------------------ parts
def _hole_positions(part: Part, from_corner: bool) -> list[tuple[Any, np.ndarray]]:
    """Each hole with the position of its axis point: in the part's own frame, or from its box corner."""
    lo = (
        np.array([part.bbox.min.x, part.bbox.min.y, part.bbox.min.z])
        if from_corner
        else np.zeros(3)
    )
    return [
        (h, np.array([h.axis.origin.x, h.axis.origin.y, h.axis.origin.z]) - lo) for h in part.holes
    ]


def _same_box(a: Part, b: Part) -> bool:
    sa, sb = a.bbox.size, b.bbox.size
    return all(abs(x - y) <= POSITION_TOL_MM for x, y in ((sa.x, sb.x), (sa.y, sb.y), (sa.z, sb.z)))


def _has_hole(holes: list[tuple[Any, np.ndarray]], at: np.ndarray, diameter: float) -> bool:
    return any(
        round(h.diameter_mm, 2) == round(diameter, 2)
        and float(np.linalg.norm(p - at)) <= POSITION_TOL_MM
        for h, p in holes
    )


def _hole_changes(a: Part, b: Part, who: str) -> list[str]:
    """Holes that moved, or changed diameter where they are.

    Holes of one diameter are paired by nearest position only when both versions have the same number of them;
    otherwise the pairing would be a guess, and the line about the hole count already says that holes came or went.
    """
    # A part of the same size is compared from its box corner, so a part whose origin moved (a re-export)
    # shows no moved holes; a part that changed size is compared in its own frame, so a hole that stayed
    # put is not called moved because the part grew.
    from_corner = _same_box(a, b)
    ha, hb = _hole_positions(a, from_corner), _hole_positions(b, from_corner)
    lines: list[str] = []
    used_a: set[int] = set()
    used_b: set[int] = set()
    for i, (x, px) in enumerate(ha):  # the same place, another diameter
        if _has_hole(hb, px, x.diameter_mm):
            continue  # this hole is unchanged
        for j, (y, py) in enumerate(hb):
            if j in used_b or float(np.linalg.norm(px - py)) > POSITION_TOL_MM:
                continue
            if round(x.diameter_mm, 2) != round(y.diameter_mm, 2) and not _has_hole(
                ha, py, y.diameter_mm
            ):
                used_a.add(i)
                used_b.add(j)
                lines.append(
                    f"- {who}: hole dia {fmt(x.diameter_mm)} → {fmt(y.diameter_mm)} where it is."
                )
                break
    by_a: dict[float, list[int]] = {}
    by_b: dict[float, list[int]] = {}
    for i, (h, _p) in enumerate(ha):
        if i not in used_a:
            by_a.setdefault(round(h.diameter_mm, 2), []).append(i)
    for j, (h, _p) in enumerate(hb):
        if j not in used_b:
            by_b.setdefault(round(h.diameter_mm, 2), []).append(j)
    for d in sorted(by_a.keys() & by_b.keys()):
        if len(by_a[d]) != len(by_b[d]):
            continue
        pairs = sorted(
            (float(np.linalg.norm(ha[i][1] - hb[j][1])), i, j) for i in by_a[d] for j in by_b[d]
        )
        done_a: set[int] = set()
        done_b: set[int] = set()
        for dist, i, j in pairs:
            if i in done_a or j in done_b:
                continue
            done_a.add(i)
            done_b.add(j)
            if dist > POSITION_TOL_MM:
                lines.append(f"- {who}: hole dia {fmt(d)} moved {fmt(dist, 1)} mm.")
    return _capped(lines, MAX_HOLE_LINES)


def _part_changes(a: Part, b: Part, who: str) -> list[str]:
    out: list[str] = []
    if abs(a.mass.volume_mm3 - b.mass.volume_mm3) > 1e-3 * max(a.mass.volume_mm3, 1.0):
        out.append(
            f"- {who}: volume {fmt(a.mass.volume_mm3, 1)} → {fmt(b.mass.volume_mm3, 1)} mm³."
        )
    sa, sb = a.obb.size_sorted, b.obb.size_sorted
    if any(abs(x - y) > 0.01 for x, y in zip(sa, sb, strict=True)):
        out.append(
            f"- {who}: size {' × '.join(fmt(v) for v in sa)} → {' × '.join(fmt(v) for v in sb)} mm."
        )
    ha = sorted(round(h.diameter_mm, 2) for h in a.holes)
    hb = sorted(round(h.diameter_mm, 2) for h in b.holes)
    if ha != hb:
        out.append(f"- {who}: holes {len(ha)} → {len(hb)} (diameters {ha} → {hb}).")
    out.extend(_hole_changes(a, b, who))
    if not out:
        out.append(f"- {who}: geometry changed (content hash differs).")
    return out


def _part_lines(matches: list[Match], ra: Report, rb: Report) -> list[str]:
    names_a, names_b = _count(ra.parts), _count(rb.parts)
    added: list[str] = []
    removed: list[str] = []
    renamed: list[str] = []
    changed: list[str] = []
    for m in matches:
        if m.kind == "added" and m.b is not None:
            many = f", one of {names_b[m.b.name]} named {m.b.name}" if names_b[m.b.name] > 1 else ""
            added.append(f"- Added part {m.b.name} ({shape_label(m.b.shape_class)}{many}).")
        elif m.kind == "removed" and m.a is not None:
            many = (
                f" (one of {names_a[m.a.name]} named {m.a.name})" if names_a[m.a.name] > 1 else ""
            )
            removed.append(f"- Removed part {m.a.name}{many}.")
        elif m.kind == "renamed" and m.a is not None and m.b is not None:
            renamed.append(
                f"- Part {m.a.name} ({m.a.id} in the old file) is now called {m.b.name} ({m.b.id} in the new)."
            )
        elif m.a is not None and m.b is not None:
            shared = names_a[m.a.name] > 1 or names_b[m.b.name] > 1
            who = _cite(m.b.name, m.a.id, m.b.id, shared)
            if m.kind == "changed":
                changed.extend(_part_changes(m.a, m.b, who))
            elif m.a.content_hash != m.b.content_hash:  # the signature does not see every feature
                changed.append(f"- {who}: geometry changed (content hash differs).")
    return _capped(added) + _capped(removed) + _capped(renamed) + _capped(changed)


# ------------------------------------------------------------------------------ instances
def _pair_instances(
    matches: list[Match], ra: Report, rb: Report
) -> tuple[dict[str, tuple[str, int]], dict[str, tuple[str, int]]]:
    """Key every instance that has a partner: ``(ID of the part in B, rank by position)``, the same on both sides."""
    keys_a: dict[str, tuple[str, int]] = {}
    keys_b: dict[str, tuple[str, int]] = {}
    if ra.assembly is None or rb.assembly is None:
        return keys_a, keys_b

    def by_part(r: Report, part_id: str) -> list[Any]:
        assert r.assembly is not None
        items = [i for i in r.assembly.instances if i.part_id == part_id]
        items.sort(
            key=lambda i: (round(i.position.x, 2), round(i.position.y, 2), round(i.position.z, 2))
        )
        return items

    for m in matches:
        if m.a is None or m.b is None:
            continue
        for k, (x, y) in enumerate(zip(by_part(ra, m.a.id), by_part(rb, m.b.id), strict=False)):
            keys_a[x.id] = (m.b.id, k)
            keys_b[y.id] = (m.b.id, k)
    return keys_a, keys_b


def _touching(r: Report, keys: dict[str, tuple[str, int]]) -> set[frozenset[tuple[str, int]]]:
    """The pairs of instances that touch (a contact other than a near miss)."""
    if r.assembly is None:
        return set()
    return {
        frozenset((keys[c.instance_a], keys[c.instance_b]))
        for c in r.assembly.contacts
        if c.kind != "near_miss" and c.instance_a in keys and c.instance_b in keys
    }


def _predicates(
    r: Report, keys: dict[str, tuple[str, int]]
) -> dict[frozenset[tuple[str, int]], set[str]]:
    out: dict[frozenset[tuple[str, int]], set[str]] = {}
    if r.assembly is None:
        return out
    for rel in r.assembly.relations:
        if rel.subject in keys and rel.object in keys:
            out.setdefault(frozenset((keys[rel.subject], keys[rel.object])), set()).add(
                rel.predicate
            )
    return out


def _instance_lines(matches: list[Match], ra: Report, rb: Report) -> list[str]:
    if ra.assembly is None or rb.assembly is None:
        return []
    keys_a, keys_b = _pair_instances(matches, ra, rb)
    if not keys_a:
        return []
    inst_a = {i.id: i for i in ra.assembly.instances}
    inst_b = {i.id: i for i in rb.assembly.instances}
    part_name = {p.id: p.name for p in rb.parts}
    id_of_a = {k: i for i, k in keys_a.items()}
    id_of_b = {k: i for i, k in keys_b.items()}

    moved: list[str] = []
    for key in sorted(id_of_a.keys() & id_of_b.keys()):
        a, b = inst_a[id_of_a[key]], inst_b[id_of_b[key]]
        shift = float(
            np.linalg.norm(
                [
                    b.position.x - a.position.x,
                    b.position.y - a.position.y,
                    b.position.z - a.position.z,
                ]
            )
        )
        turn = float(np.max(np.abs(np.array(b.rotation_matrix) - np.array(a.rotation_matrix))))
        did = []
        if shift > POSITION_TOL_MM:
            did.append(f"moved {fmt(shift, 1)} mm")
        if turn > ROTATION_TOL:
            did.append("rotated")
        if did:
            name = part_name.get(b.part_id, b.part_id)
            moved.append(f"- {_cite(name, a.id, b.id, True)} " + " and ".join(did) + ".")

    def label(key: tuple[str, int]) -> str:
        return part_name.get(key[0], key[0])

    ta, tb = _touching(ra, keys_a), _touching(rb, keys_b)
    common = id_of_a.keys() & id_of_b.keys()
    touches: list[str] = []
    for pair in sorted(ta | tb, key=sorted):
        if not pair <= common:
            continue
        x, y = sorted(pair)
        if pair in ta and pair not in tb:
            touches.append(f"- {label(x)} no longer touches {label(y)}.")
        elif pair in tb and pair not in ta:
            touches.append(f"- {label(x)} now touches {label(y)}.")
    pa, pb = _predicates(ra, keys_a), _predicates(rb, keys_b)
    for pair in sorted(pa.keys() & pb.keys(), key=sorted):
        if pair <= common and pair in ta and pair in tb and pa[pair] != pb[pair]:
            x, y = sorted(pair)
            before = ", ".join(sorted(p.replace("_", " ") for p in pa[pair]))
            after = ", ".join(sorted(p.replace("_", " ") for p in pb[pair]))
            touches.append(f"- {label(x)} and {label(y)}: {before} → {after}.")
    return _capped(moved) + _capped(touches)


# ------------------------------------------------------------------------------ the rest
def _bom_quantities(r: Report) -> dict[str, int]:
    """Quantity per part name; parts that share a name add up."""
    out: dict[str, int] = {}
    for b in r.assembly.bom if r.assembly else []:
        out[b.name] = out.get(b.name, 0) + b.quantity
    return out


def _quantity_lines(ra: Report, rb: Report) -> list[str]:
    qa, qb = _bom_quantities(ra), _bom_quantities(rb)
    return _capped(
        [
            f"- Quantity of {name} changed from {qa[name]} to {qb[name]}."
            for name in sorted(qa.keys() & qb.keys())
            if qa[name] != qb[name]
        ]
    )


def _joint_lines(ra: Report, rb: Report) -> list[str]:
    ja = len(ra.assembly.fasteners) if ra.assembly else 0
    jb = len(rb.assembly.fasteners) if rb.assembly else 0
    return [f"- Fastener joints changed from {ja} to {jb}."] if ja != jb else []


def _weak_spot_keys(r: Report) -> Counter[tuple[str, str, str]]:
    """``(category, severity, part names)`` of each weak spot, counted."""
    u = r.understanding
    if u is None:
        return Counter()
    part_name = {p.id: p.name for p in r.parts}
    inst_part = {i.id: i.part_id for i in r.assembly.instances} if r.assembly else {}
    out: Counter[tuple[str, str, str]] = Counter()
    for w in u.weak_spots:
        names = set()
        for ref in w.refs:
            head = ref.split("/")[0].split(".")[0]
            pid = head if head in part_name else inst_part.get(head)
            if pid in part_name:
                names.add(part_name[pid])
        out[(w.category, w.severity, ", ".join(sorted(names)))] += 1
    return out


def _weak_spot_lines(ra: Report, rb: Report) -> list[str]:
    ka, kb = _weak_spot_keys(ra), _weak_spot_keys(rb)

    def text(key: tuple[str, str, str]) -> str:
        category, severity, names = key
        where = f" on {names}" if names else ""
        return f"{category.replace('_', ' ')}{where} ({severity})"

    new = [f"- New weak spot: {text(k)}." for k in sorted((kb - ka).elements())]
    gone = [f"- Weak spot gone: {text(k)}." for k in sorted((ka - kb).elements())]
    return _capped(new) + _capped(gone)


def _total_mass(r: Report) -> float | None:
    if r.assembly is not None and r.assembly.total_mass_g is not None:
        return r.assembly.total_mass_g
    masses = [p.mass.mass_g for p in r.parts]
    return sum(m for m in masses if m is not None) if masses and None not in masses else None


def _mass_lines(ra: Report, rb: Report) -> list[str]:
    ma, mb = _total_mass(ra), _total_mass(rb)
    if ma is None or mb is None or abs(ma - mb) <= MASS_TOL * max(abs(ma), abs(mb), 1e-9):
        return []
    return [f"- Total mass {fmt(ma, 1)} → {fmt(mb, 1)} g."]


def describe_changes(ra: Report, rb: Report) -> list[str]:
    """The lines that say what changed from *ra* (old) to *rb* (new); empty when nothing did."""
    matches = match_reports(ra, rb)
    return [
        *_part_lines(matches, ra, rb),
        *_instance_lines(matches, ra, rb),
        *_quantity_lines(ra, rb),
        *_joint_lines(ra, rb),
        *_weak_spot_lines(ra, rb),
        *_mass_lines(ra, rb),
    ]


def describe_text(ra: Report, rb: Report) -> str:
    """The text of the diff: the lines, or one line that says there is no difference."""
    return "\n".join(describe_changes(ra, rb)) or NO_DIFFERENCES
