# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The tools that draw, called the way a client calls them: over stdio, from a real server.

The other MCP tests call the tool functions directly, on the main thread. The server runs them on worker threads, and on
macOS drawing there ended the whole server (2.1.0). ``forced`` takes the macOS path on every platform.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from build123d import Box, Cylinder, Pos, export_step
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from test_mainthread import FORCED_SERVER, ROOT

TIMEOUT_S = 300


async def _session(
    params: StdioServerParameters, calls: list[tuple[str, dict[str, Any]]]
) -> list[Any]:
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            results = [await session.call_tool(name, args) for name, args in calls]
            assert (await session.list_tools()).tools, "the server stopped answering"
            return results


@pytest.mark.parametrize("path_taken", ["as_shipped", "forced"])
def test_the_drawing_tools_answer_with_pictures(path_taken: str, tmp_path: Path) -> None:
    step = tmp_path / "plate.step"
    export_step(Box(60, 40, 5) - Pos(15, 0, 0) * Cylinder(3, 20), str(step))
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "stepscribe", "mcp"] if path_taken == "as_shipped" else ["-c", FORCED_SERVER],
        env={**os.environ, "PYTHONPATH": str(ROOT), "STEPSCRIBE_CACHE": str(tmp_path / "cache")},
        cwd=str(tmp_path),
    )
    calls = [
        ("render_view", {"path": str(step)}),
        ("get_questions", {"path": str(step)}),
        ("export_pack", {"path_or_job_id": str(step)}),
        ("render_view", {"path": str(step), "view": "top"}),
    ]
    results = asyncio.run(asyncio.wait_for(_session(params, calls), TIMEOUT_S))
    for (name, _), result in zip(calls, results, strict=True):
        said = " ".join(getattr(c, "text", "") for c in result.content)
        assert not result.is_error, f"{name}: {said[:500]}"
        if name != "export_pack":
            assert "image" in [c.type for c in result.content], f"{name}: {said[:500]}"
    assert list(tmp_path.rglob("*.png")), "the export made no pictures"
