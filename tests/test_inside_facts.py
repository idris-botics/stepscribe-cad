# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T068: the inside of a housing-like part is measured (open side, inner size, depth, free volume,
floor, walls, faces counted outside / inside / back)."""

from __future__ import annotations

import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.gp import gp_Pnt
from OCP.TopoDS import TopoDS_Shape

from stepscribe.describe.dimensions import _inside
from stepscribe.features.inside import inside_facts
from stepscribe.geometry.part_geom import PartGeom
from stepscribe.geometry.properties import obb


def _box(x: float, y: float, z: float, dx: float, dy: float, dz: float) -> TopoDS_Shape:
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def _cut(a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    return BRepAlgoAPI_Cut(a, b).Shape()


def _facts(shape: TopoDS_Shape):  # type: ignore[no-untyped-def]
    return inside_facts(PartGeom("p", shape), obb(shape))


def _tray() -> TopoDS_Shape:
    """60 x 40 x 20 box, open on top: walls 2 mm (x) and 3 mm (y), floor 4 mm."""
    return _cut(_box(0, 0, 0, 60, 40, 20), _box(2, 3, 4, 56, 34, 30))


def test_tray_inner_size_depth_floor_and_walls() -> None:
    f = _facts(_tray())
    assert f is not None
    assert f.opens_toward == "+Z"
    assert (f.inner_length_mm, f.inner_width_mm) == (
        pytest.approx(56.0, abs=0.1),
        pytest.approx(34.0, abs=0.1),
    )
    assert f.inner_depth_mm == pytest.approx(16.0, abs=0.1)
    assert f.floor_thickness_mm == pytest.approx(4.0, abs=0.1)
    assert f.side_wall_mm == pytest.approx(2.5, abs=0.6)  # a mix of the 2 mm and 3 mm walls
    assert f.free_volume_mm3 == pytest.approx(56 * 34 * 16, rel=0.02)
    assert f.cavity_fill == pytest.approx(1.0, abs=0.03)


def test_faces_are_counted_outside_inside_and_back() -> None:
    f = _facts(_tray())
    assert f is not None
    # floor + 4 inner walls inside; the underside at the back; 4 outer walls + the rim outside
    assert (f.faces_inside, f.faces_back, f.faces_outside) == (5, 1, 5)


def test_a_cavity_open_downward_is_found() -> None:
    lid = _cut(_box(0, 0, 0, 60, 40, 10), _box(3, 3, -5, 54, 34, 11))  # open at the bottom, 6 deep
    f = _facts(lid)
    assert f is not None
    assert f.opens_toward == "-Z"
    assert f.inner_depth_mm == pytest.approx(6.0, abs=0.1)
    assert f.floor_thickness_mm == pytest.approx(4.0, abs=0.1)  # the roof of the lid


def test_inner_length_is_the_longer_side_and_its_axis_follows() -> None:
    f = _facts(_tray())
    assert f is not None and f.inner_length_mm > f.inner_width_mm
    assert abs(f.length_axis.x) > 0.99  # the 60 mm side runs along X


def test_a_solid_block_has_no_inside() -> None:
    assert _facts(_box(0, 0, 0, 60, 40, 20)) is None


def test_a_plate_with_a_through_hole_has_no_inside() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder

    plate = _cut(_box(0, 0, 0, 60, 40, 5), BRepPrimAPI_MakeCylinder(5.0, 20.0).Shape())
    assert _facts(plate) is None


def test_a_shallow_dent_is_not_a_cavity() -> None:
    dented = _cut(_box(0, 0, 0, 60, 40, 20), _box(10, 10, 19.5, 30, 20, 2))  # 0.5 mm deep
    assert _facts(dented) is None


def test_a_housing_part_carries_the_facts_into_the_report() -> None:
    from stepscribe.analysis import AnalyzeOptions, analyze_geom

    thin = _cut(_box(0, 0, 0, 60, 40, 20), _box(1, 1, 2, 58, 38, 30))  # a 1 mm shell, open on top
    part = analyze_geom(PartGeom("shell", thin), "shell.step", AnalyzeOptions())
    assert part.shape_class.label == "housing"
    assert part.inside is not None and part.inside.opens_toward == "+Z"
    assert "inside" in part.model_dump()
    block = analyze_geom(PartGeom("b", _box(0, 0, 0, 60, 40, 20)), "b.step", AnalyzeOptions())
    assert block.inside is None and "inside" not in block.model_dump()


def test_the_part_file_line_names_the_numbers() -> None:
    f = _facts(_tray())
    assert f is not None

    class _P:
        inside = f

    text = _inside(_P())  # type: ignore[arg-type]
    assert len(text) == 1
    line = text[0]
    assert "open toward +Z" in line and "× 34." in line and "16." in line
    assert "5 inside" in line and "1 on the back" in line


def test_no_inside_line_without_facts() -> None:
    class _P:
        inside = None

    assert _inside(_P()) == []  # type: ignore[arg-type]


def test_the_thin_wall_box_fixture_has_its_known_inside(analyses) -> None:  # type: ignore[no-untyped-def]
    """The fixture is 40 x 30 x 20 with 1.2 mm walls and floor, open on top: 37.6 x 27.6 x 18.8 inside."""
    part = analyses("thin_wall_box").report.parts[0]
    f = part.inside
    assert f is not None
    assert (f.inner_length_mm, f.inner_width_mm) == (
        pytest.approx(37.6, abs=0.3),
        pytest.approx(27.6, abs=0.3),
    )
    assert f.inner_depth_mm == pytest.approx(18.8, abs=0.1)
    assert f.floor_thickness_mm == pytest.approx(1.2, abs=0.1)
    assert f.side_wall_mm == pytest.approx(1.2, abs=0.2)
    assert f.free_volume_mm3 == pytest.approx(37.6 * 27.6 * 18.8, rel=0.03)
