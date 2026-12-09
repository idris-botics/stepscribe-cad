# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""D8 / B5 item 3: properties of the generated corpus. What is found does not depend on where the model sits in space
or on the order its instances are written in. Examples are derandomized in CI (see ``tests/conftest.py``)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from build123d import Location
from hypothesis import given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent))

from corpus import plates, stacks  # noqa: E402

from stepscribe.analysis import AnalyzeOptions  # noqa: E402
from stepscribe.api import analyze_full  # noqa: E402

seeds = st.integers(min_value=1, max_value=5000)
shifts = st.tuples(*[st.floats(-500.0, 500.0, allow_nan=False, allow_infinity=False)] * 3)
turns = st.tuples(*[st.floats(-180.0, 180.0, allow_nan=False, allow_infinity=False)] * 3)


def _holes(path: Path) -> list[tuple[float, bool, float | None, float | None]]:
    """What a hole is, whatever its place: diameter, through, wall to the edge, wall to the next hole."""
    holes = analyze_full(path, AnalyzeOptions(understanding=False)).report.parts[0].holes
    return sorted(
        (
            round(h.diameter_mm, 2),
            h.is_through,
            None if h.edge_distance_mm is None else round(h.edge_distance_mm, 1),
            None if h.web_to_next_hole_mm is None else round(h.web_to_next_hole_mm, 1),
        )
        for h in holes
    )


@given(seed=seeds, shift=shifts, turn=turns)
def test_holes_do_not_depend_on_where_the_plate_is(
    seed: int, shift: tuple[float, float, float], turn: tuple[float, float, float]
) -> None:
    with tempfile.TemporaryDirectory() as d:
        home, truth = plates.make(seed, Path(d) / "home")
        moved, _ = plates.make(seed, Path(d) / "moved", place=Location(shift, turn))
        found = _holes(home)
        assert len(found) == len(truth["holes"])
        assert _holes(moved) == found


def _contacts(path: Path) -> list[tuple[str, float | None]]:
    asm = analyze_full(path, AnalyzeOptions(understanding=False)).report.assembly
    assert asm is not None
    return sorted(
        (
            c.kind,
            None if c.contact_area_mm2 is None else round(c.contact_area_mm2, 1),
        )
        for c in asm.contacts
    )


@given(seed=seeds)
def test_contacts_do_not_depend_on_the_order_of_the_instances(seed: int) -> None:
    with tempfile.TemporaryDirectory() as d:
        a, truth = stacks.make(seed, Path(d) / "a")
        b, _ = stacks.make(seed, Path(d) / "b", reverse=True)
        found = _contacts(a)
        assert found == _contacts(b)
        assert len(found) >= len(truth["pairs"]) - sum(p["gap_mm"] == 0.2 for p in truth["pairs"])
