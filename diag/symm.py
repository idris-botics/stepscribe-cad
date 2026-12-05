"""Is the symmetry difference on macOS older than the 2.2 changes? Throwaway.

    python diag/symm.py make   <folder>          write the six STEP files and their paths (current code)
    python diag/symm.py dump   <folder> <out>    analyse them with whatever stepscribe is on PYTHONPATH
    python diag/symm.py compare <new> <old>      say where the two dumps differ
"""

import json
import sys
from pathlib import Path

NAMES = ["plain_shaft", "belt_drive_gt2", "symmetric_bracket", "chiral_part", "hex_flange", "gear_pair_3to1"]


def make(folder: Path) -> None:
    sys.path.insert(0, str(Path("tests").resolve()))
    import conftest

    paths = {}
    for gen in ("generate_all", "generate_assemblies", "generate_parts", "generate_cutouts", "generate_kinematic",
                "generate_mechanisms", "generate_risks", "generate_pack_issue_fixtures", "generate_multi",
                "generate_flat"):
        paths.update(getattr(conftest, gen)())
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "paths.json").write_text(json.dumps({n: str(paths[n]) for n in NAMES}), encoding="utf-8")


def dump(folder: Path, out: Path) -> None:
    import stepscribe
    from stepscribe.analysis import AnalyzeOptions
    from stepscribe.api import analyze_full

    print("stepscribe from", stepscribe.__file__)
    paths = json.loads((folder / "paths.json").read_text(encoding="utf-8"))
    got = {}
    for name, path in paths.items():
        report = analyze_full(Path(path), AnalyzeOptions(no_timestamp=True)).report
        got[name] = {p.name: p.understanding.symmetry.model_dump(mode="json") for p in report.parts if p.understanding}
    out.write_text(json.dumps(got), encoding="utf-8")


def walk(a, b, at, numbers, words):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in a and k in b:
                walk(a[k], b[k], f"{at}.{k}", numbers, words)
            else:
                words.append(f"{at}.{k} only on one side")
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            words.append(f"{at} length {len(a)} / {len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            walk(x, y, f"{at}[{i}]", numbers, words)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if abs(a - b) > 5e-3:
            numbers.append(f"{at} {a} / {b}")
    elif a != b:
        words.append(f"{at} {a!r} / {b!r}"[:200])


def compare(new: Path, old: Path) -> None:
    a, b = json.loads(new.read_text("utf-8")), json.loads(old.read_text("utf-8"))
    for name in NAMES:
        numbers, words = [], []
        walk(a[name], b[name], name, numbers, words)
        print(f"{name}: {len(numbers)} number differences, {len(words)} other differences")
        for line in numbers[:10] + words[:10]:
            print("   ", line)
    frozen = json.loads(Path("tests/fixtures/expected/symmetry.json").read_text("utf-8"))
    for name in NAMES:
        numbers, words = [], []
        walk(a[name], frozen[name], name, numbers, words)
        print(f"new on this machine against the frozen file, {name}: {len(numbers)} numbers, {len(words)} other")


if __name__ == "__main__":
    what, *args = sys.argv[1:]
    {"make": make, "dump": dump, "compare": compare}[what](*map(Path, args))
