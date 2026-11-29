# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T017: each hole knows the thinnest wall to another bore of the same part, and a thin web is a weak spot."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from build123d import Box, Cylinder, Pos, Rot, export_step

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import Analysis, analyze_full
from stepscribe.features.holes import _segment_distance


def _analyse(tmp: Path, name: str, shape) -> Analysis:  # type: ignore[no-untyped-def]
    path = tmp / f"{name}.step"
    export_step(shape, str(path))
    return analyze_full(path, AnalyzeOptions())


def _two_holes(gap: float):  # type: ignore[no-untyped-def]
    """Two dia 6 through holes, centres *gap* apart, in a 60 x 40 x 6 plate."""
    plate = Box(60, 40, 6)
    for x in (-gap / 2, gap / 2):
        plate = plate - Pos(x, 0, 0) * Cylinder(3, 8)
    return plate


def _webs(analysis: Analysis) -> list[float | None]:
    return [h.web_to_next_hole_mm for h in analysis.report.parts[0].holes]


def test_close_holes_have_a_web_of_half_a_millimetre(tmp_path: Path) -> None:
    a = _analyse(tmp_path, "close", _two_holes(6.5))
    assert _webs(a) == [pytest.approx(0.5, abs=0.01)] * 2


def test_far_holes_have_the_axis_distance_minus_the_radii(tmp_path: Path) -> None:
    a = _analyse(tmp_path, "far", _two_holes(20.0))
    assert _webs(a) == [pytest.approx(14.0, abs=0.01)] * 2


def test_bores_that_run_into_each_other_have_no_web_and_are_warned(tmp_path: Path) -> None:
    a = _analyse(tmp_path, "merged", _two_holes(4.0))
    holes = a.report.parts[0].holes
    assert len(holes) == 2
    assert [h.web_to_next_hole_mm for h in holes] == [0.0, 0.0]
    assert all(any("intersects another bore" in w for w in h.warnings) for h in holes)


def test_perpendicular_bores_that_do_not_meet_get_the_gap_between_the_cylinders(
    tmp_path: Path,
) -> None:
    block = Box(40, 40, 40)
    block = block - Cylinder(3, 50)  # along Z through the middle
    block = block - Pos(0, 15, 0) * Rot(Y=90) * Cylinder(3, 50)  # along X, 15 mm to the side
    a = _analyse(tmp_path, "cross", block)
    holes = a.report.parts[0].holes
    assert len(holes) == 2
    assert [h.web_to_next_hole_mm for h in holes] == [pytest.approx(9.0, abs=0.01)] * 2


def test_a_single_hole_has_no_field_at_all(tmp_path: Path) -> None:
    a = _analyse(tmp_path, "one", Box(60, 40, 6) - Cylinder(3, 8))
    hole = a.report.parts[0].holes[0]
    assert hole.web_to_next_hole_mm is None
    assert "web_to_next_hole_mm" not in hole.model_dump()
    assert (
        "web_to_next_hole_mm" not in json.loads(a.report.model_dump_json())["parts"][0]["holes"][0]
    )


def test_a_thin_web_is_a_weak_spot_that_cites_both_holes_and_a_wide_one_is_not(
    tmp_path: Path,
) -> None:
    def spots(gap: float, name: str) -> list:  # type: ignore[type-arg]
        a = _analyse(tmp_path, name, _two_holes(gap))
        u = a.report.understanding
        assert u is not None
        ids = [h.id for h in a.report.parts[0].holes]
        return [w for w in u.weak_spots if all(i in w.refs for i in ids) and "apart" in w.message]

    thin = spots(6.5, "thin")
    assert len(thin) == 1
    assert thin[0].category == "edge_distance" and "0.50 mm apart" in thin[0].message
    assert spots(20.0, "wide") == []


def test_an_old_report_without_the_field_still_loads(tmp_path: Path) -> None:
    from stepscribe.models.schema import Report

    a = _analyse(tmp_path, "old", _two_holes(20.0))
    data = json.loads(a.report.model_dump_json())
    for h in data["parts"][0]["holes"]:
        h.pop("web_to_next_hole_mm")
    assert Report.model_validate(data).parts[0].holes[0].web_to_next_hole_mm is None


@pytest.mark.parametrize(
    ("p0", "p1", "q0", "q1", "want"),
    [
        ((0, 0, 0), (10, 0, 0), (0, 5, 0), (10, 5, 0), 5.0),  # parallel
        ((0, 0, 0), (10, 0, 0), (5, 3, -2), (5, 3, 2), 3.0),  # crossing at a distance
        ((0, 0, 0), (10, 0, 0), (20, 0, 0), (30, 0, 0), 10.0),  # collinear, apart
        ((0, 0, 0), (0, 0, 0), (3, 4, 0), (3, 4, 9), 5.0),  # a point
    ],
)
def test_the_distance_between_two_segments(p0, p1, q0, q1, want) -> None:  # type: ignore[no-untyped-def]
    pts: Callable[[tuple[float, ...]], np.ndarray] = lambda p: np.array(p, dtype=float)  # noqa: E731
    assert _segment_distance(pts(p0), pts(p1), pts(q0), pts(q1)) == pytest.approx(want)
