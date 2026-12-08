"""U5: load paths, weak spots and stability."""

from __future__ import annotations

import math
from functools import cache

import numpy as np
import pytest

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.understanding.stability import convex_hull_2d, polygon_margin


@pytest.fixture(scope="module")
def dense(step_files):  # type: ignore[no-untyped-def]
    """Analyses with a known density (2.7 g/cm3) so masses and stability exist."""

    @cache
    def get(name: str):  # type: ignore[no-untyped-def]
        return analyze_full(step_files[name], AnalyzeOptions(density=2.7, no_timestamp=True))

    return get


def _spots(analysis, category):  # type: ignore[no-untyped-def]
    u = analysis.report.understanding
    assert u is not None
    return [w for w in u.weak_spots if w.category == category]


def test_hull_and_margin_helpers() -> None:
    pts = np.array([[0, 0], [10, 0], [10, 10], [0, 10], [5, 5], [3, 2]], dtype=float)
    hull = convex_hull_2d(pts)
    assert len(hull) == 4
    margin, outward = polygon_margin(hull, np.array([8.0, 5.0]))
    assert abs(margin - 2.0) < 1e-9 and abs(outward[0] - 1.0) < 1e-9
    assert polygon_margin(hull, np.array([12.0, 5.0]))[0] < 0


def test_tippy_mast_has_the_expected_tipping_angle(dense) -> None:  # type: ignore[no-untyped-def]
    a = dense("tippy_mast_robot")
    s = a.report.understanding.stability  # type: ignore[union-attr]
    assert s is not None
    base, mast = 100 * 100 * 10, 20 * 20 * 500
    x = (mast * 40) / (base + mast)
    z = (base * 5 + mast * 260) / (base + mast)
    expected = math.degrees(math.atan2(50 - x, z))
    assert abs(s.tipping_angle_deg - expected) < 0.5, (s.tipping_angle_deg, expected)  # type: ignore[operator]
    assert abs(s.center_of_mass.x - x) < 0.05 and abs(s.center_of_mass.z - z) < 0.05
    assert s.tipping_direction is not None and s.tipping_direction.x > 0.99
    (w,) = _spots(a, "tipping")
    assert w.severity == "high" and w.value is not None and w.value < 8.0
    assert "mass" in (w.depends_on_assumption or "")


def test_stability_needs_masses(analyses) -> None:  # type: ignore[no-untyped-def]
    assert analyses("tippy_mast_robot").report.understanding.stability is None  # type: ignore[union-attr]


def test_cantilever_shelf_is_flagged_with_numbers(dense) -> None:  # type: ignore[no-untyped-def]
    a = dense("cantilever_bracket_assembly")
    spots = _spots(a, "cantilever")
    assert len(spots) == 1
    w = spots[0]
    assert abs((w.value or 0) - math.hypot(95, 20) / 20) < 0.05 and w.threshold == 4.0
    assert "J001" in w.refs and "gusset" in (w.suggestion or "")
    paths = a.report.understanding.load_paths  # type: ignore[union-attr]
    payload = next(p for p in paths if p.path[0] == "INS002")
    assert payload.path[-1] == "INS001" and payload.fastener_count_min == 2
    assert payload.weakest_connection == "C002"


def test_single_screw_motor_mount(dense) -> None:  # type: ignore[no-untyped-def]
    a = dense("single_screw_motor_mount")
    spots = _spots(a, "single_fastener")
    assert len(spots) == 1 and spots[0].severity == "high"
    assert "INS003" in spots[0].refs and "J001" in spots[0].refs
    motor_path = next(p for p in a.report.understanding.load_paths if p.load_source == "INS003")  # type: ignore[union-attr]
    assert motor_path.fastener_count_min == 1


def test_short_screw_numbers(dense) -> None:  # type: ignore[no-untyped-def]
    (w,) = _spots(dense("short_screw_assembly"), "short_screw")
    assert w.value == pytest.approx(10.0, abs=0.05) and w.threshold == pytest.approx(12.4, abs=0.05)
    assert "M3 x 14" in (w.suggestion or "")


def test_thin_printed_bracket(step_files) -> None:  # type: ignore[no-untyped-def]
    """The bracket is declared FDM: a guess below the guideline floor gives no process-specific guideline."""
    opts = AnalyzeOptions(no_timestamp=True)
    opts.extra["default_process"] = "fdm_3d_printed"
    a = analyze_full(step_files["thin_printed_bracket"], opts)
    (wall,) = _spots(a, "thin_wall")
    assert wall.value == pytest.approx(0.6, abs=0.02) and wall.threshold == 0.8
    assert wall.depends_on_assumption is None and "twice the nozzle diameter" in wall.message
    assert "[process: fdm 3d printed, declared]" in wall.message
    (edge,) = _spots(a, "edge_distance")
    assert edge.value == pytest.approx(1.0, abs=0.05) and edge.threshold == pytest.approx(8.0)
    bend = _spots(a, "unfilleted_bend")
    assert len(bend) == 1 and "fillet" in (bend[0].suggestion or "")
    ids = [w.id for w in a.report.understanding.weak_spots]  # type: ignore[union-attr]
    assert ids == [f"W{i:03d}" for i in range(1, len(ids) + 1)]


def test_user_process_changes_the_threshold(step_files) -> None:  # type: ignore[no-untyped-def]
    opts = AnalyzeOptions(no_timestamp=True)
    opts.extra["default_process"] = "cnc_milled"
    a = analyze_full(step_files["thin_printed_bracket"], opts)
    (edge,) = _spots(a, "edge_distance")
    assert edge.threshold == pytest.approx(6.0) and edge.depends_on_assumption is None
    assert not _spots(a, "unfilleted_bend")  # sharp corners only matter for printed brackets


def test_floating_part_is_a_weak_spot(analyses) -> None:  # type: ignore[no-untyped-def]
    (w,) = _spots(analyses("floating_part_assembly"), "floating_part")
    assert w.severity == "high" and "INS002" in w.refs


def test_plain_assemblies_have_no_false_alarms(analyses) -> None:  # type: ignore[no-untyped-def]
    for name in ("two_link_arm", "linear_slide", "wheeled_base"):
        u = analyses(name).report.understanding
        assert u is not None
        assert not [
            w
            for w in u.weak_spots
            if w.category in ("floating_part", "single_fastener", "cantilever")
        ]


# ------------------------------------------------------------------------------ T022: a centre bore has no edge to move away from
def _single_part(tmp_path, shape, name: str):  # type: ignore[no-untyped-def]
    from build123d import export_step

    path = tmp_path / f"{name}.step"
    export_step(shape, str(path))
    return analyze_full(path, AnalyzeOptions(no_timestamp=True))


def test_a_hub_bore_is_not_an_edge_distance_problem(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from build123d import Cylinder

    a = _single_part(tmp_path, Cylinder(15, 10) - Cylinder(4, 12), "hub")
    assert (
        len(a.report.parts[0].holes) == 1
    )  # the bore is found, and it is thin-walled for its size
    assert _spots(a, "edge_distance") == []


def test_an_off_centre_hole_in_a_disc_still_is(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from build123d import Cylinder, Pos

    a = _single_part(tmp_path, Cylinder(15, 10) - Pos(12, 0, 0) * Cylinder(2, 12), "disc")
    assert len(_spots(a, "edge_distance")) == 1


def test_a_centre_bore_does_not_hide_an_off_centre_hole_of_the_same_size(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from build123d import Cylinder, Pos

    shape = Cylinder(15, 10) - Cylinder(2, 12) - Pos(12, 0, 0) * Cylinder(2, 12)
    a = _single_part(tmp_path, shape, "both")
    (edge,) = _spots(a, "edge_distance")
    holes = {h.id: h for h in a.report.parts[0].holes}
    off_centre = next(h for h in holes.values() if abs(h.axis.origin.x) > 1)
    assert (
        off_centre.id in edge.refs and len(edge.refs) == 2
    )  # the part and the off-centre hole only


def test_wheels_and_pulleys_get_no_edge_distance_spot(analyses) -> None:  # type: ignore[no-untyped-def]
    a = analyses("mini_mobile_manipulator")
    cited = {
        p.name
        for w in a.report.understanding.weak_spots  # type: ignore[union-attr]
        if w.category == "edge_distance"
        for p in a.report.parts
        if p.id in w.refs
    }
    assert not cited & {"Wheel", "PulleySmall"}, cited


# ------------------------------------------------------------------------------ T064: a frame whose joints are not modelled
def test_a_part_that_touches_another_is_info_and_one_that_floats_is_high(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from assembly_fixtures import Node, write_assembly
    from build123d import Box, Location, Pos

    protos = {"Base": Box(100, 100, 10), "Tube": Box(10, 10, 60), "Far": Box(20, 20, 20)}
    root = Node(
        "frame",
        children=[
            Node("Base", "Base", Location()),
            Node("Corner", "Tube", Pos(55, 55, 35)),  # touches the base at one vertical edge only
            Node("Far", "Far", Pos(300, 0, 10)),  # touches nothing
            Node("Gap", "Tube", Pos(60, 0, 35)),  # 5 mm from the base
            Node("Standing", "Tube", Pos(0, 0, 35)),  # stands on the base: a planar rest
        ],
    )
    a = analyze_full(write_assembly(tmp_path / "frame.step", protos, root), AnalyzeOptions())
    asm = a.report.assembly
    assert asm is not None
    ids = {i.path.split("/")[-1]: i.id for i in asm.instances}
    spots = {w.refs[0]: w for w in _spots(a, "floating_part")}
    assert spots[ids["Corner"]].severity == "info" and "touches" in spots[ids["Corner"]].message
    assert "weld" in spots[ids["Corner"]].message
    for name in ("Far", "Gap"):
        assert spots[ids[name]].severity == "high", name
        assert "touches no other part" in spots[ids[name]].message
    assert ids["Standing"] not in spots
