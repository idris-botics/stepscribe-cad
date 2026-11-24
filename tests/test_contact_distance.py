"""The pair distance is computed once and equals the old constructor-plus-Perform result.

OCCT's BRepExtrema_DistShapeShape(shape1, shape2) already runs the (single-threaded) computation, so
the extra SetMultiThread/Perform that followed it repeated all the work. These tests pin that the
single computation gives the same distance, solution count and closest points, and that contacts
at the tolerance boundaries are classified as before.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from assembly_fixtures import Node, write_assembly
from build123d import Box, Location
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

from stepscribe import config
from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.assembly.contacts import _distance

TOL = config.CONTACT_TOL
GAPS = [0.0, TOL * 0.98, TOL, TOL * 1.02, 0.5, config.NEAR_MISS_MAX * 1.2]


def _pair(tmp: Path, gap: float) -> Path:
    plate = Box(20, 20, 5)
    root = Node(
        "Pair",
        children=[
            Node("Lower", "plate", Location()),
            Node("Upper", "plate", Location((0, 0, 5 + gap))),
        ],
    )
    return write_assembly(tmp / f"gap_{gap:.5f}.step", {"plate": plate}, root)


def _old_way(a, b):  # type: ignore[no-untyped-def]
    dss = BRepExtrema_DistShapeShape(a, b)
    dss.SetMultiThread(True)
    dss.Perform()
    return dss


def _points(dss) -> list[tuple[float, ...]]:  # type: ignore[no-untyped-def]
    out = []
    for i in range(1, dss.NbSolution() + 1):
        p, q = dss.PointOnShape1(i), dss.PointOnShape2(i)
        out.append(tuple(np.round([p.X(), p.Y(), p.Z(), q.X(), q.Y(), q.Z()], 9)))
    return out


@pytest.mark.parametrize("gap", GAPS)
def test_single_computation_equals_the_old_two_step_result(tmp_path: Path, gap: float) -> None:
    analysis = analyze_full(_pair(tmp_path, gap), AnalyzeOptions(understanding=False))
    from stepscribe.assembly import build_instances

    a, b = build_instances(analysis)[:2]
    old, new = _old_way(a.shape, b.shape), _distance(a.shape, b.shape)
    assert new.IsDone() and old.IsDone()
    assert new.Value() == old.Value()
    assert new.NbSolution() == old.NbSolution()
    assert _points(new) == _points(old)


@pytest.mark.parametrize("gap", GAPS)
def test_contact_kind_at_the_tolerance_boundaries(tmp_path: Path, gap: float) -> None:
    analysis = analyze_full(_pair(tmp_path, gap), AnalyzeOptions(understanding=False))
    from stepscribe.assembly import build_instances

    a, b = build_instances(analysis)[:2]
    old_distance = float(_old_way(a.shape, b.shape).Value())
    contacts = analysis.report.assembly.contacts  # type: ignore[union-attr]
    if old_distance >= config.NEAR_MISS_MAX:
        assert contacts == []
        return
    assert len(contacts) == 1
    touching = old_distance < TOL
    assert (contacts[0].kind != "near_miss") == touching
    assert contacts[0].min_distance_mm == pytest.approx(old_distance, abs=0)


# ---------------------------------------------------------------- T005: a small gap is still a planar contact
def _gap_contact(tmp: Path, gap: float, dx: float = 0.0):  # type: ignore[no-untyped-def]
    plate = Box(20, 20, 10)
    root = Node(
        "Pair",
        children=[
            Node("Lower", "plate", Location()),
            Node("Upper", "plate", Location((dx, 0, 10 + gap))),
        ],
    )
    path = write_assembly(tmp / f"g_{gap:.4f}_{dx:.1f}.step", {"plate": plate}, root)
    asm = analyze_full(path, AnalyzeOptions(understanding=False)).report.assembly
    assert asm is not None
    return asm


def test_parallel_faces_004_apart_are_a_planar_contact_with_the_gap_stated(tmp_path: Path) -> None:
    asm = _gap_contact(tmp_path, 0.04)
    assert [c.kind for c in asm.contacts] == ["planar_face"]
    c = asm.contacts[0]
    assert c.min_distance_mm == pytest.approx(0.04, abs=1e-6)
    assert c.contact_area_mm2 == pytest.approx(400.0, rel=0.01)
    sentence = next(r.sentence for r in asm.relations if r.predicate in ("rests_on", "adjacent_to"))
    assert "400.0 mm²" in sentence and "gap 0.04 mm" in sentence


def test_a_gap_above_the_tolerance_is_still_a_near_miss(tmp_path: Path) -> None:
    asm = _gap_contact(tmp_path, 0.06)
    assert [c.kind for c in asm.contacts] == ["near_miss"]


def test_a_zero_gap_planar_contact_is_unchanged_and_names_no_gap(tmp_path: Path) -> None:
    asm = _gap_contact(tmp_path, 0.0)
    assert [c.kind for c in asm.contacts] == ["planar_face"]
    assert asm.contacts[0].contact_area_mm2 == pytest.approx(400.0, rel=0.01)
    sentence = next(r.sentence for r in asm.relations if r.predicate in ("rests_on", "adjacent_to"))
    assert "gap" not in sentence


def test_faces_004_apart_that_do_not_overlap_in_projection_are_not_planar(tmp_path: Path) -> None:
    asm = _gap_contact(tmp_path, 0.04, dx=30.0)
    assert not [c for c in asm.contacts if c.kind == "planar_face"]
