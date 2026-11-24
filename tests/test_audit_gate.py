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
