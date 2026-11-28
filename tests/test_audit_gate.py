# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""D6: the audit ignore list needs a reason and an expiry; Python 3.14 is in the CI matrix."""

from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("audit_gate", ROOT / "scripts" / "audit_gate.py")
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)
TODAY = dt.date(2026, 11, 24)


def test_a_complete_entry_is_ignored() -> None:
    ids, problems = gate.read_ignores(
        "PYSEC-1 | reason: not reachable | expires: 2026-12-31\n# comment\n\n", TODAY
    )
    assert ids == ["PYSEC-1"] and problems == []


def test_an_entry_without_a_reason_fails() -> None:
    ids, problems = gate.read_ignores("PYSEC-1 | expires: 2026-12-31", TODAY)
    assert ids == [] and "no reason" in problems[0]


def test_an_entry_without_a_valid_date_fails() -> None:
    for line in ("PYSEC-1 | reason: x", "PYSEC-1 | reason: x | expires: soon"):
        ids, problems = gate.read_ignores(line, TODAY)
        assert ids == [] and "no expiry" in problems[0]


def test_an_expired_entry_fails() -> None:
    ids, problems = gate.read_ignores("PYSEC-1 | reason: x | expires: 2026-11-23", TODAY)
    assert ids == [] and "expired" in problems[0]


def test_the_shipped_ignore_list_is_valid() -> None:
    text = (ROOT / "audit-ignore.txt").read_text(encoding="utf-8")
    assert gate.read_ignores(text, dt.date.today())[1] == []


def test_ci_has_python_314_and_a_blocking_audit() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert ci.count('"3.14"') == 2
    assert "continue-on-error" not in ci
    assert ci.count("scripts/audit_gate.py") == 2
    assert "cron:" in (ROOT / ".github" / "workflows" / "audit.yml").read_text(encoding="utf-8")


def test_the_audit_command_covers_the_fresh_environment_only_when_given_one(tmp_path: Path) -> None:
    here = gate.audit_command(["PYSEC-1"], None)
    assert "--path" not in here and here[-2:] == ["--ignore-vuln", "PYSEC-1"]
    fresh = gate.audit_command(["PYSEC-1"], tmp_path / "site")
    assert fresh[fresh.index("--path") + 1] == str(tmp_path / "site")
    assert fresh[-2:] == ["--ignore-vuln", "PYSEC-1"]


def test_the_fresh_environment_holds_nothing_the_project_did_not_resolve(tmp_path: Path) -> None:
    """No pip and no setuptools: the machine's preinstalled tools cannot reach the audit."""
    python = gate.bare_venv(tmp_path / "venv")
    site = gate.site_packages_of(python)
    assert site.is_dir() and site.is_relative_to(tmp_path)
    assert [p.name for p in site.iterdir() if not p.name.startswith("__")] == []


def test_ci_audits_a_fresh_environment_not_the_runner_image() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "--current" not in ci  # the gate runs in its default, fresh, mode
    assert "setuptools" not in ci  # no workaround on the runner's own tools
    assert "--extras dev,robot" in ci and "--extras dev,mcp,llm" in ci
