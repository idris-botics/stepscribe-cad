# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Internal consistency checks over a finished result (T036): they read a report and find contradictions inside it."""

from stepscribe.verify.checks import (
    NOTE,
    CheckResult,
    check_report,
    load_result,
    run_checks,
)

__all__ = ["NOTE", "CheckResult", "check_report", "load_result", "run_checks"]
