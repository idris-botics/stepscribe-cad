# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""D1: the only code that talks to a network is ``stepscribe/llm`` (``ask`` and ``eval``) and the UI's loopback server.

The check in ``test_phase0.py`` skips both folders whole. This one names what each may import, so a new network import
anywhere else, or a new one in the UI, fails until someone writes it into the allowlist below and says why.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

PKG = Path(__file__).parent.parent / "stepscribe"

# modules that open sockets, speak a network protocol or call a remote service
NETWORK = (
    "socket",
    "ssl",
    "http",
    "urllib.request",
    "urllib3",
    "requests",
    "httpx",
    "aiohttp",
    "websockets",
    "ftplib",
    "smtplib",
    "poplib",
    "imaplib",
    "telnetlib",
    "xmlrpc",
    "socketserver",
    "asyncio",
    "webbrowser",
    "openai",
    "anthropic",
    "google",
    "ollama",
)

# the UI serves one page on 127.0.0.1 and opens the browser at it; each import says what it is for
UI_ALLOWED = {
    "ui/server.py": {
        "http.client": "the status probe of an already running UI on 127.0.0.1",
        "http.server": "the loopback HTTP server",
        "socket": "exclusive bind of the loopback port",
        "webbrowser": "opens the page at the loopback address",
    }
}


def _network_imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods = [node.module]
        else:
            continue
        names |= {m for m in mods if any(m == n or m.startswith(n + ".") for n in NETWORK)}
    return names


def _modules() -> dict[str, Path]:
    return {p.relative_to(PKG).as_posix(): p for p in PKG.rglob("*.py")}


def test_nothing_outside_llm_and_the_ui_imports_a_network_module() -> None:
    offenders = {
        rel: sorted(found)
        for rel, p in _modules().items()
        if not rel.startswith(("llm/", "ui/")) and (found := _network_imports(p))
    }
    assert not offenders, offenders


def test_the_ui_imports_only_what_the_allowlist_names() -> None:
    offenders = {}
    for rel, p in _modules().items():
        if not rel.startswith("ui/"):
            continue
        extra = _network_imports(p) - set(UI_ALLOWED.get(rel, {}))
        if extra:
            offenders[rel] = sorted(extra)
    assert not offenders, offenders


def test_the_allowlist_has_no_stale_entries() -> None:
    mods = _modules()
    for rel, allowed in UI_ALLOWED.items():
        assert rel in mods, f"{rel} no longer exists"
        unused = set(allowed) - _network_imports(mods[rel])
        assert not unused, f"{rel} no longer imports {sorted(unused)}: remove them from UI_ALLOWED"


def test_the_ui_server_binds_to_loopback_only() -> None:
    tree = ast.parse((PKG / "ui" / "server.py").read_text(encoding="utf-8"))
    hosts = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", "") == "_Server"
            and isinstance(node.args[0], ast.Tuple)
        ):
            first = node.args[0].elts[0]
            hosts.append(first.value if isinstance(first, ast.Constant) else None)
    assert hosts and set(hosts) == {"127.0.0.1"}, hosts


def test_importing_the_core_does_not_load_the_llm_package_or_a_network_client() -> None:
    code = (
        "import sys, stepscribe.cli, stepscribe.api\n"
        "bad = [m for m in ('stepscribe.llm', 'httpx', 'requests', 'openai', 'anthropic')"
        " if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=PKG.parent
    ).stdout.strip()
    assert out == "", out
