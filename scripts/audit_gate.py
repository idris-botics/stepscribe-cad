#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Run pip-audit as a blocking check, with an ignore list that needs a reason and an expiry.

``audit-ignore.txt`` (next to pyproject.toml) holds one entry per line::

    PYSEC-2024-1234 | reason: the code path is not used here | expires: 2026-12-31

A blank line or a line starting with ``#`` is skipped. An entry with no reason, no valid date, or a date in the
past fails the check (so an ignore cannot be left behind). Everything else is passed to pip-audit as
``--ignore-vuln``.
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path

IGNORE_FILE = Path(__file__).resolve().parent.parent / "audit-ignore.txt"


def read_ignores(text: str, today: dt.date) -> tuple[list[str], list[str]]:
    """The vulnerability IDs to ignore and the problems found in the file."""
    ids: list[str] = []
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        fields = [f.strip() for f in line.split("|")]
        vuln = fields[0]
        reason = next((f[7:].strip() for f in fields[1:] if f.lower().startswith("reason:")), "")
        expires = next((f[8:].strip() for f in fields[1:] if f.lower().startswith("expires:")), "")
        if not vuln or " " in vuln:
            problems.append(f"line {number}: no vulnerability ID")
            continue
        if not reason:
            problems.append(f"line {number}: {vuln} has no reason")
            continue
        try:
            when = dt.date.fromisoformat(expires)
        except ValueError:
            problems.append(f"line {number}: {vuln} has no expiry date (expires: YYYY-MM-DD)")
            continue
        if when < today:
            problems.append(f"line {number}: the ignore of {vuln} expired on {when}")
            continue
        ids.append(vuln)
    return ids, problems


def main() -> int:
    text = IGNORE_FILE.read_text(encoding="utf-8") if IGNORE_FILE.is_file() else ""
    ids, problems = read_ignores(text, dt.date.today())
    if problems:
        for p in problems:
            print(f"audit-ignore.txt: {p}", file=sys.stderr)
        return 2
    cmd = [sys.executable, "-m", "pip_audit", "--skip-editable"]
    for vuln in ids:
        cmd += ["--ignore-vuln", vuln]
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
