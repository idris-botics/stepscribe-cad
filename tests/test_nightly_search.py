# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Phase 3, item 12: the nightly property search runs new random examples, and its workflow never blocks a pull request."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

TESTS = Path(__file__).parent
WORKFLOW = TESTS.parent / ".github" / "workflows" / "nightly.yml"


def test_the_search_profile_is_random_even_where_ci_is_set() -> None:
    """Hypothesis derandomizes by itself when ``CI`` is set; a search that inherits that repeats the same examples."""
    code = (
        "import sys; sys.path.insert(0, '.'); import conftest; from hypothesis import settings; "
        "s = settings.get_profile('search'); c = settings.get_profile('ci'); "
        "print(s.derandomize, s.max_examples, c.derandomize)"
    )
    env = {**os.environ, "CI": "1", "PYTHONPATH": os.pathsep.join([str(TESTS.parent), str(TESTS)])}
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=TESTS, env=env, capture_output=True, text=True, check=True
    )
    assert out.stdout.split()[-3:] == ["False", "60", "True"], out.stdout


def _workflow() -> dict[str, Any]:
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_the_nightly_workflow_runs_only_on_a_schedule_or_by_hand() -> None:
    triggers = _workflow()[True]  # YAML 1.1 reads the key "on" as true
    assert set(triggers) == {"schedule", "workflow_dispatch"}  # never on a pull request or a push


def test_the_nightly_job_searches_randomly_and_keeps_what_failed() -> None:
    steps = _workflow()["jobs"]["search"]["steps"]
    runs = " ".join(s.get("run", "") for s in steps)
    assert "--hypothesis-profile=search" in runs and "tee search.log" in runs
    upload = next(s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact@"))
    assert upload["if"] == "failure()"
    assert "search.log" in upload["with"]["path"] and ".hypothesis" in upload["with"]["path"]
    assert upload["with"]["include-hidden-files"] is True  # .hypothesis starts with a dot
