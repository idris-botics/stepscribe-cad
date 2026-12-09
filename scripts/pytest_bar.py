"""A pytest plugin that draws one progress bar instead of the dots.

    python scripts/run_tests.py -m "not slow"

Shows percent, tests done of total, failures so far, elapsed time and a rough time left. The usual
failure details and the final summary are printed as before. It only changes how progress looks:
no test is skipped, selected or reordered.
"""

from __future__ import annotations

import sys
import time
from typing import Any

WIDTH = 28
MIN_GAP_S = 0.25  # redraw at most this often on a terminal


def _clock(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    return f"{seconds // 60}:{seconds % 60:02d}"


class Bar:
    def __init__(self) -> None:
        self.total = 0
        self.done = 0
        self.failed = 0
        self.start = time.time()
        self.last_draw = 0.0
        self.last_pct = -1
        self.tty = sys.stdout.isatty()

    # -------------------------------------------------------------------- drawing
    def line(self) -> str:
        frac = self.done / self.total if self.total else 0.0
        filled = int(WIDTH * frac)
        elapsed = time.time() - self.start
        left = elapsed / frac - elapsed if frac > 0.02 else None
        eta = f"left ~{_clock(left)}" if left is not None else "left ?"
        return (
            f"[{'#' * filled}{'-' * (WIDTH - filled)}] {int(frac * 100):3d}%  "
            f"{self.done}/{self.total}  failed {self.failed}  "
            f"elapsed {_clock(elapsed)}  {eta}"
        )

    def draw(self, force: bool = False) -> None:
        now = time.time()
        if self.tty:
            if not force and now - self.last_draw < MIN_GAP_S:
                return
            sys.stdout.write("\r" + self.line() + " ")
            sys.stdout.flush()
        else:  # a log file: one line for every 5 percent
            pct = int(100 * self.done / self.total) if self.total else 0
            if not force and pct // 5 == self.last_pct // 5:
                return
            self.last_pct = pct
            sys.stdout.write(self.line() + "\n")
            sys.stdout.flush()
        self.last_draw = now

    # ---------------------------------------------------------------------- hooks
    def pytest_collection_finish(self, session: Any) -> None:
        self.total = len(session.items)
        self.start = time.time()
        self.draw(force=True)

    def pytest_report_teststatus(self, report: Any) -> Any:
        """No dot or letter per test: the bar replaces them (the summary still lists every failure)."""
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            return report.outcome, "", report.outcome.upper()
        return None

    def pytest_runtest_logreport(self, report: Any) -> None:
        counted = report.when == "call" or (report.when == "setup" and report.outcome != "passed")
        if not counted:
            return
        self.done += 1
        if report.outcome == "failed":
            self.failed += 1
        self.draw()

    def pytest_sessionfinish(self) -> None:
        self.draw(force=True)
        sys.stdout.write("\n")
        sys.stdout.flush()


def pytest_configure(config: Any) -> None:
    config.pluginmanager.register(Bar(), "stepscribe-progress-bar")
