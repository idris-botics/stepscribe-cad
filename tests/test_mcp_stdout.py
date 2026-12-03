# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T025 (V01): native OpenCASCADE messages must never reach the MCP server's stdout.

The server speaks JSON-RPC on stdout. A bad STEP file prints ``**** ERR StepFile ...`` from native code on the
command line; ``measure_distance`` analyses inside the server process, so the same text could land in the middle of
the protocol stream. This test runs the real server with plain pipes and checks that every stdout line is JSON and
that the session still works afterwards.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp.server.mcpserver")

TIMEOUT_S = 240


class Session:
    """The server as a child process; every raw stdout line is kept."""

    def __init__(self, cache: Path) -> None:
        env = {k: v for k, v in os.environ.items() if k != "STEPSCRIBE_HEADLESS"}
        env["STEPSCRIBE_CACHE"] = str(cache)
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "stepscribe", "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self.lines: list[bytes] = []
        self._replies: queue.Queue[bytes] = queue.Queue()
        self._next = 1
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.lines.append(line)
            self._replies.put(line)

    def _drain_stderr(self) -> None:
        assert self.proc.stderr is not None
        for _ in self.proc.stderr:  # never let a full stderr pipe stop the server
            pass

    def send(self, message: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Send a request and wait for the reply with its id."""
        rid = self._next
        self._next += 1
        self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        while True:
            line = self._replies.get(timeout=TIMEOUT_S)
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # a line that is not JSON: the test checks all lines at the end
            if isinstance(msg, dict) and msg.get("id") == rid:
                return msg

    def start(self) -> None:
        reply = self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "stdout-test", "version": "0"},
            },
        )
        assert "result" in reply, reply
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        return self.request("tools/call", {"name": tool, "arguments": arguments})

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def _is_error(reply: dict[str, Any]) -> bool:
    if "error" in reply:
        return True
    result = reply.get("result", {})
    return bool(result.get("isError"))


def test_a_bad_step_file_never_writes_to_the_protocol_stream(
    step_files: dict[str, Path], tmp_path: Path
) -> None:
    garbage = tmp_path / "garbage.step"
    garbage.write_text("this is not step", encoding="utf-8")
    truncated = tmp_path / "truncated.step"
    truncated.write_bytes(step_files["plate_4xM3"].read_bytes()[:3000])
    good = step_files["two_plates_assembly"]

    session = Session(tmp_path / "cache")
    try:
        session.start()
        for bad in (garbage, truncated):
            for tool, args in (
                ("measure_distance", {"path": str(bad), "a": "A", "b": "B"}),
                ("get_overview", {"path": str(bad)}),
            ):
                reply = session.call(tool, **args)
                assert "result" in reply or "error" in reply, reply
            # a file that cannot be read is an error result, never a crash or a silent success
            assert _is_error(session.call("measure_distance", path=str(bad), a="A", b="B"))
        # the session is still usable afterwards
        ok = session.call("measure_distance", path=str(good), a="BasePlate", b="TopPlate")
        assert not _is_error(ok), ok
    finally:
        session.close()

    assert session.lines, "the server said nothing"
    for line in session.lines:
        try:
            json.loads(line)
        except ValueError:
            pytest.fail(f"a line on the server's stdout is not JSON: {line[:200]!r}")
