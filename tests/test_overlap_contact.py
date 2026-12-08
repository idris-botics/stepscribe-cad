# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T003: two solids that run into each other are an "overlap", not "touches at an edge or point"."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from contact_truth_fixtures import (
    corner_touch,
    enclosed,
    face_to_face,
    overlap_2mm,
    press_fit,
    write,
)

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import Analysis, analyze_full
from stepscribe.models.schema import Report


def _analysis(tmp: Path, name: str, builder) -> Analysis:  # type: ignore[no-untyped-def]
    return analyze_full(write(name, tmp, builder), AnalyzeOptions(understanding=False))


@pytest.mark.parametrize(
    ("name", "builder"), [("overlap_2mm", overlap_2mm), ("enclosed", enclosed)]
)
def test_solids_that_run_into_each_other_are_an_overlap(tmp_path: Path, name: str, builder) -> None:  # type: ignore[no-untyped-def]
    asm = _analysis(tmp_path, name, builder).report.assembly
    assert asm is not None
    assert [c.kind for c in asm.contacts] == ["overlap"]
    c = asm.contacts[0]
    assert c.min_distance_mm == 0 and c.fit is None and c.contact_area_mm2 is None
    sentences = [r.sentence for r in asm.relations if r.predicate == "adjacent_to"]
    assert len(sentences) == 1
    assert "overlap" in sentences[0] and "edge or point" not in sentences[0]
    assert "--check-interference" in sentences[0]


def test_touching_faces_stay_a_planar_contact(tmp_path: Path) -> None:
    asm = _analysis(tmp_path, "face_to_face", face_to_face).report.assembly
    assert asm is not None
    assert [c.kind for c in asm.contacts] == ["planar_face"]
    assert asm.contacts[0].contact_area_mm2 == pytest.approx(400.0, rel=0.01)


def test_a_shared_corner_stays_edge_or_point(tmp_path: Path) -> None:
    asm = _analysis(tmp_path, "corner_touch", corner_touch).report.assembly
    assert asm is not None and [c.kind for c in asm.contacts] == ["edge_or_point"]


def test_a_press_fit_is_still_a_cylindrical_fit(tmp_path: Path) -> None:
    asm = _analysis(tmp_path, "press_fit", press_fit).report.assembly
    assert asm is not None
    assert [c.kind for c in asm.contacts] == ["cylindrical_fit"]
    assert asm.contacts[0].fit == "interference"


def test_an_old_report_with_edge_or_point_still_loads(tmp_path: Path) -> None:
    rep = _analysis(tmp_path, "corner_touch", corner_touch).report
    data = json.loads(rep.model_dump_json())
    assert data["assembly"]["contacts"][0]["kind"] == "edge_or_point"
    assert Report.model_validate(data).assembly is not None


def test_the_overlap_report_is_the_same_every_time(tmp_path: Path) -> None:
    seen = set()
    for i in range(3):
        asm = _analysis(tmp_path / str(i), "overlap_2mm", overlap_2mm).report.assembly
        assert asm is not None
        seen.add(json.dumps([c.model_dump(mode="json") for c in asm.contacts], sort_keys=True))
    assert len(seen) == 1
