# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T030: the batched point-to-surface check gives the same answers as the one-by-one check it replaced."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from stepscribe.geometry.pointdist import SurfaceGrid, sample_surface

EXPECTED = Path(__file__).parent / "fixtures" / "expected" / "symmetry.json"
TOL = 0.05


def _cube(size: float = 20.0) -> tuple[np.ndarray, np.ndarray]:
    v = np.array([[x, y, z] for x in (0, size) for y in (0, size) for z in (0, size)], dtype=float)
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
             (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]  # fmt: skip
    return v, np.array(faces)


def _one_by_one(grid: SurfaceGrid, pts: np.ndarray) -> tuple[bool, float]:
    """The function this one replaced: a loop over distance_within, stopping at the first miss."""
    worst = 0.0
    for p in pts:
        d = grid.distance_within(p)
        if d is None:
            return False, float("inf")
        worst = max(worst, d)
    return True, worst


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
@pytest.mark.parametrize("miss_fraction", [0.0, 0.02])
def test_all_within_matches_the_scalar_version(seed: int, miss_fraction: float) -> None:
    v, t = _cube()
    grid = SurfaceGrid(v, t, TOL)
    rng = np.random.RandomState(seed)
    pts = sample_surface(v, t, 400, seed)
    pts = pts + rng.uniform(
        -0.4 * TOL, 0.4 * TOL, pts.shape
    )  # near the surface, inside the tolerance
    n_miss = int(miss_fraction * len(pts))
    if n_miss:  # a few points well off the surface, anywhere in the list (also after the first 16)
        where = rng.choice(np.arange(20, len(pts)), n_miss, replace=False)
        pts[where] += 5 * TOL
    got = grid.all_within(pts)
    want = _one_by_one(grid, pts)
    assert got[0] == want[0] and got[1] == want[1]  # exact float equality, not approx
    assert got[0] is (n_miss == 0)


def test_a_miss_among_the_first_points_is_found_before_the_batches() -> None:
    v, t = _cube()
    grid = SurfaceGrid(v, t, TOL)
    pts = sample_surface(v, t, 200, 7)
    pts[3] += 10.0
    assert grid.all_within(pts) == (False, float("inf")) == _one_by_one(grid, pts)


def test_a_point_outside_every_cell_fails_in_a_batch() -> None:
    v, t = _cube()
    grid = SurfaceGrid(v, t, TOL)
    pts = sample_surface(v, t, 200, 7)
    pts[150] = [500.0, 500.0, 500.0]
    assert grid.all_within(pts) == (False, float("inf")) == _one_by_one(grid, pts)


@pytest.mark.parametrize(
    "name",
    [
        "plain_shaft",
        "belt_drive_gt2",
        "symmetric_bracket",
        "chiral_part",
        "hex_flange",
        "gear_pair_3to1",
    ],
)
def test_symmetry_result_is_unchanged(analyses, name: str) -> None:  # type: ignore[no-untyped-def]
    """Frozen from the code before the change (tests/fixtures/expected/symmetry.json): every field, every part."""
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))[name]
    report = analyses(name).report
    got = {
        p.name: json.loads(json.dumps(p.understanding.symmetry.model_dump()))
        for p in report.parts
        if p.understanding
    }
    assert got == expected
