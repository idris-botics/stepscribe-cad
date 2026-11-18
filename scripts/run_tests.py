"""Run pytest with a progress bar: python scripts/run_tests.py [any pytest arguments].

Examples:
    python scripts/run_tests.py -m "not slow"         # the quick run
    python scripts/run_tests.py tests/test_holes.py   # one file
    python scripts/run_tests.py                       # everything (about 25 minutes)

The exit code is pytest's. See scripts/pytest_bar.py for what the bar shows.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(argv: list[str]) -> int:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(HERE), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "pytest_bar",
        "-q",
        "-p",
        "no:cacheprovider",
        *argv,
    ]
    return subprocess.call(cmd, env=env, cwd=HERE.parent)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
