# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T054 (2.2): at most three "rests on, no fasteners" questions per run; a typed answer covers the others on that support."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from assembly_fixtures import Node, write_assembly
from build123d import Box, Pos

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import Analysis, analyze_full
from stepscribe.models.schema import Question
from stepscribe.understanding.answers import OTHER
from stepscribe.understanding.questions import CONNECTION_QUESTION_CAP, generate_questions

OPTS = AnalyzeOptions(no_timestamp=True)


def _on_a_plate(folder: Path, blocks: int) -> Analysis:
    """A plate with *blocks* separate blocks resting on it, no fasteners anywhere."""
    protos = {"plate": Box(40 * blocks + 40, 60, 6), "block": Box(20, 20, 12)}
    nodes = [Node("Plate", "plate", Pos(0, 0, 0))]
    first = -20.0 * (blocks - 1)
    nodes += [Node(f"Block{i + 1}", "block", Pos(first + 40 * i, 0, 9)) for i in range(blocks)]
    return analyze_full(
        write_assembly(folder / f"on_{blocks}.step", protos, Node("asm", children=nodes)), OPTS
    )


def _rests(questions: list[Question]) -> list[Question]:
    return [q for q in questions if q.kind == "connection_type" and len(q.refs) == 2]


@pytest.fixture(scope="module")
def five(tmp_path_factory: pytest.TempPathFactory) -> Analysis:
    return _on_a_plate(tmp_path_factory.mktemp("cap"), 5)


def test_the_full_list_still_asks_every_pair(five: Analysis) -> None:
    assert len(_rests(generate_questions(five.report, limit=None))) == 5


def test_a_run_asks_three_and_each_names_the_others_on_its_support(five: Analysis) -> None:
    shown = _rests(generate_questions(five.report))
    assert CONNECTION_QUESTION_CAP == 3 and len(shown) == 3
    every = _rests(generate_questions(five.report, limit=None))
    for q in shown:
        others = [o.refs[0] for o in every if o.id != q.id and o.refs[1] == q.refs[1]]
        assert others
        assert all(ref in q.text for ref in others), q.text
        assert "a typed answer here covers them too" in q.text
    assert {q.id for q in shown} <= {
        q.id for q in every
    }  # the ids answers are matched by do not change


def test_a_typed_answer_covers_every_pair_on_that_support(five: Analysis) -> None:
    first = _rests(generate_questions(five.report))[0]
    answers: dict[str, dict[str, Any]] = {
        first.id: {"value": OTHER, "note": "all of them are glued", "status": "answered"}
    }
    assert _rests(generate_questions(five.report, answers)) == []


def test_a_chosen_option_answers_its_own_pair_only(five: Analysis) -> None:
    before = _rests(generate_questions(five.report))
    answers: dict[str, dict[str, Any]] = {before[0].id: {"value": "glued", "status": "answered"}}
    after = _rests(generate_questions(five.report, answers))
    assert len(after) == 3 and before[0].id not in {q.id for q in after}
    assert len({q.id for q in after} - {q.id for q in before}) == 1  # the next pair comes up


def test_three_pairs_or_fewer_read_as_before(tmp_path: Path) -> None:
    shown = _rests(generate_questions(_on_a_plate(tmp_path, 3).report))
    assert len(shown) == 3
    assert not any("also rest" in q.text for q in shown)


def test_a_typed_answer_with_three_pairs_or_fewer_answers_its_own_pair_only(tmp_path: Path) -> None:
    report = _on_a_plate(tmp_path, 3).report
    first = _rests(generate_questions(report))[0]
    answers: dict[str, dict[str, Any]] = {
        first.id: {"value": OTHER, "note": "glued", "status": "answered"}
    }
    assert (
        len(_rests(generate_questions(report, answers))) == 2
    )  # the text named no other pair, so none is covered
