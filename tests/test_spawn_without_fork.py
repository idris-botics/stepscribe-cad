# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""On macOS the helper programs are started without ``fork`` (a process that has drawn off-screen can hang in it)."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest

from stepscribe import analysis, doctor, procutil
from stepscribe.render import raster


def test_only_macos_gets_other_arguments() -> None:
    assert procutil.spawn_kwargs("darwin") == {"close_fds": False}
    for platform in ("linux", "win32"):
        assert procutil.spawn_kwargs(platform) == {}


@pytest.mark.parametrize(("platform", "expected"), [("darwin", [False]), ("linux", [])])
def test_every_helper_started_from_an_analysing_process_passes_them(
    monkeypatch: pytest.MonkeyPatch, platform: str, expected: list[bool]
) -> None:
    """The memory query, the render check and the doctor's render check, on the named platform."""
    seen: list[dict[str, Any]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append(kwargs)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(subprocess, "run", fake_run)
    analysis._run_vm_stat([analysis.VM_STAT], timeout=1)
    raster.rendering_available.__wrapped__()  # past its cache: the call itself
    doctor.rendering_ok()
    assert len(seen) == 3
    for kwargs in seen:
        assert [v for k, v in kwargs.items() if k == "close_fds"] == expected


@pytest.mark.skipif(
    sys.platform != "darwin", reason="only on macOS: child processes must start without fork"
)
def test_on_macos_the_memory_query_does_not_fork(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_fork(*args: Any, **kwargs: Any) -> int:
        raise AssertionError("the helper was started with fork")

    if hasattr(subprocess, "_fork_exec"):  # Python 3.12 and later
        monkeypatch.setattr(subprocess, "_fork_exec", no_fork)
    else:
        monkeypatch.setattr(getattr(subprocess, "_posixsubprocess"), "fork_exec", no_fork)  # noqa: B009
    free = analysis.macos_available_bytes()
    assert free is not None and free > 0
    done = subprocess.run(
        [sys.executable, "-c", "pass"], capture_output=True, check=False, **procutil.spawn_kwargs()
    )
    assert done.returncode == 0
