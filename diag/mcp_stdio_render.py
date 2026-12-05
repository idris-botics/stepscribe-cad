"""Throwaway: start the real MCP server over stdio and call the tools that draw. Does the server survive?"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

from build123d import Box, Cylinder, Pos, export_step
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def main(tool: str, args: dict, cache: str, err) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "stepscribe", "mcp"],
        env={**os.environ, "STEPSCRIBE_CACHE": cache, **({} if os.environ.get("DIAG_INSTALLED") else {"PYTHONPATH": str(Path.cwd())})},
    )
    async with stdio_client(params, errlog=err) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await asyncio.wait_for(session.call_tool(tool, args), 240)
            kinds = [c.type for c in result.content]
            text = " ".join(getattr(c, "text", "") for c in result.content)[:200]
            print(f"{tool}: error={result.is_error} content={kinds} {text!r}", flush=True)
            again = await asyncio.wait_for(session.list_tools(), 60)
            print(f"{tool}: the server still answers ({len(again.tools)} tools)", flush=True)


tmp = Path(tempfile.mkdtemp())
step = tmp / "plate.step"
export_step(Box(60, 40, 5) - Pos(15, 0, 0) * Cylinder(3, 20), str(step))
for tool, args in (
    ("render_view", {"path": str(step)}),
    ("section", {"path": str(step), "plane": "z=1"}),
    ("get_questions", {"path": str(step)}),
):
    cache = str(tmp / f"cache_{tool}")
    log = tmp / f"{tool}.stderr"
    try:
        with log.open("w") as err:
            asyncio.run(asyncio.wait_for(main(tool, args, cache, err), 300))
    except BaseException as exc:  # noqa: BLE001
        print(f"{tool}: FAILED {type(exc).__name__}: {str(exc)[:300]}", flush=True)
        print("--- server stderr:", log.read_text(errors="replace")[-1500:])
        crash = Path(cache) / "mcp_crash.log"
        if crash.is_file():
            print("--- crash log:", crash.read_text(errors="replace")[:3000])
