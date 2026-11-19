# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""What the designer states about the design that the geometry cannot show (design_context.yaml).

    joined:                         # parts that are one rigid piece (a glued or pressed pair, a part
      - [PRT001, PRT002]            # whose fasteners are missing from the CAD), by part ID, instance ID,
      - between: [PRT003, Base]     # part or instance name, or link ID
        how: "bonded with epoxy"    # optional, free text

    features:                       # a note for a feature, printed beside it as "Stated by the designer"
      PRT001:                       # the part: an ID or a name
        PK001: "pocket for the board"           # the feature: an ID ...
        "hole@12.5, 3, 0": "screw into the lid"  # ... or kind@x,y,z in the part's axes (mm)

Nothing here is checked against the geometry, and nothing the designer says is dropped silently: a
target that matches nothing is reported. Applying the same statements twice gives the same result.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from stepscribe.ids import id_key
from stepscribe.models.schema import Part, Report

if TYPE_CHECKING:
    from stepscribe.understanding.kinematics import KinContext

MAX_NOTE = 600
POSITION_TOL_MM = 0.1  # a position target finds a feature within this distance on every axis
POSITION_KINDS = ("hole", "cutout", "slot", "boss")
_POSITION = re.compile(
    r"^\s*(hole|cutout|slot|boss)\s*@\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$",
    re.IGNORECASE,
)
STATED = "Stated by the designer"


@dataclass(frozen=True)
class Joined:
    a: str
    b: str
    how: str | None = None


@dataclass(frozen=True)
class FeatureNote:
    part: str | None  # an ID or a name; None when the note names the feature only
    target: str  # a feature ID or "kind@x,y,z"
    note: str


@dataclass
class Intent:
    joined: list[Joined] = field(default_factory=list)
    features: list[FeatureNote] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.joined or self.features)


def _fail(message: str) -> ValueError:
    return ValueError(f"design_context.yaml, {message}")


def _text(value: Any, what: str) -> str:
    if value is None or isinstance(value, (dict, list, tuple)):
        raise _fail(f"{what} must be text")
    text = " ".join(str(value).split())
    if not text:
        raise _fail(f"{what} is empty")
    return text[:MAX_NOTE]


def parse_intent(ctx: dict[str, Any] | None) -> Intent:
    """The parsed ``joined:`` and ``features:`` sections; a malformed entry raises ``ValueError``."""
    raw = ctx or {}
    out = Intent()
    joined = raw.get("joined")
    if joined:
        if not isinstance(joined, (list, tuple)):
            raise _fail("joined: must be a list of pairs")
        for i, row in enumerate(joined, 1):
            how: str | None = None
            pair: Any = row
            if isinstance(row, dict):
                pair = row.get("between")
                if row.get("how") not in (None, ""):
                    how = _text(row["how"], f"joined {i}, how")
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise _fail(f"joined {i} needs exactly two parts, like [PRT001, PRT002]")
            a, b = _text(pair[0], f"joined {i}"), _text(pair[1], f"joined {i}")
            out.joined.append(Joined(a, b, how))
    features = raw.get("features")
    if features:
        if not isinstance(features, dict):
            raise _fail("features: must be a mapping from a part (or a feature) to its notes")
        for key, value in features.items():
            if isinstance(value, dict):
                for target, note in value.items():
                    out.features.append(
                        FeatureNote(
                            str(key).strip(),
                            _target(target, key),
                            _text(note, f"features: {key}: {target}"),
                        )
                    )
            else:
                out.features.append(
                    FeatureNote(None, _target(key, None), _text(value, f"features: {key}"))
                )
    return out


def _target(target: Any, part: Any) -> str:
    t = " ".join(str(target).split())
    if not t:
        raise _fail("features: a feature target is empty")
    if "@" in t and not _POSITION.match(t):
        where = f"{part}: " if part else ""
        raise _fail(
            f"features: {where}'{t}' is not kind@x,y,z (kind is one of {', '.join(POSITION_KINDS)})"
        )
    return t


# ------------------------------------------------------------------------------------ names
def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def instances_for(token: str, report: Report) -> set[str]:
    """Instance IDs a name stands for: an instance ID, a part ID, or an exact part or instance name.

    In a report without an assembly the single part stands for itself (its ID is returned)."""
    t = _norm(token)
    asm = report.assembly
    found: set[str] = set()
    if asm is None:
        return {p.id for p in report.parts if _norm(p.id) == t or _norm(p.name) == t}
    part_by_id = {p.id: p for p in report.parts}
    for inst in asm.instances:
        part = part_by_id.get(inst.part_id)
        names = {_norm(inst.id), _norm(inst.part_id)}
        if part is not None:
            names.add(_norm(part.name))
        leaf = inst.path.split("/")[-1] if inst.path else ""
        if leaf:
            names.add(_norm(leaf))
        if t in names:
            found.add(inst.id)
    return found


def parts_for(token: str, report: Report) -> list[Part]:
    """The parts a token names: a part ID, an exact name, or the part of an instance."""
    t = _norm(token)
    hits = [p for p in report.parts if _norm(p.id) == t or _norm(p.name) == t]
    if hits:
        return hits
    asm = report.assembly
    if asm is not None:
        ids = {i.part_id for i in asm.instances if _norm(i.id) == t}
        return [p for p in report.parts if p.id in ids]
    return []


def joined_instance_pairs(intent: Intent, report: Report) -> list[tuple[set[str], set[str]]]:
    """For each stated pair, the instances on each side (an empty side means it matched nothing)."""
    return [(instances_for(j.a, report), instances_for(j.b, report)) for j in intent.joined]


def is_joined(a: str, b: str, pairs: list[tuple[set[str], set[str]]]) -> bool:
    """True when the designer said instances *a* and *b* are joined."""
    return any((a in x and b in y) or (a in y and b in x) for x, y in pairs)


# ----------------------------------------------------------------------------------- joined
def apply_joined(
    model: Any, kctx: KinContext | None, intent: Intent, report: Report, warnings: list[str]
) -> int:
    """Make each stated pair one rigid link in *model*; returns how many pairs are now one link.

    A link that already holds both is left alone. A joint found between the two is removed (the
    designer's statement wins) and said so. Applying again to a restored model gives the same result.
    """
    if not intent.joined:
        return 0
    if kctx is None:
        warnings.append(
            "joined: the designer's pairs need an assembly; this file has one part, so nothing was joined"
        )
        return 0
    done = 0
    for j in intent.joined:
        links = []
        ok = True
        for token in (j.a, j.b):
            insts = instances_for(token, report)
            have = sorted({g.id for g in model.links if insts & set(g.instance_ids)}, key=id_key)
            if not insts or not have:
                warnings.append(f"joined: nothing matches '{token}' (pair {j.a} and {j.b})")
                ok = False
            elif len(have) > 1:
                warnings.append(
                    f"joined: '{token}' is in {len(have)} separate links ({', '.join(have)}); "
                    f"name one instance to say which (pair {j.a} and {j.b})"
                )
                ok = False
            else:
                links.append(have[0])
        if not ok:
            continue
        done += 1
        if links[0] != links[1]:
            _merge(model, kctx, links[0], links[1], j, warnings)
    if done:
        from stepscribe.understanding.declared import _retopo

        _retopo(model, kctx)
    return done


def _merge(
    model: Any, kctx: KinContext, keep: str, drop: str, j: Joined, warnings: list[str]
) -> None:
    a = next(g for g in model.links if g.id == keep)
    b = next(g for g in model.links if g.id == drop)
    if keep > drop:  # the lower link ID survives: the same whichever way the pair is written
        a, b = b, a
        keep, drop = drop, keep
    for jt in [x for x in model.joints if {x.parent_link, x.child_link} == {keep, drop}]:
        warnings.append(
            f"joined: {jt.id} ({jt.kind}) between {keep} and {drop} is removed because the designer "
            f"says {j.a} and {j.b} are joined"
        )
    model.joints[:] = [x for x in model.joints if {x.parent_link, x.child_link} != {keep, drop}]
    for x in model.joints:
        if x.parent_link == drop:
            x.parent_link = keep
        if x.child_link == drop:
            x.child_link = keep
    a.instance_ids = sorted({*a.instance_ids, *b.instance_ids})
    masses = [a.mass_g, b.mass_g]
    a.mass_g = (
        sum(m for m in masses if m is not None) if all(m is not None for m in masses) else None
    )
    a.is_ground = a.is_ground or b.is_ground
    if a.is_ground:
        a.ground_evidence = a.ground_evidence or b.ground_evidence
    how = f" ({j.how})" if j.how else ""
    a.description += f"; joined with {drop} by the designer{how}"
    model.links[:] = [g for g in model.links if g.id != drop]
    floating = [x for x in model.floating_groups if x not in (keep, drop)]
    if keep in model.floating_groups and drop in model.floating_groups:
        floating.append(keep)  # both were unattached: the pair still is
    model.floating_groups[:] = sorted(floating)


# ------------------------------------------------------------------------------------ notes
def _features(part: Part) -> list[tuple[str, str, tuple[float, float, float] | None, str | None]]:
    """(id, kind, position or None, ID of the cut-out record that stands for it) for every feature."""
    out: list[tuple[str, str, tuple[float, float, float] | None, str | None]] = []
    for h in part.holes:
        o = h.axis.origin
        out.append((h.id, "hole", (o.x, o.y, o.z), None))
    for c in part.cutouts:
        p = c.levels[0].center
        out.append((c.id, "cutout", (p.x, p.y, p.z), None))
    for s in part.slots:
        out.append((s.id, "slot", (s.center.x, s.center.y, s.center.z), s.cutout_id))
    for k in part.pockets:
        out.append((k.id, "pocket", None, k.cutout_id))
    for b in part.bosses:
        o = b.axis.origin
        out.append((b.id, "boss", (o.x, o.y, o.z), None))
    return out


def _match_feature(part: Part, target: str) -> tuple[str, str | None] | None:
    """(feature ID, ID of the cut-out that carries it) for a target, or None."""
    feats = _features(part)
    wanted = target.strip().upper()
    for fid, _kind, _pos, via in feats:
        if fid.upper() == wanted:
            return fid, via
    m = _POSITION.match(target)
    if m is None:
        return None
    kind = m.group(1).lower()
    at = (float(m.group(2)), float(m.group(3)), float(m.group(4)))
    best: tuple[float, str, str | None] | None = None
    for fid, k, pos, via in feats:
        if k != kind or pos is None:
            continue
        d = max(abs(pos[i] - at[i]) for i in range(3))
        if d <= POSITION_TOL_MM + 1e-9 and (best is None or (d, fid) < (best[0], best[1])):
            best = (d, fid, via)
    return None if best is None else (best[1], best[2])


def resolve_notes(
    intent: Intent, report: Report
) -> tuple[dict[str, dict[str, str]], list[str], int]:
    """(notes by part ID then feature ID, one problem line per note that matched nothing, count applied).

    A note on a slot or pocket that is shown as a cut-out is also kept under that cut-out's ID, so it
    stands beside the row that exists."""
    notes: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    applied = 0
    for fn in intent.features:
        if fn.part is None:
            hits = [(p, _match_feature(p, fn.target)) for p in report.parts]
            hits = [(p, m) for p, m in hits if m is not None]
            if len(hits) > 1:
                problems.append(
                    f"features: '{fn.target}' is in {len(hits)} parts ({', '.join(p.id for p, _ in hits)}); "
                    "put it under the part's name"
                )
                continue
            matches = hits
        else:
            parts = parts_for(fn.part, report)
            if len(parts) != 1:
                problems.append(
                    f"features: '{fn.part}' matches "
                    + ("no part" if not parts else f"{len(parts)} parts")
                    + f" (note on {fn.target})"
                )
                continue
            m = _match_feature(parts[0], fn.target)
            matches = [(parts[0], m)] if m is not None else []
        if not matches:
            where = f" of {fn.part}" if fn.part else ""
            problems.append(f"features: nothing matches '{fn.target}'{where}")
            continue
        part, m = matches[0]
        assert m is not None
        fid, via = m
        slot = notes.setdefault(part.id, {})
        slot[fid] = fn.note
        if via:
            slot.setdefault(via, fn.note)
        applied += 1
    return notes, problems, applied


def with_note(text: str, feature_id: str, notes: dict[str, str] | None, shown_as: str = "") -> str:
    """*text* followed by the designer's note for *feature_id*, marked as stated by the designer."""
    note = (notes or {}).get(feature_id)
    if not note:
        return text
    tag = f" ({shown_as})" if shown_as and shown_as != feature_id else ""
    return f"{text} {STATED}{tag}: {note}"


def note_suffix(feature_id: str, notes: dict[str, str] | None) -> str:
    """'. Stated by the designer: <note>' for a feature, or '' when it has none."""
    note = (notes or {}).get(feature_id)
    return f". {STATED}: {note}" if note else ""


def intent_lines(intent: Intent, report: Report) -> list[str]:
    """Markdown bullets for the design-context page: what was stated, what matched, what did not."""
    lines: list[str] = []
    if intent.joined:
        pairs = joined_instance_pairs(intent, report)
        for j, (xa, xb) in zip(intent.joined, pairs, strict=True):
            how = f" ({j.how})" if j.how else ""
            state = "" if xa and xb else " Not matched to any part."
            lines.append(f"{j.a} and {j.b} are one rigid piece{how}. {STATED}.{state}")
    _notes, problems, applied = resolve_notes(intent, report)
    for fn in intent.features:
        lines.append(f"{fn.part + ' ' if fn.part else ''}{fn.target}: {fn.note} {STATED}.")
    if intent.features:
        lines.append(f"Feature notes: {applied} placed, {len(problems)} not matched.")
        lines += [f"Not matched: {p}" for p in problems]
    return lines
