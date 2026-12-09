# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T037: a placement-free part signature and a matcher between two reports (internal)."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from assembly_fixtures import Node, write_assembly
from build123d import Box, Cylinder, Location, Plane, Pos, Rot, Shape, mirror
from build123d import export_step as _export

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.compare.match import match_parts, match_reports
from stepscribe.compare.signature import part_signature
from stepscribe.models.schema import Part

# Known limits of the signature (see compare/signature.py; they are not tested as failures):
# - a part turned as a whole in its own frame has other offsets, so another signature;
# - values on either side of a rounding step by a hair read as different;
# - pockets, ribs and bosses are seen only through volume and area.


def _parts(path: Path) -> list[Part]:
    return analyze_full(path, AnalyzeOptions(no_timestamp=True)).report.parts


def _plate(hole_x: float = -20.0) -> Shape:
    return Box(60, 40, 5) - Pos(hole_x, 0, 0) * Cylinder(2, 6)


def _two(path: Path, shapes: dict[str, Shape], places: dict[str, Location]) -> Path:
    root = Node("Top", children=[Node(k, k, places.get(k, Location())) for k in shapes])
    return write_assembly(path, shapes, root)


def _named(parts: list[Part], name: str) -> Part:
    return next(p for p in parts if p.name == name)


def _pairs(matches) -> set[tuple[str, str | None, str | None]]:  # type: ignore[no-untyped-def]
    return {(m.kind, m.a.id if m.a else None, m.b.id if m.b else None) for m in matches}


# ------------------------------------------------------------------------------ the signature
def test_signature_ignores_placement(tmp_path: Path) -> None:
    shapes = {"Plate": _plate(), "Block": Box(10, 10, 10)}
    at_home = _two(tmp_path / "a.step", shapes, {"Block": Pos(0, 0, 20)})
    moved = _two(
        tmp_path / "b.step",
        shapes,
        {
            "Plate": Pos(30, -12, 7) * Rot(0, 0, 90),
            "Block": Pos(-50, 5, 20) * Rot(30, 45, 60),
        },
    )
    a, b = _parts(at_home), _parts(moved)
    assert part_signature(_named(a, "Plate")) == part_signature(_named(b, "Plate"))
    assert part_signature(_named(a, "Block")) == part_signature(_named(b, "Block"))


def test_signature_ignores_a_shift_of_the_whole_part(tmp_path: Path) -> None:
    """The positions are measured from the part's own bounding-box corner."""
    here, there = tmp_path / "here.step", tmp_path / "there.step"
    _export(_plate(), str(here))
    _export(Pos(100, -40, 25) * _plate(), str(there))
    assert part_signature(_parts(here)[0]) == part_signature(_parts(there)[0])


def test_signature_sees_a_moved_hole(tmp_path: Path) -> None:
    """Both plates have the same volume, area and sides; only the hole sits somewhere else."""

    def plate_sig(name: str, hole_x: float) -> str:
        path = _two(tmp_path / f"{name}.step", {"Plate": _plate(hole_x), "Block": Box(5, 5, 5)}, {})
        return part_signature(_named(_parts(path), "Plate"))

    assert plate_sig("at10", 10) != plate_sig("at25", 25)
    assert plate_sig("at10", 10) != plate_sig("atm20", -20)
    assert plate_sig("at10", 10) == plate_sig("again10", 10)  # the same plate twice agrees


def test_signature_sees_holes_when_the_centre_of_mass_does_not_move(tmp_path: Path) -> None:
    """Two holes slid in opposite directions: volume, area, sides and centre of mass stay the same."""

    def plate_with_holes(name: str, dy: float) -> Part:
        plate = Box(60, 40, 5)
        for x, y in ((-20, dy), (20, -dy)):
            plate = plate - Pos(x, y, 0) * Cylinder(2, 6)
        path = tmp_path / f"{name}.step"
        _export(plate, str(path))
        return _parts(path)[0]

    a, b = plate_with_holes("level", 0), plate_with_holes("slid", 10)
    assert abs(a.mass.volume_mm3 - b.mass.volume_mm3) < 1e-6
    assert all(
        abs(p - q) < 1e-6
        for p, q in zip(
            (a.mass.centroid.x, a.mass.centroid.y, a.mass.centroid.z),
            (b.mass.centroid.x, b.mass.centroid.y, b.mass.centroid.z),
            strict=True,
        )
    )
    assert part_signature(a) != part_signature(b)


def test_signature_of_a_part_with_a_through_and_a_blind_hole_of_one_diameter(
    tmp_path: Path,
) -> None:
    """The holes are sorted: a through hole and a blind one of one diameter must not trip the sort."""
    plate = Box(60, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6) - Pos(20, 0, 1.5) * Cylinder(2, 3)
    path = tmp_path / "mixed.step"
    _export(plate, str(path))
    part = _parts(path)[0]
    assert {h.is_through for h in part.holes} == {True, False}
    assert part_signature(part) == part_signature(_parts(path)[0])


def test_signature_tells_a_part_from_its_mirror(tmp_path: Path) -> None:
    """Same volume, area and sides; the centre of mass sits at the other end."""
    foot = Box(40, 10, 5) + Pos(-15, 0, 10) * Box(10, 10, 15)
    a, b = tmp_path / "l.step", tmp_path / "mirrored.step"
    _export(foot, str(a))
    _export(mirror(foot, Plane.YZ), str(b))
    pa, pb = _parts(a)[0], _parts(b)[0]
    assert abs(pa.mass.volume_mm3 - pb.mass.volume_mm3) < 1e-3
    assert part_signature(pa) != part_signature(pb)


def test_a_mirror_symmetric_part_equals_its_mirror(tmp_path: Path) -> None:
    """The mirror image of a part that is symmetric is the same part: no false 'changed'."""
    a, b = tmp_path / "s.step", tmp_path / "s_mirrored.step"
    plate = Box(60, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6) - Pos(20, 0, 0) * Cylinder(2, 6)
    _export(plate, str(a))
    _export(mirror(plate, Plane.YZ), str(b))
    assert part_signature(_parts(a)[0]) == part_signature(_parts(b)[0])


# ------------------------------------------------------------------------------ the matcher
def _versions(tmp_path: Path):  # type: ignore[no-untyped-def]
    p = Box(60, 40, 5) - Pos(-20, 0, 0) * Cylinder(2, 6)
    q = Box(30, 30, 8) - Pos(5, 0, 0) * Cylinder(1.5, 9)
    q_edited = Box(30, 30, 8) - Pos(10, 0, 0) * Cylinder(1.5, 9)  # the hole is 5 mm further on
    r = Cylinder(8, 20)
    places = {"Q": Pos(0, 60, 0), "R": Pos(0, -60, 0)}
    a = _two(tmp_path / "v1.step", {"P": p, "Q": q}, places)
    b = _two(tmp_path / "v2.step", {"P": p, "Q": q_edited, "R": r}, places)
    return _parts(a), _parts(b)


def test_match_reports_added_removed_changed(tmp_path: Path) -> None:
    a, b = _versions(tmp_path)
    got = {m.name: m.kind for m in match_parts(a, b)}
    assert got == {"P": "same", "Q": "changed", "R": "added"}
    assert all(m.kind != "removed" for m in match_parts(a, b))
    back = {m.name: m.kind for m in match_parts(b, a)}
    assert back == {"P": "same", "Q": "changed", "R": "removed"}  # the mirror image of the answer


def test_match_is_independent_of_part_order(tmp_path: Path) -> None:
    a, b = _versions(tmp_path)
    reference = _pairs(match_parts(a, b))
    assert _pairs(match_parts(a, list(reversed(b)))) == reference
    assert _pairs(match_parts(list(reversed(a)), b)) == reference
    shuffled = random.Random(7)
    for _ in range(5):
        x, y = list(a), list(b)
        shuffled.shuffle(x)
        shuffled.shuffle(y)
        assert _pairs(match_parts(x, y)) == reference


def test_every_part_is_in_exactly_one_match(tmp_path: Path) -> None:
    a, b = _versions(tmp_path)
    matches = match_parts(a, b)
    assert sorted(m.a.id for m in matches if m.a) == sorted(p.id for p in a)
    assert sorted(m.b.id for m in matches if m.b) == sorted(p.id for p in b)


@pytest.mark.parametrize(
    "name",
    ["plate_4xM3", "tube", "l_bracket", "nema17_plate", "two_plates_assembly"],
)
def test_match_self_is_all_same(analyses, name: str) -> None:  # type: ignore[no-untyped-def]
    report = analyses(name).report
    matches = match_reports(report, report)
    assert matches and {m.kind for m in matches} == {"same"}
    assert all(m.a is m.b for m in matches)


def test_a_part_with_another_name_but_the_same_numbers_is_renamed(tmp_path: Path) -> None:
    shape = Box(30, 30, 8) - Pos(5, 0, 0) * Cylinder(1.5, 9)
    a = _two(tmp_path / "old.step", {"Bracket": shape, "Pad": Box(5, 5, 5)}, {"Pad": Pos(0, 50, 0)})
    b = _two(tmp_path / "new.step", {"Holder": shape, "Pad": Box(5, 5, 5)}, {"Pad": Pos(0, 50, 0)})
    got = {
        (m.kind, m.a.name if m.a else None, m.b.name if m.b else None)
        for m in match_parts(_parts(a), _parts(b))
    }
    assert ("renamed", "Bracket", "Holder") in got and ("same", "Pad", "Pad") in got
    assert len(got) == 2


def test_identical_parts_of_one_name_pair_by_id(tmp_path: Path) -> None:
    """Two identical parts are interchangeable; each side still ends up with both paired, same kind."""
    shapes = {"A1": Box(10, 10, 10), "A2": Box(10, 10, 10)}
    places = {"A2": Pos(30, 0, 0)}
    root = Node("Top", children=[Node(k, k, places.get(k, Location())) for k in shapes])
    write_assembly(tmp_path / "pair.step", shapes, root, {"A1": "Block", "A2": "Block"})
    parts = _parts(tmp_path / "pair.step")
    matches = match_parts(parts, list(reversed(parts)))
    assert {m.kind for m in matches} == {"same"} and len(matches) == len(parts)
