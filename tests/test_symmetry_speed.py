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
# Seen against the frozen values (made on Windows): 5e-6 on a Windows CI runner and 6.3e-4 on Ubuntu (a mirror-plane
# normal of the body of revolution `plain_shaft`). 5e-3 is a rotation of 0.29 degrees on a unit vector, 8x the largest
# difference seen, and still far below the angles at which a different symmetry would be found.
FLOAT_NOISE = 5e-3


def _same(a: object, b: object) -> bool:
    """Equal, with numbers within FLOAT_NOISE; strings, keys, list lengths and booleans must match exactly."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= FLOAT_NOISE
    return a == b


def test_the_symmetry_comparison_is_exact_where_it_must_be() -> None:
    assert _same(
        {"x": [1.0, 2.0]}, {"x": [1.0 + 6.3e-4, 2.0]}
    )  # the largest difference seen between platforms
    assert not _same({"x": [1.0]}, {"x": [1.0 + 2e-2]})
    assert not _same({"x": 1.0}, {"y": 1.0})
    assert not _same([1.0], [1.0, 2.0])
    assert not _same({"c": True}, {"c": False})
    assert not _same({"d": "at least 2 mirror plane(s)"}, {"d": "2 mirror plane(s)"})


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
    # Numbers are compared to FLOAT_NOISE: the direction of a mirror plane of a body of revolution is any direction in a
    # plane (a degenerate eigenvalue), and the last digits of an eigenvector depend on the BLAS build of the machine.
    # Text, keys, list lengths and booleans stay exact.
    """Frozen from the code before the change (tests/fixtures/expected/symmetry.json): every field, every part."""
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))[name]
    report = analyses(name).report
    got = {
        p.name: json.loads(json.dumps(p.understanding.symmetry.model_dump()))
        for p in report.parts
        if p.understanding
    }
    assert _same(got, expected), f"{got} != {expected}"
