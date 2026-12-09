# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""A signature of a part that does not depend on where the part is placed (internal; not written to any report).

``content_hash`` stays as it is (part IDs depend on it) and does not see where a hole sits, so two plates with a
hole in different places share it. The signature is made from fields already in the report:

- volume and surface area, to 6 significant digits;
- the three sides of the bounding box, sorted, in steps of 0.001 mm;
- the offset of the centre of mass from the corner of the bounding box (in the part's own axes), in steps of
  0.01 mm. A part and its mirror image have the same volume, area and sides; this term tells them apart (it
  does so for any shape that is not itself mirror-symmetric);
- the sorted list of holes: diameter, depth (or "through"), position of the axis point measured from the same
  corner, and the direction of the axis (its sign made the same for both senses), all in steps of 0.01.

Placement in an assembly is never an input. The positions are in the part's own frame, measured from its own
bounding-box corner, so a part that is moved as a whole, or whose origin is moved, keeps its signature.

Known limits (the tests list them too): a part turned as a whole in its own frame changes the offsets, so it is
a different signature; two values that fall on either side of a rounding step by a hair read as different;
features other than holes (pockets, ribs, bosses) are seen only through volume and area.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from stepscribe.models.schema import Hole, Part

SIGNIFICANT_DIGITS = 6  # volume and area
SIZE_STEP_MM = 0.001  # the sides of the bounding box
POSITION_STEP_MM = 0.01  # the centre of mass offset, hole diameter, depth, position and direction

THROUGH = -1  # the depth of a through hole: below any real depth, and an int so that keys sort

HoleKey = tuple[int, int, tuple[int, int, int], tuple[int, int, int]]


@dataclass(frozen=True)
class PartShape:
    """The numbers a signature is made of, already rounded to their steps."""

    volume: str
    area: str
    size: tuple[int, int, int]
    centroid: tuple[int, int, int]
    holes: tuple[HoleKey, ...]


def _steps(value: float, step: float) -> int:
    return int(round(value / step))


def _digits(value: float) -> str:
    return f"{value + 0.0:.{SIGNIFICANT_DIGITS - 1}e}"


def _direction(h: Hole) -> tuple[int, int, int]:
    d = h.axis.direction
    comps = (d.x, d.y, d.z)
    first = next((c for c in comps if abs(c) > 1e-9), 0.0)
    sign = -1.0 if first < 0 else 1.0
    x, y, z = (_steps(sign * c, POSITION_STEP_MM) for c in comps)
    return (x, y, z)


def _hole_key(h: Hole, corner: tuple[float, float, float]) -> HoleKey:
    o = h.axis.origin
    at = (
        _steps(o.x - corner[0], POSITION_STEP_MM),
        _steps(o.y - corner[1], POSITION_STEP_MM),
        _steps(o.z - corner[2], POSITION_STEP_MM),
    )
    depth = THROUGH if h.is_through or h.depth_mm is None else _steps(h.depth_mm, POSITION_STEP_MM)
    return (_steps(h.diameter_mm, POSITION_STEP_MM), depth, at, _direction(h))


def shape_numbers(part: Part) -> PartShape:
    """The rounded numbers of *part*; equal numbers give equal signatures."""
    lo = part.bbox.min
    corner = (lo.x, lo.y, lo.z)
    c = part.mass.centroid
    size = part.bbox.size
    sx, sy, sz = sorted(_steps(v, SIZE_STEP_MM) for v in (size.x, size.y, size.z))
    return PartShape(
        volume=_digits(part.mass.volume_mm3),
        area=_digits(part.mass.surface_area_mm2),
        size=(sx, sy, sz),
        centroid=(
            _steps(c.x - corner[0], POSITION_STEP_MM),
            _steps(c.y - corner[1], POSITION_STEP_MM),
            _steps(c.z - corner[2], POSITION_STEP_MM),
        ),
        holes=tuple(sorted(_hole_key(h, corner) for h in part.holes)),
    )


def part_signature(part: Part) -> str:
    """A sha256 of the rounded numbers of *part* (see the module text for what goes in)."""
    n = shape_numbers(part)
    text = repr((n.volume, n.area, n.size, n.centroid, n.holes))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def shape_distance(a: PartShape, b: PartShape) -> float:
    """How far apart two parts are, for choosing the nearest when the signatures differ; 0 when equal.

    Relative differences of volume, area and sides, plus 0.05 for each hole that one has and the other lacks.
    The number only orders candidates; it is not a measure of anything.
    """

    def rel(x: float, y: float) -> float:
        return abs(x - y) / max(abs(x), abs(y), 1e-9)

    d = rel(float(a.volume), float(b.volume)) + rel(float(a.area), float(b.area))
    d += sum(rel(float(x), float(y)) for x, y in zip(a.size, b.size, strict=True))
    only = Counter(a.holes) - Counter(b.holes)
    other = Counter(b.holes) - Counter(a.holes)
    return d + 0.05 * (sum(only.values()) + sum(other.values()))


UID_HEX = 8  # hex digits of a uid; lengthened for the parts of one report only if two would collide


def part_uid(part: Part, digits: int = UID_HEX) -> str:
    """``P-`` and the first *digits* hex digits of a sha256 of the part's signature and name.

    The same for the same part in every run, on every machine, wherever the part sits, in whatever order the parts
    are read, and whatever other parts the design holds. It changes when the signature changes (the volume, the
    area, the sides, the centre of mass offset or a hole's numbers move by a rounding step, see the module text) or
    when the name changes. Two parts with one name and one signature are one part and share a uid.
    """
    text = part_signature(part) + "\0" + part.name
    return "P-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:digits]


def assign_uids(parts: Sequence[Part]) -> None:
    """Set ``uid`` on every part. Distinct parts always get distinct uids: on a collision all digits are used."""
    keys = {p.id: part_signature(p) + "\0" + p.name for p in parts}
    digests = {k: hashlib.sha256(k.encode("utf-8")).hexdigest() for k in keys.values()}
    digits = UID_HEX
    while len({d[:digits] for d in digests.values()}) < len(
        digests
    ):  # 2**-33 per pair; never ambiguous
        digits += 2
    for p in parts:
        p.uid = "P-" + digests[keys[p.id]][:digits]


def signatures(parts: Sequence[Part]) -> dict[str, str]:
    """``{part id: signature}``."""
    return {p.id: part_signature(p) for p in parts}
