# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The release gate (scripts/check_ci_gate.py): macOS jobs must have run and succeeded on the tagged commit."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).parent.parent / "scripts" / "check_ci_gate.py"
spec = importlib.util.spec_from_file_location("check_ci_gate", SCRIPT)
assert spec and spec.loader
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def _job(name: str, conclusion: str = "success") -> dict[str, Any]:
    return {"name": name, "conclusion": conclusion, "status": "completed"}


GOOD = [
    _job("test (ubuntu-latest, 3.12)"),
    _job("test (macos-latest, 3.12)"),
    _job("robot (macos-latest, 3.12)"),
    _job("isolated-build"),
]


def _run(rid: int, event: str = "workflow_dispatch", conclusion: str = "success") -> dict[str, Any]:
    return {"databaseId": rid, "event": event, "conclusion": conclusion}


def test_a_full_matrix_run_with_green_macos_passes() -> None:
    assert gate.gate_problems([_run(1)], lambda _id: GOOD) == []
    assert gate.gate_problems([_run(1, "push")], lambda _id: GOOD) == []


def test_a_pull_request_run_never_counts() -> None:
    problems = gate.gate_problems([_run(1, "pull_request")], lambda _id: GOOD)
    assert problems and "no successful push or workflow_dispatch run" in problems[0]


def test_a_skipped_macos_job_does_not_pass() -> None:
    jobs = [*GOOD[:1], _job("test (macos-latest, 3.12)", "skipped"), *GOOD[2:]]
    problems = gate.gate_problems([_run(1)], lambda _id: jobs)
    assert any("test (macos-latest, 3.12): skipped" in p for p in problems)


def test_a_failed_or_cancelled_macos_job_does_not_pass() -> None:
    for state in ("failure", "cancelled", "neutral"):
        jobs = [*GOOD[:2], _job("robot (macos-latest, 3.12)", state), GOOD[3]]
        assert gate.gate_problems([_run(1)], lambda _id, j=jobs: j), state


def test_a_run_with_no_macos_jobs_does_not_pass() -> None:
    jobs = [j for j in GOOD if "macos" not in j["name"]]
    problems = gate.gate_problems([_run(1)], lambda _id: jobs)
    assert any("no macOS test job" in p for p in problems)
    assert any("no macOS robot job" in p for p in problems)


def test_a_failed_run_does_not_count_even_if_its_macos_jobs_passed() -> None:
    assert gate.gate_problems([_run(1, conclusion="failure")], lambda _id: GOOD)


def test_any_one_good_run_is_enough() -> None:
    bad = [_job("test (macos-latest, 3.12)", "skipped"), _job("robot (macos-latest, 3.12)")]
    jobs = {1: bad, 2: GOOD}
    assert gate.gate_problems([_run(1), _run(2)], lambda rid: jobs[rid]) == []
