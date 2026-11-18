"""A hole's edge distance is the wall left around its sides, not the gap below a drill-point tip."""

from __future__ import annotations

import pytest


def holes(analyses):  # type: ignore[no-untyped-def]
    part = analyses("tip_over_cavity").report.parts[0]
    flat = next(h for h in part.holes if h.axis.origin.x < 0)
    drilled = next(h for h in part.holes if h.axis.origin.x > 0)
    return flat, drilled


def test_the_fixture_has_the_two_hole_kinds(analyses) -> None:  # type: ignore[no-untyped-def]
    flat, drilled = holes(analyses)
    assert flat.bottom_type == "flat" and drilled.bottom_type == "drill_point"
    assert flat.diameter_mm == pytest.approx(6.0) and drilled.diameter_mm == pytest.approx(6.0)
    assert not flat.is_through and not drilled.is_through


def test_a_drill_point_tip_is_not_counted_as_the_edge(analyses) -> None:  # type: ignore[no-untyped-def]
    """The tip is 1.0 mm above the cavity ceiling, the shoulder rim 2.8 mm: the wall is 2.8 mm."""
    _flat, drilled = holes(analyses)
    assert drilled.edge_distance_mm == pytest.approx(2.8, abs=0.05)


def test_a_flat_bottom_is_still_measured_as_before(analyses) -> None:  # type: ignore[no-untyped-def]
    """A flat bottom's rim sits at the floor level, so the 0.8 mm of material under it is the answer."""
    flat, _drilled = holes(analyses)
    assert flat.edge_distance_mm == pytest.approx(0.8, abs=0.05)


def test_the_weak_spot_for_the_flat_hole_remains_and_names_the_measured_distance(analyses) -> None:  # type: ignore[no-untyped-def]
    u = analyses("tip_over_cavity").report.understanding
    assert u is not None
    spots = [w for w in u.weak_spots if w.category == "edge_distance"]
    assert spots and all(w.value is not None for w in spots)
    assert min(w.value for w in spots if w.value is not None) == pytest.approx(0.8, abs=0.05)


# ---------------------------------------------------------------- F007: a bore open to the edge
def _only_hole(analyses, name: str):  # type: ignore[no-untyped-def]
    holes = analyses(name).report.parts[0].holes
    assert len(holes) == 1, [h.id for h in holes]
    return holes[0]


def test_a_bore_open_to_the_edge_has_zero_edge_distance(analyses) -> None:  # type: ignore[no-untyped-def]
    """Centre 1 mm inside the side, radius 3: the wall is gone; it used to say 17 mm."""
    hole = _only_hole(analyses, "open_edge_hole")
    assert hole.edge_distance_mm == 0.0
    assert any("open to the edge" in w for w in hole.warnings), hole.warnings


def test_a_closed_bore_near_the_edge_is_unchanged(analyses) -> None:  # type: ignore[no-untyped-def]
    hole = _only_hole(analyses, "near_edge_hole")
    assert hole.edge_distance_mm == pytest.approx(2.0, abs=0.05)
    assert not any("open to the edge" in w for w in hole.warnings)


def test_an_open_bore_never_claims_a_wall_that_is_not_there(analyses) -> None:  # type: ignore[no-untyped-def]
    """The weak-spot rule treats an edge distance under open_edge_mm as a slot or notch (it does not
    flag it), so the 0 and the warning on the hole are what tell the reader. The old 17 mm must not
    come back in any weak spot."""
    u = analyses("open_edge_hole").report.understanding
    assert u is not None
    assert all(w.value in (None, 0.0) for w in u.weak_spots if w.category == "edge_distance")


def test_bores_that_meet_inside_a_block_are_not_called_open(analyses) -> None:  # type: ignore[no-untyped-def]
    holes = analyses("cross_drilled_block").report.parts[0].holes
    assert holes
    for h in holes:
        assert not any("open to the edge" in w for w in h.warnings), (h.id, h.warnings)
