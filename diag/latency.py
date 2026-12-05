"""Measure three designs for the macOS drawing fix. Run with cwd = the worktree.

baseline: tools on worker threads, drawing there (what ships; crashes on macOS)
A: tools declared async, so they run on the event loop's (main) thread
C: server on a side thread, drawing carried to the main thread (forced here on any platform)
"""

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from build123d import Box, Cylinder, Pos, export_step
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

NO_DESK = "from stepscribe import mainthread\nmainthread.needed = lambda platform=None: False\n"
SERVERS = {
    "baseline": NO_DESK + "from stepscribe.mcp import server\nserver.main()\n",
    "A": NO_DESK
    + """from stepscribe.mcp import server
import functools
real = server.build_server
def build():
    s = real()
    for tool in s._tool_manager.list_tools():
        def wrap(fn):
            @functools.wraps(fn)
            async def run(*a, **k):
                return fn(*a, **k)
            return run
        tool.fn, tool.is_async = wrap(tool.fn), True
    return s
server.build_server = build
server.main()
""",
    "C": "from stepscribe import mainthread\nmainthread.needed = lambda platform=None: True\n"
    "from stepscribe.mcp import server\nserver.main()\n",
}


async def measure(name: str, step: Path, tmp: Path) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", SERVERS[name]],
        env={**os.environ, "PYTHONPATH": str(Path.cwd()), "STEPSCRIBE_CACHE": str(tmp / f"cache_{name}")},
    )
    log = open(tmp / f"{name}.err", "w")  # noqa: SIM115
    async with stdio_client(params, errlog=log) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            for label, tool, args in (
                ("export_pack (analysis + pictures)", "export_pack", {"path_or_job_id": str(step)}),
                ("render_view (cached, one picture)", "render_view", {"path": str(step), "view": "top"}),
            ):
                start = time.perf_counter()
                call = asyncio.create_task(session.call_tool(tool, args))
                waits = []
                await asyncio.sleep(0.2)
                while not call.done():
                    asked = time.perf_counter()
                    await session.list_tools()
                    waits.append(time.perf_counter() - asked)
                    await asyncio.sleep(0.2)
                result = await call
                total = time.perf_counter() - start
                worst = max(waits) if waits else 0.0
                if result.is_error:
                    print(" ".join(getattr(c, "text", "") for c in result.content)[:400])
                print(
                    f"{name:8} {label:36} ok={not result.is_error} took {total:6.1f} s; "
                    f"{len(waits):3} pings during it, slowest answer {worst * 1000:7.0f} ms",
                    flush=True,
                )
    log.close()


def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    holes = [Pos((i % 8 - 3.5) * 8, (i // 8 - 3.5) * 8, 0) * Cylinder(1.5, 12) for i in range(64)]
    step = tmp / "plate240.step"
    export_step(Box(76, 76, 4) - holes, str(step))
    for name in sys.argv[1:] or list(SERVERS):
        asyncio.run(asyncio.wait_for(measure(name, step, tmp), 600))
    times = []
    for _ in range(3):
        t = time.perf_counter()
        subprocess.run([sys.executable, "-c", "from stepscribe.render.raster import _smoke; _smoke()"], check=True)
        times.append(time.perf_counter() - t)
    print(f"B: starting a helper process that imports the drawing code and draws once: {min(times):.1f} s")


main()
