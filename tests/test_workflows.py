# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T034: the workflow files pin their actions, limit the token, and cap how long a job may run."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).parent.parent / ".github" / "workflows"
OURS = [
    "ci.yml",
    "release.yml",
    "audit.yml",
    "nightly.yml",
]  # cla.yml is the owner's and is not checked here
SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def _load(name: str) -> dict:  # type: ignore[type-arg]
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def test_every_third_party_action_is_pinned_to_a_commit() -> None:
    for name in OURS:
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE)
        assert uses, name
        unpinned = [u for u in uses if not SHA.match(u)]
        assert not unpinned, (name, unpinned)
        for line in text.splitlines():
            if "uses:" in line:
                assert re.search(r"#\s*v\d", line), (
                    f"{name}: the pin has no version comment: {line.strip()}"
                )


def test_the_token_is_read_only_unless_a_job_says_otherwise() -> None:
    for name in OURS:
        assert _load(name)["permissions"] == {"contents": "read"}, name


def test_long_jobs_have_a_time_limit() -> None:
    ci = _load("ci.yml")["jobs"]
    # macOS test jobs took 85 to 91 minutes in green runs, so they get 180; everything else 90
    assert ci["test"]["timeout-minutes"] == "${{ matrix.os == 'macos-latest' && 180 || 90 }}"
    assert ci["robot"]["timeout-minutes"] == 90
    assert _load("release.yml")["jobs"]["test"]["timeout-minutes"] == 90
    assert _load("audit.yml")["jobs"]["audit"]["timeout-minutes"] <= 90


def test_a_release_runs_what_ci_runs_and_needs_a_green_ci_run_of_the_commit() -> None:
    steps = _load("release.yml")["jobs"]["test"]["steps"]
    runs = [s.get("run", "") for s in steps]
    assert "ruff check ." in runs and "ruff format --check ." in runs
    # the gate is a script with its own tests (tests/test_ci_gate.py): macOS jobs must have run and succeeded
    assert any("scripts/check_ci_gate.py" in r and "$GITHUB_SHA" in r for r in runs)
    assert _load("release.yml")["jobs"]["test"]["permissions"]["actions"] == "read"


def test_every_job_has_a_time_limit() -> None:
    """Long jobs 90 minutes (macOS test jobs 180); the short ones 15 (about 3x the longest observed run, 15 minute floor)."""
    for name in OURS:
        for job, spec in _load(name)["jobs"].items():
            numbers = [int(n) for n in re.findall(r"\d+", str(spec["timeout-minutes"]))]
            assert numbers and 15 <= min(numbers) and max(numbers) <= 180, (name, job)
            if not isinstance(spec["timeout-minutes"], str):
                assert numbers[0] <= 90, (name, job)  # only the macOS expression may go above 90


@pytest.mark.parametrize(
    ("tag", "candidate"),
    [
        ("v2.2.0", False),
        ("v2.1.1", False),
        ("v10.0.0.post1", False),
        ("v2.2.0rc1", True),
        ("v2.2.0a1", True),
        ("v2.2.0b2", True),
        ("v2.2.0.dev3", True),
    ],
)
def test_a_candidate_tag_makes_a_github_pre_release(tag: str, candidate: bool) -> None:
    steps = _load("release.yml")["jobs"]["github-release"]["steps"]
    (rule,) = [s["with"]["prerelease"] for s in steps if "prerelease" in s.get("with", {})]
    terms = rule.removeprefix("${{").removesuffix("}}").split("||")
    found = [re.fullmatch(r"\s*contains\(github\.ref_name, '(\w+)'\)\s*", t) for t in terms]
    assert all(found), (
        rule
    )  # nothing but these terms: the test evaluates the rule GitHub will evaluate
    assert any(m.group(1) in tag for m in found if m) is candidate
