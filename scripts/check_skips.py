# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Fail CI if a test was skipped for a reason that is not expected on this OS.

    pytest --junitxml=junit.xml && python scripts/check_skips.py junit.xml

The POSIX-only tests (private cache permissions, symlink refusal, process groups) may be skipped
on Windows only; the Windows-only tests (real shortcut, console handler) everywhere else. A skip
anywhere they must run means the check silently stopped running. The tests of the optional robot
libraries may be skipped where the extra is not installed, but never in the `robot` job
(``STEPSCRIBE_REQUIRE_ROBOT=1``).
"""

from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path  # noqa: S405 - our own pytest output

# yourdfpy is not part of the robot extra: its one test runs only where the user installed it.
EVERYWHERE = (
    "the claude CLI is not installed",
    "yourdfpy is not installed (optional: install it yourself)",
)
WINDOWS_ONLY = (
    "POSIX permissions",
    "needs symlinks",
    "POSIX process groups",
    "needs POSIX signals",
)
NO_GL = ("off-screen rendering is not available on this machine",)  # bare macOS / Windows VMs
NOT_MACOS = (
    "only on macOS: it reads the real vm_stat",  # the macOS memory query
    "only on macOS: child processes must start without fork",  # tests/test_spawn_without_fork.py
    "only on macOS: the memory kept by drawing",  # tests/test_render_window_reuse.py
)
NOT_LINUX = (
    "only on Linux: it reads the real /proc/meminfo",
)  # the one test of the Linux memory query
NOT_WINDOWS = ("needs Windows PowerShell", "Windows console API")  # the Windows-only tests
# The tests of the optional robot libraries. The `robot` CI job sets STEPSCRIBE_REQUIRE_ROBOT=1,
# and there a skip for this reason is a failure: the job exists to run them.
ROBOT_EXTRA = ("the robot extra is not installed",)

ALLOWED: dict[str, tuple[str, ...]] = {
    "linux": EVERYWHERE
    + NOT_WINDOWS
    + NOT_MACOS,  # xvfb provides OpenGL, so rendering tests must run
    "darwin": EVERYWHERE + NOT_WINDOWS + NO_GL + NOT_LINUX,
    "win32": EVERYWHERE + WINDOWS_ONLY + NO_GL + NOT_MACOS + NOT_LINUX,
}


def unexpected_skips(junit_xml: str, platform: str) -> list[str]:
    """``test id: reason`` for every skipped test whose reason is not allowed on *platform*."""
    allowed = ALLOWED.get(platform, EVERYWHERE)
    if not os.environ.get("STEPSCRIBE_REQUIRE_ROBOT"):
        allowed = allowed + ROBOT_EXTRA
    bad: list[str] = []
    for case in ET.parse(junit_xml).iter("testcase"):  # noqa: S314
        for skipped in case.findall("skipped"):
            reason = skipped.get("message", "")
            if not any(a in reason for a in allowed):
                bad.append(f"{case.get('classname')}::{case.get('name')}: {reason}")
    return bad


# Picture-drawing tests that must RUN on Linux, where xvfb provides OpenGL. They are on the skip list of tests/conftest.py
# (RENDER_TESTS) for machines without OpenGL; here a missing or skipped one is a failure, so a rename, a deselection or a
# renderer that stopped working on the Linux runner cannot hide behind that list.
MUST_RUN_ON_LINUX = (
    "test_detail_view_scale_is_fixed_by_the_feature",
    "test_detail_view_marks_scale_and_dimensions",
    "test_detail_views_are_capped_and_listed",
    "test_detail_view_is_deterministic",
    "test_only_the_chosen_groups_are_written",
    "test_dimensions_gives_the_drawing_and_the_text",
    "test_an_opened_picture_of_two_stacked_plates",
    "test_the_below_sheet_is_made_for_a_part",
    "test_the_cut_sheet_is_drawn_and_captioned",
)


def missing_must_run(junit_xml: str, platform: str) -> list[str]:
    """The MUST_RUN_ON_LINUX tests that are absent from the report or were skipped, on Linux only."""
    if platform != "linux":
        return []
    state: dict[str, str] = {}
    for case in ET.parse(junit_xml).iter("testcase"):  # noqa: S314
        state[case.get("name", "")] = "skipped" if case.findall("skipped") else "ran"
    return [
        f"{name}: {'not in the report' if name not in state else 'skipped'}"
        for name in MUST_RUN_ON_LINUX
        if state.get(name) != "ran"
    ]


def skips_by_reason(junit_xml: str) -> dict[str, int]:
    """How many tests were skipped for each reason (printed so the CI log shows what was skipped and why)."""
    counts: dict[str, int] = {}
    for case in ET.parse(junit_xml).iter("testcase"):  # noqa: S314
        for skipped in case.findall("skipped"):
            reason = skipped.get("message", "")
            counts[reason] = counts.get(reason, 0) + 1
    return counts


FULL_SUITE_FLAG = "--require-picture-tests"


def main(argv: list[str], platform: str | None = None) -> int:
    """``check_skips.py [junit.xml] [--require-picture-tests]``.

    The flag is for the jobs that run the whole suite: on Linux it also requires the MUST_RUN_ON_LINUX tests to be in the
    report. The robot job runs two test files only, so it does not pass it. *platform* is for tests; it defaults to the
    machine's own.
    """
    platform = platform or sys.platform
    args = [a for a in argv[1:] if a != FULL_SUITE_FLAG]
    path = args[0] if args else "junit.xml"
    if not Path(path).is_file():
        print(f"{path} was not written: pytest did not run to the end, see the failure above.")
        return 1
    bad = unexpected_skips(path, platform)
    for line in bad:
        print("unexpected skip:", line)
    absent = missing_must_run(path, platform) if FULL_SUITE_FLAG in argv else []
    for line in absent:
        print("must run on Linux:", line)
    for reason, n in sorted(skips_by_reason(path).items()):
        print(f"skipped on {platform}: {n} x {reason}")
    if bad or absent:
        print(
            f"{len(bad)} unexpected skip(s), {len(absent)} test(s) that must run did not on {platform}."
        )
        return 1
    print(f"All skips are expected on {platform}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
