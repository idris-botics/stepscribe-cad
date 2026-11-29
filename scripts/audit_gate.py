#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Run pip-audit as a blocking check, with an ignore list that needs a reason and an expiry.

``audit-ignore.txt`` (next to pyproject.toml) holds one entry per line::

    PYSEC-2024-1234 | reason: the code path is not used here | expires: 2026-12-31

A blank line or a line starting with ``#`` is skipped. An entry with no reason, no valid date, or a date in the
past fails the check (so an ignore cannot be left behind). Everything else is passed to pip-audit as
``--ignore-vuln``.

What is audited: by default a fresh virtual environment with no pip and no setuptools, into which the project is
installed with its extras (``--extras dev,mcp,llm``), so the packages audited are the ones the project resolves to and
nothing from the machine's preinstalled tools (the Python 3.11 runner image ships a setuptools with advisories the
project neither uses nor ships). ``--current`` audits the running environment as before.
"""

from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import sys
import tempfile
import venv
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


PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_EXTRAS = "dev,mcp,llm"


def audit_command(ignores: list[str], site_packages: Path | None) -> list[str]:
    """The pip-audit command line: the packages under *site_packages*, or the running environment when it is None."""
    cmd = [sys.executable, "-m", "pip_audit", "--skip-editable"]
    if site_packages is not None:
        cmd += ["--path", str(site_packages)]
    for vuln in ignores:
        cmd += ["--ignore-vuln", vuln]
    return cmd


def bare_venv(directory: Path) -> Path:
    """A virtual environment with nothing installed (no pip, no setuptools); the path of its python."""
    venv.EnvBuilder(with_pip=False, clear=True).create(directory)
    scripts = directory / ("Scripts" if sys.platform == "win32" else "bin")
    return scripts / ("python.exe" if sys.platform == "win32" else "python")


def site_packages_of(python: Path) -> Path:
    out = subprocess.check_output(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"], text=True
    )
    return Path(out.strip())


def install_project(python: Path, extras: str) -> None:
    """Install the project with its extras into the venv, using the running interpreter's pip."""
    target = f"{PROJECT}[{extras}]" if extras else str(PROJECT)
    subprocess.check_call([sys.executable, "-m", "pip", "--python", str(python), "install", target])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument(
        "--extras", default=DEFAULT_EXTRAS, help="extras installed into the fresh environment"
    )
    ap.add_argument(
        "--current", action="store_true", help="audit the running environment, not a fresh one"
    )
    args = ap.parse_args(argv)
    text = IGNORE_FILE.read_text(encoding="utf-8") if IGNORE_FILE.is_file() else ""
    ids, problems = read_ignores(text, dt.date.today())
    if problems:
        for p in problems:
            print(f"audit-ignore.txt: {p}", file=sys.stderr)
        return 2
    if args.current:
        return subprocess.call(audit_command(ids, None))
    with tempfile.TemporaryDirectory(prefix="stepscribe-audit-") as tmp:
        python = bare_venv(Path(tmp) / "venv")
        install_project(python, args.extras)
        print(f"auditing a fresh environment built from the project ({args.extras or 'no extras'})")
        return subprocess.call(audit_command(ids, site_packages_of(python)))


if __name__ == "__main__":
    raise SystemExit(main())
