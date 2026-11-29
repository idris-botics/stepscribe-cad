# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Parts that are inside the design but not in the STEP file (``components:`` in design_context.yaml).

    components:
      - name: main board              # required; other components refer to it by this name
        kind: board                   # board, connector, switch, button, display, battery, motor, servo, sensor or other
        inside: PRT001                # the part that holds it (ID or name); default: the part with the largest recess
        size_mm: [40.0, 22.0, 1.6]    # width, length, thickness
        z_bottom_mm: 3.0              # underside above the floor of the recess
        position_mm: [10.0, 8.0]      # x, y of the lower corner, in the model frame (mm, as report.json)
        rotation_deg: 0               # turn of the box about Z (optional); size_mm is otherwise along X and Y
        mass_g: 12.0                  # optional; printed, and not yet used in any load or mass
        tallest_part_mm: 4.5          # the tallest thing on the board, above its top face
      - name: slide switch
        kind: switch
        mounted_on: main board        # heights are then measured from the top face of that board
        lever: {height_mm: 6.5, direction: "+x", travel_mm: 3.0}
      - name: usb connector
        kind: connector
        opening: {size_mm: [9.0, 3.2], face: "-y", centre_mm: [20.0, 9.0]}   # centre: the two axes along the face
      - name: button
        kind: button
        position_mm: [30.0, 15.0]
        height_mm: 5.0

Frame: every position and height is in the model frame, in mm, the same as report.json. Sizes are along the
model axes unless ``rotation_deg`` (about Z) is given. With ``inside:`` set, heights are measured from the floor
of that part's recess; without it, from the floor of the largest recess. ``unsure: true``, or a value left null,
is printed as "not checked: value not given" and that check is skipped.

Every value is optional and every number is the designer's: it is printed as "Stated by the designer" and
nothing is built in. The checks use only these numbers and the measured recesses and cut-outs of the
parts. A value that is not usable is reported and not used; an entry that is not a mapping is refused.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from stepscribe.describe.phrases import fmt
from stepscribe.ids import id_key
from stepscribe.models.schema import Cutout, Part, Report

KINDS = (
    "board",
    "connector",
    "switch",
    "button",
    "display",
    "battery",
    "motor",
    "servo",
    "sensor",
    "other",
)
DIRECTIONS = ("+x", "-x", "+y", "-y", "+z", "-z")
KNOWN_KEYS = {
    "name",
    "kind",
    "inside",
    "mounted_on",
    "size_mm",
    "z_bottom_mm",
    "position_mm",
    "tallest_part_mm",
    "height_mm",
    "lever",
    "opening",
    "note",
    "mass_g",
    "rotation_deg",
    "unsure",
}
LEVER_KEYS = {"height_mm", "direction", "travel_mm"}
OPENING_KEYS = {"size_mm", "face", "centre_mm"}
MAX_TEXT = 300  # a longer text is reported and not used
MAX_COMPONENTS = 200  # more entries than this are reported and not used
MAX_MM = 100_000.0  # a size, height or coordinate beyond this (100 m) is reported and not used
MAX_MASS_G = 1_000_000.0
CHECK_NOTE = "stated and measured sizes, tolerances not considered"
FRAME_LINE = (
    "Frame: every position and height is in the model frame, in mm, the same as report.json; sizes are along "
    "the model axes unless a rotation about Z is given. With `inside:` set, heights are measured from the floor "
    "of that part's recess, otherwise from the floor of the largest recess."
)
OPENING_TOL_MM = 2.0  # a stated opening finds a cut-out this close on each axis
SIZE_TOL_MM = 0.1  # a cut-out this much smaller than the stated opening is reported
FIT_TOL_MM = 0.05
STATED = "Stated by the designer"


@dataclass
class Lever:
    height_mm: float | None = None
    direction: str | None = None
    travel_mm: float | None = None


@dataclass
class Opening:
    size_mm: tuple[float, float] | None = None
    face: str | None = None
    centre_mm: tuple[float, float] | None = None


@dataclass
class Component:
    name: str
    kind: str = "other"
    inside: str | None = None
    mounted_on: str | None = None
    size_mm: tuple[float, float, float] | None = None
    z_bottom_mm: float | None = None
    position_mm: tuple[float, float] | None = None
    tallest_part_mm: float | None = None
    height_mm: float | None = None
    lever: Lever | None = None
    opening: Opening | None = None
    note: str | None = None
    mass_g: float | None = None
    rotation_deg: float | None = None
    unsure: bool = False
    not_given: list[str] = field(
        default_factory=list
    )  # keys the designer left null: value not given


@dataclass
class Components:
    items: list[Component] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # what was not usable, one plain line each

    def __bool__(self) -> bool:
        return bool(self.items or self.problems)


def _fail(message: str) -> ValueError:
    return ValueError(f"design_context.yaml, {message}")


def _number(
    value: Any,
    where: str,
    problems: list[str],
    *,
    positive: bool = False,
    coordinate: bool = False,
    limit: float = MAX_MM,
) -> float | None:
    """A finite number in mm; a bad one is reported and gives None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        problems.append(f"components: {where} must be a number (mm), not {value!r}; not used")
        return None
    v = float(value)
    if v != v or v in (float("inf"), float("-inf")):
        problems.append(f"components: {where} must be a finite number; not used")
        return None
    if abs(v) > limit:
        problems.append(f"components: {where} is beyond the limit of {num(limit)}; not used")
        return None
    if not coordinate and (v <= 0 if positive else v < 0):
        problems.append(
            f"components: {where} is {num(v)}, which is "
            f"{'negative' if v < 0 else 'not above zero'}; not used"
        )
        return None
    return v


def _numbers(
    value: Any,
    count: int,
    where: str,
    problems: list[str],
    *,
    positive: bool = False,
    coordinate: bool = False,
) -> tuple[float, ...] | None:
    if not isinstance(value, (list, tuple)) or len(value) != count:
        problems.append(f"components: {where} must be {count} numbers like [1.0, 2.0]; not used")
        return None
    out = [
        _number(v, f"{where}[{i}]", problems, positive=positive, coordinate=coordinate)
        for i, v in enumerate(value)
    ]
    return None if any(v is None for v in out) else tuple(v for v in out if v is not None)


def _text(value: Any, where: str, problems: list[str]) -> str | None:
    if value is None or isinstance(value, (dict, list, tuple)):
        problems.append(f"components: {where} must be text; not used")
        return None
    text = " ".join(str(value).split())
    if not text:
        problems.append(f"components: {where} is empty; not used")
        return None
    if len(text) > MAX_TEXT:
        problems.append(f"components: {where} is longer than {MAX_TEXT} characters; not used")
        return None
    return text


def _direction(value: Any, where: str, problems: list[str]) -> str | None:
    text = str(value).strip().lower() if value is not None else ""
    if text in DIRECTIONS:
        return text
    problems.append(
        f"components: {where} {value!r} is not one of {', '.join(DIRECTIONS)}; not used"
    )
    return None


def _unknown(block: dict[Any, Any], allowed: set[str], where: str, problems: list[str]) -> None:
    for key in block:
        if key is True or key is False:  # YAML 1.1 reads a bare on: or off: as true or false
            problems.append(
                f"components: {where} has the key {str(key).lower()}, which YAML makes of on:/off:; "
                "write mounted_on: to say which board a part sits on; not used"
            )
        elif str(key) not in allowed:
            problems.append(f"components: {where} has an unknown key '{key}'; not used")


def parse_components(ctx: dict[str, Any] | None) -> Components:
    """The ``components:`` section. An entry that is not a mapping is refused (``ValueError``); a value
    that cannot be used is reported in ``problems`` and left out."""
    raw = (ctx or {}).get("components")
    out = Components()
    if not raw:
        return out
    if not isinstance(raw, (list, tuple)):
        raise _fail("components: must be a list of components")
    seen: set[str] = set()
    if len(raw) > MAX_COMPONENTS:
        out.problems.append(
            f"components: {len(raw)} entries; only the first {MAX_COMPONENTS} are used"
        )
        raw = list(raw)[:MAX_COMPONENTS]
    for i, row in enumerate(raw, 1):
        if not isinstance(row, dict):
            raise _fail(f"components {i} must be a mapping with a name, like name: main board")
        probs = out.problems
        name = _text(row.get("name"), f"{i}: name", probs) if "name" in row else None
        if name is None:
            if "name" not in row:
                probs.append(f"components: entry {i} has no name; not used")
            continue
        where = f"'{name}'"
        if name.lower() in seen:
            probs.append(f"components: the name {where} is used twice; the second one is not used")
            continue
        seen.add(name.lower())
        _unknown(row, KNOWN_KEYS, where, probs)
        comp = Component(name=name)
        if row.get("kind") is not None:
            kind = str(row["kind"]).strip().lower()
            if kind in KINDS:
                comp.kind = kind
            else:
                probs.append(
                    f"components: {where} kind '{row['kind']}' is not one of {', '.join(KINDS)}; shown as other"
                )
        for key in ("inside", "mounted_on", "note"):
            if row.get(key) is not None:
                setattr(comp, key, _text(row[key], f"{where} {key}", probs))
        if row.get("size_mm") is not None:
            got = _numbers(row["size_mm"], 3, f"{where} size_mm", probs, positive=True)
            comp.size_mm = got  # type: ignore[assignment]
        if row.get("position_mm") is not None:
            got = _numbers(row["position_mm"], 2, f"{where} position_mm", probs, coordinate=True)
            comp.position_mm = got  # type: ignore[assignment]
        for key in ("z_bottom_mm", "tallest_part_mm", "height_mm"):
            if row.get(key) is not None:
                setattr(comp, key, _number(row[key], f"{where} {key}", probs))
        for key in ("mass_g", "rotation_deg"):
            if row.get(key) is not None:
                setattr(
                    comp,
                    key,
                    _number(
                        row[key],
                        f"{where} {key}",
                        probs,
                        positive=key == "mass_g",
                        coordinate=key == "rotation_deg",
                        limit=MAX_MASS_G if key == "mass_g" else 360.0,
                    ),
                )
        if row.get("unsure") is not None:
            if isinstance(row["unsure"], bool):
                comp.unsure = row["unsure"]
            else:
                probs.append(f"components: {where} unsure must be true or false; not used")
        comp.not_given = [
            k
            for k in sorted(k for k in row if isinstance(k, str))
            if k in KNOWN_KEYS and row[k] is None
        ]
        lever = row.get("lever")
        if lever is not None:
            if not isinstance(lever, dict):
                probs.append(f"components: {where} lever must be a mapping; not used")
            else:
                _unknown(lever, LEVER_KEYS, f"{where} lever", probs)
                comp.not_given += [
                    f"lever {k}" for k in sorted(LEVER_KEYS) if k in lever and lever[k] is None
                ]
                comp.lever = Lever(
                    _number(lever["height_mm"], f"{where} lever height_mm", probs)
                    if lever.get("height_mm") is not None
                    else None,
                    _direction(lever["direction"], f"{where} lever direction", probs)
                    if lever.get("direction") is not None
                    else None,
                    _number(lever["travel_mm"], f"{where} lever travel_mm", probs)
                    if lever.get("travel_mm") is not None
                    else None,
                )
        opening = row.get("opening")
        if opening is not None:
            if not isinstance(opening, dict):
                probs.append(f"components: {where} opening must be a mapping; not used")
            else:
                _unknown(opening, OPENING_KEYS, f"{where} opening", probs)
                comp.not_given += [
                    f"opening {k}"
                    for k in sorted(OPENING_KEYS)
                    if k in opening and opening[k] is None
                ]
                op = Opening()
                if opening.get("size_mm") is not None:
                    op.size_mm = _numbers(  # type: ignore[assignment]
                        opening["size_mm"], 2, f"{where} opening size_mm", probs, positive=True
                    )
                if opening.get("face") is not None:
                    op.face = _direction(opening["face"], f"{where} opening face", probs)
                if opening.get("centre_mm") is not None:
                    op.centre_mm = _numbers(  # type: ignore[assignment]
                        opening["centre_mm"],
                        2,
                        f"{where} opening centre_mm",
                        probs,
                        coordinate=True,
                    )
                comp.opening = op
        out.items.append(comp)
    return out


# ------------------------------------------------------------------------------ the recess
@dataclass(frozen=True)
class Recess:
    part: Part
    cutout: Cutout
    sides: tuple[float, float]  # the smaller, then the larger side of the narrowest level, mm
    depth_mm: float


def _recess_of(part: Part) -> Recess | None:
    best: tuple[float, Recess] | None = None
    for c in part.cutouts:
        if c.kind not in ("recess", "stepped") or c.total_depth_mm is None:
            continue
        low = min(c.levels, key=lambda lv: lv.area_mm2)
        sides = tuple(sorted((low.width_mm, low.length_mm)))
        area = c.levels[0].area_mm2
        if best is None or area > best[0]:
            best = (area, Recess(part, c, sides, float(c.total_depth_mm)))  # type: ignore[arg-type]
    return None if best is None else best[1]


def _find_recess(inside: str | None, report: Report) -> tuple[Recess | None, str]:
    """(the recess that holds the components, a plain line saying how it was chosen or why none)."""
    from stepscribe.understanding.intent import parts_for

    if inside:
        parts = parts_for(inside, report)
        if len(parts) != 1:
            return None, (
                f"'{inside}' matches no part" if not parts else f"'{inside}' matches several parts"
            )
        found = _recess_of(parts[0])
        if found is None:
            return None, f"{parts[0].id} has no recess with a measured depth"
        return found, f"the recess {found.cutout.id} of {parts[0].id}, named by the designer"
    best = [r for r in (_recess_of(p) for p in report.parts) if r is not None]
    if not best:
        return None, "no part has a recess with a measured depth"
    top = max(best, key=lambda r: (r.cutout.levels[0].area_mm2, id_key(r.part.id)))
    return top, f"the largest recess, {top.cutout.id} of {top.part.id}"


# ------------------------------------------------------------------------------ the text
def num(value: float) -> str:
    """A number as the designer would type it: 40, 1.6, 0.25."""
    return format(round(value, 3), "g")


def _dims(values: tuple[float, ...]) -> str:
    return " x ".join(num(v) for v in values)


def _facts(c: Component) -> list[str]:
    out: list[str] = []
    if c.inside:
        out.append(f"inside {c.inside}")
    if c.mounted_on:
        out.append(f"on {c.mounted_on}")
    if c.size_mm:
        out.append(f"size {_dims(c.size_mm)} mm")
    if c.z_bottom_mm is not None:
        out.append(f"underside {num(c.z_bottom_mm)} mm above the floor")
    if c.position_mm:
        out.append(f"lower corner at x {num(c.position_mm[0])}, y {num(c.position_mm[1])} mm")
    if c.rotation_deg:
        out.append(f"turned {num(c.rotation_deg)} deg about Z")
    if c.mass_g is not None:
        out.append(f"mass {num(c.mass_g)} g")
    if c.tallest_part_mm is not None:
        out.append(f"tallest part {num(c.tallest_part_mm)} mm above the board")
    if c.height_mm is not None:
        out.append(f"height {num(c.height_mm)} mm")
    if c.lever is not None:
        bits = []
        if c.lever.height_mm is not None:
            bits.append(f"top {num(c.lever.height_mm)} mm high")
        if c.lever.direction:
            bits.append(f"moves along {c.lever.direction}")
        if c.lever.travel_mm is not None:
            bits.append(f"travel {num(c.lever.travel_mm)} mm")
        if bits:
            out.append("lever " + ", ".join(bits))
    if c.opening is not None:
        bits = []
        if c.opening.size_mm:
            bits.append(f"{_dims(c.opening.size_mm)} mm")
        if c.opening.face:
            bits.append(f"on face {c.opening.face.upper()}")
        if c.opening.centre_mm:
            bits.append(f"centred at {num(c.opening.centre_mm[0])}, {num(c.opening.centre_mm[1])}")
        if bits:
            out.append("opening " + ", ".join(bits))
    if c.note:
        out.append(c.note)
    return out


# ------------------------------------------------------------------------------ the checks
def _top_height(c: Component, by_name: dict[str, Component]) -> tuple[float, str] | None:
    """(how high the top of the component is above the floor of the recess, what reaches it)."""
    base = 0.0
    if c.mounted_on:
        host = by_name.get(c.mounted_on.lower())
        if host is None or host is c:
            return None
        if host.z_bottom_mm is None or host.size_mm is None:
            return None
        base = host.z_bottom_mm + host.size_mm[2]
    if c.lever is not None and c.lever.height_mm is not None:
        return base + c.lever.height_mm, f"the lever of '{c.name}'"
    if c.height_mm is not None:
        return base + c.height_mm, f"'{c.name}'"
    if c.size_mm is not None and c.z_bottom_mm is not None:
        top = c.z_bottom_mm + c.size_mm[2]
        if c.tallest_part_mm is not None:
            return top + c.tallest_part_mm, f"the board '{c.name}' and its tallest part"
        return top, f"the board '{c.name}'"
    return None


_FACE_AXES = {"x": (1, 2), "y": (0, 2), "z": (0, 1)}  # the two axes along a face


def _find_opening(
    c: Component, report: Report, hosts: list[Part]
) -> tuple[Cutout | None, Part | None]:
    assert c.opening is not None and c.opening.face and c.opening.centre_mm
    face = c.opening.face
    axes = _FACE_AXES[face[1]]
    want = c.opening.centre_mm
    best: tuple[float, Cutout, Part] | None = None
    for part in hosts:
        for cut in part.cutouts:
            if (cut.facing or "").lower() != face:
                continue
            ctr = cut.levels[0].center
            xyz = (ctr.x, ctr.y, ctr.z)
            dist = max(abs(xyz[axes[0]] - want[0]), abs(xyz[axes[1]] - want[1]))
            if dist <= OPENING_TOL_MM and (best is None or dist < best[0]):
                best = (dist, cut, part)
    return (None, None) if best is None else (best[1], best[2])


_HEIGHT_KEYS = ("z_bottom_mm", "tallest_part_mm", "height_mm", "lever height_mm")
_OPENING_KEYS = ("opening size_mm", "opening face", "opening centre_mm")


def _not_given_lines(c: Component) -> list[str]:
    """Checks that cannot run because the designer left a value out (null) or marked the entry unsure."""
    if c.unsure:
        return [f"Not checked: '{c.name}' is marked unsure by the designer: value not given."]
    out: list[str] = []
    for what, keys in (
        ("fit in the recess", ("size_mm",)),
        ("height against the recess depth", _HEIGHT_KEYS),
        ("opening against a cut-out", _OPENING_KEYS),
    ):
        missing = [k for k in c.not_given if k in keys]
        if missing:
            out.append(
                f"Not checked: {what} of '{c.name}': value not given ({', '.join(missing)})."
            )
    return out


def _box_of(c: Component) -> tuple[tuple[float, float], str]:
    """The two sides (smaller first) of the board as the check uses them, and a note when it is turned."""
    assert c.size_mm is not None
    w, length = c.size_mm[0], c.size_mm[1]
    note = ""
    if c.rotation_deg:
        t = math.radians(c.rotation_deg)
        w, length = (
            abs(w * math.cos(t)) + abs(length * math.sin(t)),
            abs(w * math.sin(t)) + abs(length * math.cos(t)),
        )
        note = (
            f"; turned {num(c.rotation_deg)} deg about Z, so the box around the turned board "
            f"({fmt(min(w, length), 1)} x {fmt(max(w, length), 1)} mm) is used"
        )
    lo, hi = sorted((w, length))
    return (lo, hi), note


def check_components(comps: Components, report: Report) -> tuple[list[str], list[str]]:
    """(lines for the design-context page, warnings for report.warnings).

    The checks use only the stated numbers and the recesses and cut-outs the parts were measured to have.
    Every line says what it assumed, and none says that a part "fits": it gives the clearance and what the
    number is made of."""
    lines: list[str] = []
    warnings: list[str] = list(comps.problems)
    by_name = {c.name.lower(): c for c in comps.items}
    if comps.items:
        lines.append(FRAME_LINE)
    for c in comps.items:
        facts = _facts(c)
        lines.append(
            f"{c.name} ({c.kind})" + (": " + "; ".join(facts) if facts else "") + f". {STATED}."
        )
        if c.mounted_on and c.mounted_on.lower() not in by_name:
            warnings.append(
                f"components: '{c.name}' is mounted on '{c.mounted_on}', which is not a component; the height is not checked"
            )
    if any(c.mass_g is not None for c in comps.items):
        lines.append(
            "A stated mass is printed only: it is not yet used in the loads or the mass of the design."
        )
    for c in comps.items:
        lines += _not_given_lines(c)
    for w in comps.problems:
        lines.append(f"Not used: {w.removeprefix('components: ')}")
    checked = [c for c in comps.items if not c.unsure]

    def in_recess(c: Component) -> bool:
        return bool(c.size_mm or c.lever or c.height_mm is not None or c.z_bottom_mm is not None)

    by_inside: dict[str | None, list[Component]] = {}
    for c in checked:
        if in_recess(c):
            by_inside.setdefault(c.inside, []).append(c)
    for inside, group in by_inside.items():
        recess, why = _find_recess(inside, report)
        names = ", ".join(c.name for c in group)
        if recess is None:
            lines.append(f"Not checked: {names} ({why}).")
            continue
        tag = f"{recess.cutout.id} of {recess.part.id}"
        lines.append(
            f"Checked against {why}: {fmt(recess.sides[0], 2)} x {fmt(recess.sides[1], 2)} mm, "
            f"{fmt(recess.depth_mm, 2)} mm deep; heights are from its floor."
        )
        for c in group:
            if c.size_mm:
                b, turned = _box_of(c)
                assumed = (
                    f"assumed: {why}; the narrowest level of the recess; sizes along the model axes"
                    f"{turned}"
                )
                over = [b[0] - recess.sides[0], b[1] - recess.sides[1]]
                if max(over) > FIT_TOL_MM:
                    warnings.append(
                        f"components: the board '{c.name}' is {fmt(max(over), 1)} mm wider than the "
                        f"cavity {tag} (board {fmt(b[0], 1)} x {fmt(b[1], 1)} mm, "
                        f"cavity {fmt(recess.sides[0], 1)} x {fmt(recess.sides[1], 1)} mm; {assumed})"
                    )
                else:
                    lines.append(
                        f"Board '{c.name}' in the cavity {tag}: clearance {fmt(-over[0], 2)} and "
                        f"{fmt(-over[1], 2)} mm on the two sides ({CHECK_NOTE}; {assumed})."
                    )
            top = _top_height(c, by_name)
            if top is not None:
                height, what = top
                gap = recess.depth_mm - height
                where = "the cover's inner face" if c.lever is not None else "the cavity mouth"
                assumed = f"assumed: {why}; a cover at the mouth of the recess"
                if gap < -FIT_TOL_MM:
                    warnings.append(
                        f"components: {what} reaches {fmt(height, 1)} mm above the floor; "
                        f"{where} is at {fmt(recess.depth_mm, 1)} mm ({tag}), "
                        f"so it is {fmt(-gap, 1)} mm too tall ({assumed})"
                    )
                else:
                    lines.append(
                        f"{what[0].upper() + what[1:]} reaches {fmt(height, 2)} mm above the floor; "
                        f"{where} is at {fmt(recess.depth_mm, 2)} mm: clearance {fmt(gap, 2)} mm "
                        f"({CHECK_NOTE}; {assumed})."
                    )

    from stepscribe.understanding.intent import parts_for

    for c in checked:
        op = c.opening
        if op is None or not (op.face and op.centre_mm):
            continue
        hosts = parts_for(c.inside, report) if c.inside else list(report.parts)
        cut, part = _find_opening(c, report, hosts)
        place = f"{op.face.upper()} at {fmt(op.centre_mm[0], 1)}, {fmt(op.centre_mm[1], 1)}"
        searched = (
            f"assumed: cut-outs facing {op.face.upper()} within {fmt(OPENING_TOL_MM, 0)} mm on each "
            f"axis, in the model frame, on {'the part ' + c.inside if c.inside else 'any part'}"
        )
        if cut is None or part is None:
            warnings.append(
                f"components: no cut-out on face {place} within {fmt(OPENING_TOL_MM, 0)} mm "
                f"for the opening of '{c.name}' ({searched})"
            )
            continue
        lv = cut.levels[0]
        lines.append(
            f"The opening of '{c.name}' matches the cut-out {cut.id} of {part.id} ({searched})."
        )
        if op.size_mm:
            want = sorted(op.size_mm)
            have = sorted((lv.width_mm, lv.length_mm))
            short = [w - h for w, h in zip(want, have, strict=True)]
            if max(short) > SIZE_TOL_MM:
                warnings.append(
                    f"components: the cut-out {cut.id} of {part.id} is {fmt(max(short), 1)} mm smaller than "
                    f"the opening of '{c.name}' (cut-out {fmt(have[0], 1)} x {fmt(have[1], 1)} mm, "
                    f"opening {fmt(want[0], 1)} x {fmt(want[1], 1)} mm; {CHECK_NOTE}; {searched})"
                )
    return lines, warnings


def component_lines(ctx: dict[str, Any] | None, report: Report) -> list[str]:
    """Markdown bullets for the design-context page; empty when there is no ``components:`` section."""
    try:
        comps = parse_components(ctx)
    except ValueError:
        return []
    if not comps:
        return []
    lines, warnings = check_components(comps, report)
    return lines + [
        f"Warning: {w.removeprefix('components: ')}" for w in warnings if w not in comps.problems
    ]
