# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The worker memory estimate counts the holes of the busiest face, which the face count does not show."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from build123d import Box, Cylinder, Pos, export_step

from stepscribe import analysis as A
from stepscribe.geometry.occ_utils import most_inner_loops

GB = 1024**3


def _plate(columns: int, rows: int) -> Any:
    cuts = [
        Pos((i - (columns - 1) / 2) * 8, (j - (rows - 1) / 2) * 8, 0) * Cylinder(1.5, 12)
        for i in range(columns)
        for j in range(rows)
    ]
    return Box(columns * 8 + 8, rows * 8 + 8, 4) - cuts


def test_the_most_inner_loops_of_a_face_are_counted() -> None:
    assert most_inner_loops(Box(10, 10, 10).wrapped) == 0
    assert most_inner_loops(_plate(3, 4).wrapped) == 12
    blind = Box(40, 40, 6) - [Pos(x, 0, 2) * Cylinder(2, 4) for x in (-10, 0, 10)]
    assert most_inner_loops(blind.wrapped) == 3


@pytest.mark.parametrize("loops", [0, 1, 150, A.WORKER_FREE_LOOPS])
def test_ordinary_parts_are_estimated_as_before(loops: int) -> None:
    assert A.estimate_worker_mb(1000, loops) == A.estimate_worker_mb(1000) == 385.0


@pytest.mark.parametrize(
    ("faces", "loops", "measured_mb"), [(406, 400, 472), (606, 600, 686), (906, 900, 995)]
)
def test_the_estimate_covers_the_measured_peaks(faces: int, loops: int, measured_mb: int) -> None:
    estimate = A.estimate_worker_mb(faces, loops)
    assert measured_mb <= estimate <= 1.25 * measured_mb


def test_a_busy_face_gets_fewer_workers() -> None:
    free = 8 * GB
    plain = A.worker_count(40, max_faces=900, available_bytes=free, cpus=16, jobs=1)
    holed = A.worker_count(40, max_faces=900, available_bytes=free, cpus=16, jobs=1, max_loops=900)
    assert holed < plain
    assert A.may_split_bores(plain, 900, available_bytes=free, jobs=1)
    assert not A.may_split_bores(plain, 900, available_bytes=free, jobs=1, max_loops=900)


def test_the_analysis_tells_the_pool_about_the_busiest_face(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stepscribe import api

    seen: list[int] = []
    real = A.worker_choice

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["max_loops"])
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "worker_choice", spy)
    step = tmp_path / "plate.step"
    export_step(_plate(5, 3), str(step))
    api.analyze_full(step, A.AnalyzeOptions(no_timestamp=True))
    assert seen == [15]
