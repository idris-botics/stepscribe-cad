# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Drawing is carried to the main thread where the platform needs it (macOS).

The path is forced on every platform here: these tests need no drawing, only threads.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

from stepscribe import mainthread
from stepscribe.render import raster

ROOT = Path(__file__).parent.parent
FORCED_SERVER = (
    "from stepscribe import mainthread\n"
    "mainthread.needed = lambda platform=None: True\n"
    "from stepscribe.mcp import server\n"
    "server.main()\n"
)


@pytest.fixture
def forced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mainthread, "needed", lambda platform=None: True)


def test_only_macos_needs_the_main_thread() -> None:
    assert mainthread.needed("darwin")
    assert not mainthread.needed("linux") and not mainthread.needed("win32")


def test_other_platforms_run_the_work_where_it_is_asked_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mainthread, "needed", lambda platform=None: False)
    seen: list[threading.Thread] = []
    mainthread.serve_beside(lambda: seen.append(mainthread.call(threading.current_thread)))
    assert seen == [threading.current_thread()]


def test_work_asked_for_beside_the_main_thread_is_done_on_it(forced: None) -> None:
    got: dict[str, object] = {}

    def server() -> None:
        got["server"] = threading.current_thread()
        got["work"] = mainthread.call(threading.current_thread)
        workers = [
            threading.Thread(
                target=lambda i=i: got.__setitem__(f"w{i}", mainthread.call(lambda i=i: i * i))
            )
            for i in range(8)
        ]
        for w in workers:
            w.start()
        for w in workers:
            w.join(30)
        with pytest.raises(KeyError, match="no such thing"):
            mainthread.call(lambda: {}["no such thing"])
        got["after the error"] = mainthread.call(lambda: "still taking work")

    mainthread.serve_beside(server)
    assert got["server"] is not threading.main_thread()
    assert got["work"] is threading.main_thread()
    assert [got[f"w{i}"] for i in range(8)] == [i * i for i in range(8)]
    assert got["after the error"] == "still taking work"


def test_the_servers_own_error_reaches_the_caller(forced: None) -> None:
    def server() -> None:
        raise OSError("the transport broke")

    with pytest.raises(OSError, match="the transport broke"):
        mainthread.serve_beside(server)


def test_a_side_thread_with_nothing_serving_gets_an_error_not_a_crash(forced: None) -> None:
    got: list[BaseException] = []

    def ask() -> None:
        try:
            mainthread.call(lambda: 1)
        except mainthread.NoMainThread as exc:
            got.append(exc)

    worker = threading.Thread(target=ask)
    worker.start()
    worker.join(30)
    assert len(got) == 1 and "main thread" in str(got[0])
    assert mainthread.call(lambda: 2) == 2  # the main thread itself just does the work


def test_a_stop_while_working_frees_the_thread_that_waits(forced: None) -> None:
    got: list[str] = []
    waiting = threading.Event()

    def stop() -> None:
        raise SystemExit(143)  # what the SIGTERM handler does, arriving while the main thread works

    def server() -> None:
        try:
            mainthread.call(stop)
        except mainthread.NoMainThread as exc:
            got.append(str(exc))
        waiting.set()

    with pytest.raises(SystemExit):
        mainthread.serve_beside(server)
    assert waiting.wait(30) and got == ["the program is stopping"]


def test_drawing_from_a_side_thread_without_a_server_is_reported_as_unavailable(
    forced: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(raster, "vtk_available", lambda: True)  # VTK, which needs the main thread
    got: list[BaseException] = []

    def draw() -> None:
        try:
            raster.render_scene([], raster.CameraSpec(np.ones(3), np.zeros(3), np.eye(3)[2], 1.0))
        except raster.RenderUnavailable as exc:
            got.append(exc)

    worker = threading.Thread(target=draw)
    worker.start()
    worker.join(30)
    assert len(got) == 1 and "main thread" in str(got[0])


def _server(tmp_path: Path) -> subprocess.Popen[bytes]:
    env = {**os.environ, "PYTHONPATH": str(ROOT), "STEPSCRIBE_CACHE": str(tmp_path / "cache")}
    return subprocess.Popen(
        [sys.executable, "-c", FORCED_SERVER],
        env=env,
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


INITIALIZE = (
    b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18",'
    b'"capabilities":{},"clientInfo":{"name":"test","version":"1"}}}\n'
)


def test_the_server_beside_the_main_thread_ends_when_its_input_ends(tmp_path: Path) -> None:
    proc = _server(tmp_path)
    try:
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(INITIALIZE)
        proc.stdin.flush()
        assert b'"serverInfo"' in proc.stdout.readline()
        _out, err = proc.communicate(timeout=60)  # closes its input
    finally:
        proc.kill()
    assert proc.returncode == 0, err[-2000:]


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX signals")
def test_the_server_beside_the_main_thread_ends_on_sigterm(tmp_path: Path) -> None:
    proc = _server(tmp_path)
    try:
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(INITIALIZE)
        proc.stdin.flush()
        assert b'"serverInfo"' in proc.stdout.readline()
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)
    finally:
        proc.kill()
    assert proc.returncode is not None and proc.returncode != -signal.SIGKILL
