#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The release gate: the tagged commit has a full-matrix CI run in which every macOS job ran and succeeded.

    python scripts/check_ci_gate.py <commit sha>        (needs the gh CLI, GH_TOKEN and GITHUB_REPOSITORY)

A pull-request run of ``ci.yml`` has no macOS job, so only a ``push`` or ``workflow_dispatch`` run counts. In such a
run there must be at least one macOS ``test`` job and one macOS ``robot`` job, and every macOS job must have the
conclusion ``success``: a skipped, cancelled or failed macOS job does not pass.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

FULL_MATRIX_EVENTS = ("push", "workflow_dispatch")
MACOS_KINDS = ("test (macos", "robot (macos")


def macos_problems(jobs: list[dict[str, Any]]) -> list[str]:
    """What is wrong with the macOS jobs of one run; an empty list means the run satisfies the gate."""
    macos = [j for j in jobs if "(macos" in str(j.get("name", ""))]
    problems = [
        f"no macOS {kind.split(' ')[0]} job in the run"
        for kind in MACOS_KINDS
        if not any(str(j.get("name", "")).startswith(kind) for j in macos)
    ]
    problems += [
        f"{j.get('name')}: {j.get('conclusion') or j.get('status')}"
        for j in macos
        if j.get("conclusion") != "success"
    ]
    return problems


def gate_problems(
    runs: list[dict[str, Any]], jobs_of: Callable[[int], list[dict[str, Any]]]
) -> list[str]:
    """Empty when some full-matrix run of the commit succeeded with every macOS job successful."""
    candidates = [
        r for r in runs if r.get("event") in FULL_MATRIX_EVENTS and r.get("conclusion") == "success"
    ]
    if not candidates:
        return ["no successful push or workflow_dispatch run of ci.yml for this commit"]
    notes: list[str] = []
    for run in candidates:
        found = macos_problems(jobs_of(int(run["databaseId"])))
        if not found:
            return []
        notes.append(f"run {run['databaseId']}: " + "; ".join(found))
    return notes


def _gh(*args: str) -> Any:
    done = subprocess.run(["gh", *args], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return json.loads(done.stdout)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    sha, repo = argv[1], os.environ.get("GITHUB_REPOSITORY", "")
    if not repo:
        print("GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 2

    def jobs_of(run_id: int) -> list[dict[str, Any]]:
        data = _gh(
            "api", "--paginate", "--slurp", f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"
        )
        return [job for page in data for job in page.get("jobs", [])]

    runs = _gh(
        "run", "list", "--workflow", "ci.yml", "--commit", sha, "--limit", "30",
        "--json", "databaseId,event,conclusion",
    )  # fmt: skip
    problems = gate_problems(runs, jobs_of)
    if problems:
        print(f"The release gate is not met for {sha}:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print(f"{sha}: a full-matrix CI run with every macOS job successful exists.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
