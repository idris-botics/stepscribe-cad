# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T054: no role question for a part that is a sliver of the design."""

from __future__ import annotations

from stepscribe.models.schema import Hypothesis
from stepscribe.understanding.questions import TINY_PART_VOLUME_SHARE, generate_questions


def _ambiguous(part) -> None:  # type: ignore[no-untyped-def]
    """Make the part's two best role guesses a coin toss, as for the owner's small block."""
    roles = part.understanding.roles
    roles[0] = Hypothesis(**{**roles[0].model_dump(), "confidence": 0.40})
    roles[1] = Hypothesis(**{**roles[1].model_dump(), "confidence": 0.35})


def _role_questions(report) -> set[str]:  # type: ignore[no-untyped-def]
    return {q.refs[0] for q in generate_questions(report, limit=None) if q.kind == "choose_role"}


def test_a_big_part_with_an_ambiguous_role_still_gets_the_question(analyses) -> None:  # type: ignore[no-untyped-def]
    report = analyses("tiny_on_base").report.model_copy(deep=True)
    base = next(p for p in report.parts if p.mass.volume_mm3 > 30000)
    _ambiguous(base)
    assert base.id in _role_questions(report)


def test_a_sliver_of_the_design_gets_no_role_question(analyses) -> None:  # type: ignore[no-untyped-def]
    report = analyses("tiny_on_base").report.model_copy(deep=True)
    total = sum(p.mass.volume_mm3 for p in report.parts)
    tiny = next(p for p in report.parts if p.mass.volume_mm3 < TINY_PART_VOLUME_SHARE * total)
    _ambiguous(tiny)
    assert tiny.id not in _role_questions(report)


def test_a_part_just_above_the_share_is_still_asked_about(analyses) -> None:  # type: ignore[no-untyped-def]
    report = analyses("tiny_on_base").report.model_copy(deep=True)
    total = sum(p.mass.volume_mm3 for p in report.parts)
    mid = next(
        p for p in report.parts if TINY_PART_VOLUME_SHARE * total < p.mass.volume_mm3 < 0.5 * total
    )
    _ambiguous(mid)
    assert mid.id in _role_questions(report)


def test_a_single_part_is_never_a_sliver(analyses) -> None:  # type: ignore[no-untyped-def]
    report = analyses("cube_10").report.model_copy(deep=True)
    (p,) = report.parts
    if p.understanding and len(p.understanding.roles) >= 2:
        _ambiguous(p)
        assert p.id in _role_questions(report)
