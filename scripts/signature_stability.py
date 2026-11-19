# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Does the part signature stay the same when the same file is analysed again? (T037)

Every test fixture is analysed in two separate processes and the signature of every part is compared. The last
line is the number of parts whose signature differs; it must be 0. Fixtures that cannot be analysed (some are
broken on purpose) are listed by name, never skipped silently.

    python scripts/signature_stability.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def _generate() -> dict[str, Path]:
    """The STEP fixtures of the test suite, written once (the same generators conftest.py uses)."""
    sys.path[:0] = [str(FIXTURES), str(FIXTURES / "understanding")]
    from assembly_fixtures import generate_assemblies
    from assembly_fixtures_u import generate_kinematic
    from cutout_fixtures import generate_cutouts
    from flat_fixtures import generate_flat
    from generate_fixtures import generate_all
    from mechanism_fixtures import generate_mechanisms
    from multi_fixtures import generate_multi
    from pack_issue_fixtures import generate_pack_issue_fixtures
    from part_fixtures import generate_parts
    from risk_fixtures import generate_risks

    paths: dict[str, Path] = {}
    for make in (
        generate_all,
        generate_assemblies,
        generate_parts,
        generate_cutouts,
        generate_kinematic,
        generate_mechanisms,
        generate_risks,
        generate_pack_issue_fixtures,
        generate_multi,
        generate_flat,
    ):
        paths.update(make())
    return paths


def _child(listing: Path) -> None:
    """Analyse every file in *listing* and print ``{fixture: {part: signature} or "error: ..."}`` as JSON."""
    from stepscribe.analysis import AnalyzeOptions
    from stepscribe.api import analyze_full
    from stepscribe.compare.signature import part_signature

    out: dict[str, dict[str, str] | str] = {}
    for name, path in json.loads(listing.read_text(encoding="utf-8")).items():
        try:
            report = analyze_full(Path(path), AnalyzeOptions(no_timestamp=True)).report
            out[name] = {f"{p.id} {p.name}": part_signature(p) for p in report.parts}
        except Exception as exc:  # a fixture that is broken on purpose
            out[name] = f"error: {type(exc).__name__}: {exc}"
    sys.stdout.write("\n@@RESULT@@" + json.dumps(out, sort_keys=True) + "\n")


def _run_child(listing: Path) -> dict[str, dict[str, str] | str]:
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--child", str(listing)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    )
    return json.loads(proc.stdout.split("@@RESULT@@", 1)[1])  # type: ignore[no-any-return]


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        _child(Path(sys.argv[2]))
        return 0
    paths = _generate()
    listing = ROOT / "tests" / "fixtures" / "step" / "_signature_listing.json"
    listing.write_text(json.dumps({k: str(v) for k, v in sorted(paths.items())}), encoding="utf-8")
    try:
        first, second = _run_child(listing), _run_child(listing)
    finally:
        listing.unlink(missing_ok=True)
    parts = differ = 0
    failed: list[str] = []
    for name in sorted(first):
        a, b = first[name], second.get(name)
        if isinstance(a, str) or isinstance(b, str) or b is None:
            failed.append(f"{name}: {a if isinstance(a, str) else b}")
            continue
        for key in sorted(a.keys() | b.keys()):
            parts += 1
            if a.get(key) != b.get(key):
                differ += 1
                print(f"DIFFERS {name} {key}")
    print(f"{len(first)} fixtures, {parts} parts compared in two processes")
    for line in failed:
        print(f"not analysed: {line}")
    print(differ)
    return 1 if differ else 0


if __name__ == "__main__":
    raise SystemExit(main())
