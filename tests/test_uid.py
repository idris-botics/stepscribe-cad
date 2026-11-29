# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""D4: a ``uid`` on every part and instance that does not move when the parts are listed in another order.

When a uid can change (the text of the answer to D4): when the part's signature changes (volume, area, sides, centre of
mass offset or a hole's numbers move by a rounding step, see ``compare/signature.py``), when the part's name changes,
and, for an instance, when another instance of the same part is added, removed or moved past it. It does not change
with the position of the part in the list, the order of the instances in the file, other parts being added, the
placement of the whole model, the machine or the run.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from assembly_fixtures import Node, write_assembly
from build123d import Box, Cylinder, Location, Pos, export_step

sys.path.insert(0, str(Path(__file__).parent))

from corpus import plates, stacks  # noqa: E402

from stepscribe.analysis import AnalyzeOptions  # noqa: E402
from stepscribe.api import Analysis, analyze_full  # noqa: E402
from stepscribe.models.schema import Report  # noqa: E402

PART_UID = re.compile(r"^P-[0-9a-f]{8}$")
INSTANCE_UID = re.compile(r"^P-[0-9a-f]{8}#[0-9]+$")


def _run(path: Path) -> Analysis:
    return analyze_full(path, AnalyzeOptions(understanding=False))


def _uids(a: Analysis) -> dict[str, str]:
    """{part name: uid}."""
    return {p.name: p.uid or "" for p in a.report.parts}


def _boxes(tmp: Path, name: str, nodes: list[tuple[str, str, tuple[float, float, float]]]) -> Path:
    sizes = {"a": (20, 20, 10), "b": (30, 20, 10), "c": (25, 25, 12)}
    protos = {k: Box(*v) for k, v in sizes.items() if k in {proto for _, proto, _ in nodes}}
    root = Node("asm", children=[Node(n, proto, Pos(*at)) for n, proto, at in nodes])
    return write_assembly(tmp / f"{name}.step", protos, root)


def test_every_part_and_instance_has_a_uid(analyses, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    assert all(PART_UID.match(p.uid or "") for p in analyses("plate_4xM3").report.parts)
    stack = _run(stacks.make(3, tmp_path)[0])
    assert stack.report.assembly is not None
    uid_of = {p.id: p.uid for p in stack.report.parts}
    for i in stack.report.assembly.instances:
        assert INSTANCE_UID.match(i.uid or "")
        assert (i.uid or "").split("#")[0] == uid_of[i.part_id]


def test_a_uid_is_the_same_in_another_process(tmp_path: Path) -> None:
    path, _ = plates.make(5, tmp_path)
    here = _uids(_run(path))
    code = (
        "import json,sys\n"
        "from stepscribe.analysis import AnalyzeOptions\n"
        "from stepscribe.api import analyze_full\n"
        "a = analyze_full(sys.argv[1], AnalyzeOptions(understanding=False))\n"
        "print(json.dumps({p.name: p.uid for p in a.report.parts}))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, str(path)], capture_output=True, text=True, check=True
    ).stdout
    assert json.loads(out.strip().splitlines()[-1]) == here


def test_moving_the_whole_model_keeps_the_uid(tmp_path: Path) -> None:
    home, _ = plates.make(4, tmp_path / "home")
    moved, _ = plates.make(4, tmp_path / "moved", place=Location((120.0, -35.5, 8.0)))
    assert _uids(_run(home)) == _uids(_run(moved))


def test_the_order_of_the_instances_does_not_change_any_uid(tmp_path: Path) -> None:
    fwd = _run(stacks.make(6, tmp_path / "f")[0])
    rev = _run(stacks.make(6, tmp_path / "r", reverse=True)[0])
    assert fwd.report.assembly is not None and rev.report.assembly is not None
    assert _uids(fwd) == _uids(rev)
    by_path = lambda a: {i.path.split("/")[-1]: i.uid for i in a.report.assembly.instances}  # noqa: E731
    assert by_path(fwd) == by_path(rev)


def test_adding_a_part_elsewhere_keeps_the_other_uids(tmp_path: Path) -> None:
    two = _run(_boxes(tmp_path, "two", [("A", "a", (0, 0, 0)), ("B", "b", (0, 0, 10))]))
    three = _run(
        _boxes(
            tmp_path,
            "three",
            [("A", "a", (0, 0, 0)), ("C", "c", (50, 0, 0)), ("B", "b", (0, 0, 10))],
        )
    )
    assert {k: v for k, v in _uids(three).items() if k in ("a", "b")} == _uids(two)
    assert len(set(_uids(three).values())) == 3


def test_a_changed_part_or_a_changed_name_is_a_new_uid(tmp_path: Path) -> None:
    def plate(name: str, hole_x: float) -> Analysis:
        shape = Box(60, 40, 6) - Pos(hole_x, 0, 0) * Cylinder(3, 8)
        path = tmp_path / f"{name}.step"
        export_step(shape, str(path))
        return _run(path)

    base = plate("base", 10.0)
    again = plate("base2", 10.0)
    moved = plate("moved", 10.5)
    assert next(iter(_uids(base).values())) != next(iter(_uids(moved).values()))
    # the file name is the part name here, so a rename is the same shape under another name
    assert next(iter(_uids(base).values())) != next(iter(_uids(again).values()))


def test_instances_of_one_part_are_numbered_by_position_not_by_file_order(tmp_path: Path) -> None:
    near = ("N", "a", (0, 0, 0))
    far = ("F", "a", (100, 0, 0))
    one = _run(_boxes(tmp_path, "o1", [near, far]))
    two = _run(_boxes(tmp_path, "o2", [far, near]))
    assert one.report.assembly is not None and two.report.assembly is not None
    pick = lambda a: {i.path.split("/")[-1]: i.uid for i in a.report.assembly.instances}  # noqa: E731
    assert pick(one) == pick(two)
    assert sorted(v.split("#")[1] for v in pick(one).values()) == ["1", "2"]
    assert pick(one)["N"].endswith("#1")  # smaller x first


def test_an_old_report_without_uids_loads_and_dumps_without_them(analyses) -> None:  # type: ignore[no-untyped-def]
    data = json.loads(analyses("plate_4xM3").report.model_dump_json())
    assert "uid" in data["parts"][0]
    del data["parts"][0]["uid"]
    old = Report.model_validate(data)
    assert old.parts[0].uid is None
    assert "uid" not in json.loads(old.model_dump_json())["parts"][0]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_distinct_parts_in_one_report_have_distinct_uids(seed: int, tmp_path: Path) -> None:
    a = _run(stacks.make(seed, tmp_path)[0])
    assert len({p.uid for p in a.report.parts}) == len(a.report.parts)
