# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T041: generated models whose right answer is known: holes and contacts are tested against truth."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from corpus import plates, stacks  # noqa: E402

from stepscribe.analysis import AnalyzeOptions  # noqa: E402
from stepscribe.api import Analysis, analyze_full  # noqa: E402

_cache: dict[tuple[str, int], tuple[Analysis, dict]] = {}  # type: ignore[type-arg]


@pytest.fixture(scope="session")
def corpus_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("corpus")


def _analysed(family, name: str, seed: int, root: Path):  # type: ignore[no-untyped-def]
    key = (name, seed)
    if key not in _cache:
        path, truth = family.make(seed, root / name)
        _cache[key] = (analyze_full(path, AnalyzeOptions(understanding=False)), truth)
    return _cache[key]


# ---------------------------------------------------------------- plates: holes
def _match(holes, truth_holes):  # type: ignore[no-untyped-def]
    """Pair each found hole with the truth hole whose centre is nearest (plate frame, x and y)."""
    pairs = []
    for t in truth_holes:
        h = min(
            holes,
            key=lambda h: (h.axis.origin.x - t["x"]) ** 2 + (h.axis.origin.y - t["y"]) ** 2,
        )
        assert (h.axis.origin.x - t["x"]) ** 2 + (h.axis.origin.y - t["y"]) ** 2 < 0.25, (t, h.id)
        pairs.append((h, t))
    assert len({h.id for h, _ in pairs}) == len(pairs), "two truth holes matched one found hole"
    return pairs


@pytest.mark.parametrize("seed", plates.SEEDS)
def test_plate_holes_match_the_truth(seed: int, corpus_dir: Path) -> None:
    analysis, truth = _analysed(plates, "plates", seed, corpus_dir)
    holes = analysis.report.parts[0].holes
    assert len(holes) == len(truth["holes"])
    for h, t in _match(holes, truth["holes"]):
        assert h.diameter_mm == pytest.approx(t["diameter_mm"], abs=0.01)
        assert h.is_through == t["through"]
        if not t["through"]:
            assert h.depth_mm == pytest.approx(t["depth_mm"], abs=0.05)
        assert h.edge_distance_mm == pytest.approx(t["edge_distance_mm"], abs=0.05)
        if t["web_to_next_hole_mm"] is None:
            assert h.web_to_next_hole_mm is None
        else:
            assert h.web_to_next_hole_mm == pytest.approx(t["web_to_next_hole_mm"], abs=0.05)


def test_the_plate_seeds_hold_the_two_hard_cases(corpus_dir: Path) -> None:
    cases = {plates.make(s, corpus_dir / "cases")[1]["case"] for s in plates.SEEDS}
    assert {"breaks_edge", "thin_web"} <= cases


# ---------------------------------------------------------------- stacks: contacts
def _ids(analysis: Analysis) -> dict[str, str]:
    asm = analysis.report.assembly
    assert asm is not None
    return {i.path.split("/")[-1]: i.id for i in asm.instances}


@pytest.mark.parametrize("seed", stacks.SEEDS)
def test_stack_contacts_match_the_truth(seed: int, corpus_dir: Path) -> None:
    analysis, truth = _analysed(stacks, "stacks", seed, corpus_dir)
    asm = analysis.report.assembly
    assert asm is not None
    ids = _ids(analysis)
    for pair in truth["pairs"]:
        want = {ids[pair["a"]], ids[pair["b"]]}
        found = [c for c in asm.contacts if {c.instance_a, c.instance_b} == want]
        gap = pair["gap_mm"]
        if gap == 0.2:
            assert [c for c in found if c.kind in ("planar_face", "overlap")] == [], (pair, found)
        elif gap == -1.0:
            assert [c.kind for c in found] == ["overlap"], (pair, found)
        else:  # 0.0 touches; 0.04 is inside the contact tolerance (T005): planar, the gap stated
            assert [c.kind for c in found] == ["planar_face"], (pair, found)
            if pair["facing_area_mm2"] > 0:
                assert found[0].contact_area_mm2 == pytest.approx(pair["facing_area_mm2"], rel=0.01)


def test_the_stack_seeds_hold_the_hard_cases(corpus_dir: Path) -> None:
    truths = [stacks.make(s, corpus_dir / "cases")[1] for s in stacks.SEEDS]
    assert {t["case"] for t in truths} >= {"overlap", "gap_0_04", "same_box_twice"}
    assert any(p["gap_mm"] == -1.0 for t in truths for p in t["pairs"])
    assert any(p["gap_mm"] == 0.04 for t in truths for p in t["pairs"])


# ---------------------------------------------------------------- determinism
def _body(path: Path) -> str:
    """The STEP text without the header lines that carry the time."""
    text = "\n".join(
        line
        for line in path.read_text(errors="replace").splitlines()
        if not line.startswith(("FILE_NAME", "FILE_DESCRIPTION"))
    )
    # the assembly writer numbers each usage occurrence from a counter that runs on across a process
    return re.sub(r"(ASSEMBLY_USAGE_OCCURRENCE\(')\d+(')", r"\1#\2", text)


@pytest.mark.parametrize("family", [plates, stacks], ids=["plates", "stacks"])
@pytest.mark.parametrize("seed", [1, 7])
def test_make_is_deterministic(family, seed: int, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    p1, t1 = family.make(seed, tmp_path / "one")
    p2, t2 = family.make(seed, tmp_path / "two")
    assert t1 == t2
    assert _body(p1) == _body(p2)
