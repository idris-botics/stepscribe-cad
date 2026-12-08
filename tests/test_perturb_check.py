# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""scripts/perturb_check.py: the perturbation turns degenerate eigenvectors and leaves the others alone."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).parent.parent / "scripts" / "perturb_check.py"
spec = importlib.util.spec_from_file_location("perturb_check", SCRIPT)
assert spec and spec.loader
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


def test_only_equal_values_are_a_degenerate_pair() -> None:
    assert pc.degenerate_pairs(np.array([1.0, 1.0, 3.0])) == [(0, 1)]
    assert pc.degenerate_pairs(np.array([1.0, 2.0, 3.0])) == []
    assert pc.degenerate_pairs(np.array([2.0, 2.0, 2.0])) == [(0, 1), (0, 2), (1, 2)]


def test_a_degenerate_pair_is_turned_by_the_angle_and_stays_orthonormal() -> None:
    v = np.eye(3)
    out = pc.rotate_degenerate(np.array([1.0, 1.0, 3.0]), v, 5e-6, rows=False)
    assert np.allclose(out[:, 2], v[:, 2])  # the non-degenerate vector is untouched
    assert abs(out[1, 0] - 5e-6) < 1e-12 or abs(out[1, 0] + 5e-6) < 1e-12
    assert np.allclose(out.T @ out, np.eye(3))


def test_without_a_degenerate_pair_nothing_changes() -> None:
    v = np.eye(3)
    assert np.array_equal(pc.rotate_degenerate(np.array([1.0, 2.0, 3.0]), v, 1e-3, rows=False), v)
    assert np.array_equal(pc.rotate_degenerate(np.array([1.0, 2.0, 3.0]), v, 1e-3, rows=True), v)
