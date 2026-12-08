"""Fixtures for problems found in a real design (a large thin front plate, rotated parts)."""

from __future__ import annotations

import math
from pathlib import Path

from assembly_fixtures import Node, write_assembly
from build123d import Box, Cylinder, Location, Pos
from build123d import export_step as _export
from generate_fixtures import FIXTURE_DIR
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf


def large_thin_plate(out: Path = FIXTURE_DIR) -> Path:
    """183 x 135 x 6 plate with ten Ø2.6 holes through its thickness (like a front panel)."""
    plate = Box(183, 135, 6)
    for x in (-80, -40, 0, 40, 80):
        for y in (-55, 55):
            plate = plate - Pos(x, y, 0) * Cylinder(1.3, 8)
    p = out / "large_thin_plate.step"
    p.parent.mkdir(parents=True, exist_ok=True)
    _export(plate, str(p))
    return p


def plain_shaft(out: Path = FIXTURE_DIR) -> Path:
    """Stepped shaft: Ø8 x 60 with a Ø12 x 10 collar."""
    shaft = Cylinder(4, 60) + Pos(0, 0, -25) * Cylinder(6, 10)
    p = out / "plain_shaft.step"
    _export(shaft, str(p))
    return p


def round_disc(out: Path = FIXTURE_DIR) -> Path:
    """Ø60 x 6 disc with four Ø3 holes parallel to its axis."""
    disc = Cylinder(30, 6)
    for x, y in ((15, 15), (-15, 15), (15, -15), (-15, -15)):
        disc = disc - Pos(x, y, 0) * Cylinder(1.5, 8)
    p = out / "round_disc.step"
    _export(disc, str(p))
    return p


def _about(
    axis: tuple[float, float, float], degrees: float, at: tuple[float, float, float]
) -> Location:
    trsf = gp_Trsf()
    trsf.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*axis)), math.radians(degrees))
    moved = gp_Trsf()
    moved.SetTranslation(gp_Pnt(0, 0, 0), gp_Pnt(*at))
    return Location(moved.Multiplied(trsf))


def rotated_assembly(out: Path = FIXTURE_DIR) -> Path:
    """Three bars: one upright, one turned 90 deg about X, one turned 120 deg about (1,1,1)."""
    bar = Box(40, 10, 6)
    root = Node(
        "Rotated",
        children=[
            Node("Upright", "Bar", Location()),
            Node("QuarterTurn", "Bar", _about((1, 0, 0), 90, (0, 60, 0))),
            Node("ThirdTurn", "Bar", _about((1, 1, 1), 120, (0, 0, 60))),
        ],
    )
    return write_assembly(out / "rotated_assembly.step", {"Bar": bar}, root)


def _diff_version(
    out: Path, name: str, hole_x: float, motor_at: tuple[float, float, float]
) -> Path:
    plate = Box(60, 40, 5) - Pos(hole_x, 0, 0) * Cylinder(2, 6)
    root = Node(
        "Diff",
        children=[Node("Plate", "Plate", Location()), Node("Motor", "Motor", Location(motor_at))],
    )
    return write_assembly(out / f"{name}.step", {"Plate": plate, "Motor": Box(20, 20, 30)}, root)


def diff_v1(out: Path = FIXTURE_DIR) -> Path:
    """A plate with a hole at x=-20 and a motor standing on it."""
    return _diff_version(out, "diff_v1", -20, (0, 0, 17.5))


def diff_v2(out: Path = FIXTURE_DIR) -> Path:
    """As diff_v1, the hole at x=+10 (30 mm along)."""
    return _diff_version(out, "diff_v2", 10, (0, 0, 17.5))


def diff_v3(out: Path = FIXTURE_DIR) -> Path:
    """As diff_v1, the motor 200 mm away along X."""
    return _diff_version(out, "diff_v3", -20, (200, 0, 17.5))


def _same_name(out: Path, name: str, sizes: list[tuple[float, float, float]]) -> Path:
    """Several different parts that are all called Bracket, side by side."""
    protos = {f"B{i}": Box(*size) for i, size in enumerate(sizes)}
    root = Node(
        "SameName",
        children=[
            Node(f"Bracket{i}", f"B{i}", Location((50.0 * i, 0, 0))) for i in range(len(sizes))
        ],
    )
    return write_assembly(out / f"{name}.step", protos, root, {k: "Bracket" for k in protos})


def same_name_v1(out: Path = FIXTURE_DIR) -> Path:
    """Two different parts, both named Bracket: 10 cube and 20 cube."""
    return _same_name(out, "same_name_v1", [(10, 10, 10), (20, 20, 20)])


def same_name_v2(out: Path = FIXTURE_DIR) -> Path:
    """As same_name_v1, the second Bracket 20 x 20 x 25."""
    return _same_name(out, "same_name_v2", [(10, 10, 10), (20, 20, 25)])


def same_name_v3(out: Path = FIXTURE_DIR) -> Path:
    """As same_name_v1 with a third Bracket, a 30 cube."""
    return _same_name(out, "same_name_v3", [(10, 10, 10), (20, 20, 20), (30, 30, 30)])


def generate_pack_issue_fixtures(out: Path = FIXTURE_DIR) -> dict[str, Path]:
    return {
        fn.__name__: fn(out)
        for fn in (
            large_thin_plate,
            plain_shaft,
            round_disc,
            rotated_assembly,
            diff_v1,
            diff_v2,
            diff_v3,
            same_name_v1,
            same_name_v2,
            same_name_v3,
        )
    }
