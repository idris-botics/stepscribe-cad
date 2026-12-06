"""U2: part symmetry, mirror-pair parts and manufacturing process inference."""

from __future__ import annotations

import numpy as np
import pytest
from build123d import Plane, Rot
from part_fixtures import chiral_part

from stepscribe.geometry.part_geom import PartGeom
from stepscribe.understanding.aag import build_aag
from stepscribe.understanding.process import infer_process, name_hits, rules
from stepscribe.understanding.structural import structural_features
from stepscribe.understanding.symmetry import find_mirror_pairs, part_symmetry, relation


def _sym(analyses, name):  # type: ignore[no-untyped-def]
    ap = analyses(name).parts[0]
    axes = [np.array([a.x, a.y, a.z]) for a in ap.part.obb.axes]
    return part_symmetry(ap.geom, axes)


def test_one_mirror_plane_and_none_for_chiral(analyses) -> None:  # type: ignore[no-untyped-def]
    s = _sym(analyses, "symmetric_bracket")
    assert len(s.mirror_planes) == 1 and not s.rotational
    assert abs(abs(s.mirror_planes[0]["normal"]["x"]) - 1.0) < 1e-6
    c = _sym(analyses, "chiral_part")
    assert not c.mirror_planes and not c.rotational and "no mirror" in c.description


def test_hex_flange_has_six_fold(analyses) -> None:  # type: ignore[no-untyped-def]
    s = _sym(analyses, "hex_flange")
    assert s.rotational and s.rotational[0]["fold"] == 6
    assert s.rotational[0]["axis"]["direction"]["z"] ** 2 > 0.99
    assert s.rotational[0]["max_dev_mm"] < 0.2


def test_square_plate_is_four_fold(analyses) -> None:  # type: ignore[no-untyped-def]
    assert _sym(analyses, "nema17_plate").rotational[0]["fold"] == 4


def test_mirror_pair_same_part_and_unrelated(analyses) -> None:  # type: ignore[no-untyped-def]
    geom = analyses("chiral_part").parts[0].geom
    left = geom
    shape = chiral_part()
    right = PartGeom("right", shape.mirror(Plane.YZ).wrapped)
    moved = PartGeom("moved", (Rot(0, 0, 90) * shape).wrapped)
    other = analyses("symmetric_bracket").parts[0].geom
    assert relation(left, right) == "mirror"
    assert relation(left, moved) == "same"
    assert relation(left, other) is None
    pairs = find_mirror_pairs(
        {"PRT001": left, "PRT002": right, "PRT003": other},
        {"PRT001": "a", "PRT002": "b", "PRT003": "c"},
    )
    assert pairs["PRT001"] == ("PRT002", "mirror") and "PRT003" not in pairs


def _process(analyses, name, rename=None):  # type: ignore[no-untyped-def]
    ap = analyses(name).parts[0]
    part = ap.part.model_copy(update={"name": rename}) if rename else ap.part
    aag = build_aag(ap.geom)
    feats = structural_features(aag, ap.part)
    axes = [np.array([a.x, a.y, a.z]) for a in ap.part.obb.axes]
    sym = part_symmetry(ap.geom, axes)
    return infer_process(part, aag, feats, sym)


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        ("laser_plate", "laser_or_waterjet"),
        ("turned_shaft", "cnc_turned"),
        ("milled_pocket_block", "cnc_milled"),
        ("printed_like_part", "fdm_3d_printed"),
        ("sheet_metal_u", "sheet_metal"),
    ],
)
def test_process_ranked_first_with_and_without_names(analyses, fixture, expected) -> None:  # type: ignore[no-untyped-def]
    assert _process(analyses, fixture).ranked[0].label == expected
    anonymous = _process(analyses, fixture, rename="Part1")
    assert anonymous.ranked[0].label == expected, [
        (h.label, h.confidence) for h in anonymous.ranked
    ]
    top = anonymous.ranked[0]
    assert 0 < top.confidence < 1 and top.evidence
    assert all(e.code and e.text for e in top.evidence)


def test_sharp_vertical_corner_is_evidence_against_milling(analyses) -> None:  # type: ignore[no-untyped-def]
    guess = _process(analyses, "printed_like_part", rename="Part1")
    assert "cnc_milled" not in [h.label for h in guess.ranked[:1]]


def test_user_override_wins(analyses) -> None:  # type: ignore[no-untyped-def]
    ap = analyses("laser_plate").parts[0]
    aag = build_aag(ap.geom)
    g = infer_process(ap.part, aag, [], part_symmetry(ap.geom), "cnc_milled")
    assert (
        g.source == "user" and g.ranked[0].label == "cnc_milled" and g.ranked[0].confidence == 1.0
    )


def test_name_keywords_use_word_boundaries() -> None:
    r = rules()
    assert name_hits("Bottom_plate", r) == {}
    assert "fdm_3d_printed" in name_hits("pla_cover", r)
    assert "fdm_3d_printed" in name_hits("PrintedMount", r)


def test_every_new_knowledge_number_has_a_source() -> None:
    r = rules()
    for row in r["min_wall_mm"].values():
        # A stated basis in words (a standard, or "Design guidance, not a standard: ..."), not a TODO.
        assert isinstance(row["source"], str) and len(row["source"]) > 30
        assert "TODO" not in row["source"]


# ------------------------------------------------------------------------------ T021: no process guess for bought parts
def _process_of(analyses, name: str) -> str:  # type: ignore[no-untyped-def]
    report = analyses("mini_mobile_manipulator").report
    part = next(p for p in report.parts if p.name == name)
    assert part.understanding is not None
    return part.understanding.process.ranked[0].label


def test_a_bearing_is_bought_not_laser_cut(analyses) -> None:  # type: ignore[no-untyped-def]
    from stepscribe.understanding.describe import understanding_markdown

    assert _process_of(analyses, "Bearing608") == "purchased"
    report = analyses("mini_mobile_manipulator").report
    bearing = next(p for p in report.parts if p.name == "Bearing608")
    assert bearing.understanding is not None
    assert [h.label for h in bearing.understanding.process.ranked] == [
        "purchased"
    ]  # no other guess is left
    assert (
        "laser"
        not in understanding_markdown(report).split("Bearing608")[1].split("PRT0")[0].lower()
    )


def test_a_round_shaft_is_turned_not_laser_cut(analyses) -> None:  # type: ignore[no-untyped-def]
    assert _process_of(analyses, "ShaftA") == "cnc_turned"
    assert _process_of(analyses, "Axle") == "cnc_turned"


def test_a_flat_arm_part_is_still_laser_or_waterjet(analyses) -> None:  # type: ignore[no-untyped-def]
    assert (
        _process_of(analyses, "ArmLink1") == "laser_or_waterjet"
    )  # the guard: flat parts are unchanged
    assert _process_of(analyses, "mini_mobile_manipulator_5") == "laser_or_waterjet"


def test_the_process_sentences_read_as_sentences(analyses) -> None:  # type: ignore[no-untyped-def]
    from stepscribe.understanding.describe import process_line, understanding_sentences

    report = analyses("mini_mobile_manipulator").report
    lines = [ln for p in report.parts for ln in understanding_sentences(p)]
    text = " ".join(lines)
    assert "made by purchased" not in text and "made by fdm 3d printed" not in text
    assert "Likely bought, not made" in text
    assert "Likely made by FDM 3D printing" in text
    assert process_line("purchased", "0.60") == "Likely bought, not made (0.60)."
    assert process_line("cnc_milled", "0.5") == "Likely made by CNC milling (0.5)."


def test_a_camel_case_name_is_split_into_words() -> None:
    """The split wrote two control characters where it meant the two letters, so LaserCut lost its 'r'."""
    hits = name_hits("LaserCutPlate", rules())
    assert hits.get("laser_or_waterjet") == "laser"


# ---------------------------------------------------------------- T015 / D5: symmetry is worded as what was tested
def _text(tmp_path, name, shape) -> str:  # type: ignore[no-untyped-def]
    from build123d import export_step

    from stepscribe.analysis import AnalyzeOptions
    from stepscribe.api import analyze_full

    path = tmp_path / f"{name}.step"
    export_step(shape, str(path))
    u = analyze_full(path, AnalyzeOptions()).report.parts[0].understanding
    assert u is not None
    return u.symmetry.description


def _disc_with(n_holes, tmp_path, name, radius=20.0):  # type: ignore[no-untyped-def]
    import math

    from build123d import Cylinder, Pos

    disc = Cylinder(30, 6)
    for k in range(n_holes):
        a = 2 * math.pi * k / n_holes
        disc = disc - Pos(radius * math.cos(a), radius * math.sin(a), 0) * Cylinder(1.5, 8)
    return _text(tmp_path, name, disc)


def test_a_plain_cylinder_is_axisymmetric(analyses) -> None:  # type: ignore[no-untyped-def]
    d = analyses("plain_shaft").parts[0].part.understanding.symmetry.description
    assert "axisymmetric about" in d and "24-fold" not in d


def test_a_fold_at_the_search_limit_says_at_least(tmp_path) -> None:  # type: ignore[no-untyped-def]
    text = _disc_with(48, tmp_path, "notched48")  # more folds than the search tries
    assert "at least" in text and "-fold" in text and "axisymmetric" not in text


def test_a_three_fold_part_is_exact(tmp_path) -> None:  # type: ignore[no-untyped-def]
    text = _disc_with(3, tmp_path, "three_holes")
    assert "3-fold rotational symmetry" in text and "at least 3-fold" not in text


def test_mirror_planes_say_at_least(analyses) -> None:  # type: ignore[no-untyped-def]
    assert "at least 1 mirror plane(s)" in _sym(analyses, "symmetric_bracket").description
    assert "at least 3 mirror plane(s)" in _sym(analyses, "nema17_plate").description


def test_the_turned_signal_uses_the_same_words(analyses) -> None:  # type: ignore[no-untyped-def]
    from stepscribe.understanding.symmetry import rotation_phrase

    rot = {"axis": {"direction": {"x": 0.0, "y": 0.0, "z": 1.0}}, "fold": 24, "continuous": True}
    assert rotation_phrase(rot) == "axisymmetric about Z"
    assert rotation_phrase({"fold": 20, "at_least": True}) == "at least 20-fold rotational symmetry"
    assert rotation_phrase({"fold": 6}) == "6-fold rotational symmetry"
