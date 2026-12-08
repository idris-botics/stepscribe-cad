# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T046: a designer can answer any choice question in their own words."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.cli import app
from stepscribe.models.schema import AnswerOption, Question
from stepscribe.understanding.answers import (
    OTHER,
    collect_effects,
    own_words_line,
    typed_choice,
)
from stepscribe.understanding.interview import parse_answer
from stepscribe.understanding.session import Session, read_answers

runner = CliRunner()
ROOT = Path(__file__).resolve().parent.parent


def _question(answer_type: str, kind: str = "material") -> Question:
    return Question(
        id="QTEST01",
        kind=kind,  # type: ignore[arg-type]
        priority=1,
        text="What is it?",
        refs=["PRT001"],
        why="because",
        answer_type=answer_type,  # type: ignore[arg-type]
        options=[
            AnswerOption(value="alu", label="Aluminium"),
            AnswerOption(value="pla", label="PLA"),
        ],
    )


def _session(step_files) -> Session:  # type: ignore[no-untyped-def]
    analysis = analyze_full(step_files["two_link_arm"], AnalyzeOptions(no_timestamp=True))
    return Session(analysis, AnalyzeOptions(no_timestamp=True), limit=15)


def _choice_question(session: Session) -> Question:
    for q in session.all_questions():
        if q.answer_type == "single_choice" and q.options:
            return q
    raise AssertionError("the fixture has no single-choice question")


# ------------------------------------------------------------------------------- interview
def test_interview_accepts_typed_text_for_a_choice_question(step_files) -> None:  # type: ignore[no-untyped-def]
    s = _session(step_files)
    q = _choice_question(s)
    parsed = parse_answer(q, "a mix of petg and carbon fibre")
    assert parsed == ("answered", "a mix of petg and carbon fibre")
    s.answer(q.id, "answered", parsed[1])  # type: ignore[index]
    row = s.answers[q.id]
    assert row["status"] == "answered" and row["value"] == OTHER
    assert row["note"] == "a mix of petg and carbon fibre"


def test_interview_still_accepts_a_number_or_label() -> None:
    q = _question("single_choice")
    assert parse_answer(q, "2") == ("answered", "pla")
    assert parse_answer(q, "Aluminium") == ("answered", "alu")
    assert parse_answer(q, "alu") == ("answered", "alu")
    assert parse_answer(q, "9") is None  # a number outside the list is a slip, not an answer


def test_multi_choice_accepts_numbers_plus_typed_text() -> None:
    q = _question("multi_choice", kind="joint_drive")
    parsed = parse_answer(q, "1, the lever is on the left")
    assert parsed == ("answered", ["alu", "the lever is on the left"])
    value, note = typed_choice(q, parsed[1], None)  # type: ignore[index]
    assert value == ["alu", OTHER] and note == "the lever is on the left"


def test_yes_no_accepts_a_sentence() -> None:
    q = Question(
        id="QYN",
        kind="joint_axis",
        priority=1,
        text="Is it right?",
        why="x",
        answer_type="yes_no",
    )
    assert parse_answer(q, "y") == ("answered", "yes")
    assert parse_answer(q, "yes, but only the left one") == (
        "answered",
        "yes, but only the left one",
    )
    assert typed_choice(q, "yes, but only the left one", None) == (
        OTHER,
        "yes, but only the left one",
    )


# ------------------------------------------------------------------------------ the command
def test_cli_answer_with_free_text(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    step, ctx = step_files["two_link_arm"], tmp_path / "design_context.yaml"
    listing = runner.invoke(app, ["questions", str(step), "--json", "--context", str(ctx)])
    assert listing.exit_code == 0, listing.output
    import json

    material = next(q for q in json.loads(listing.output)["questions"] if q["kind"] == "material")
    res = runner.invoke(
        app,
        ["answer", str(step), "--context", str(ctx), "--id", material["id"],
         "--value", "printed in a resin I will name later", "--note", "ask the lab"],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    row = read_answers(ctx)[material["id"]]
    assert row["value"] == OTHER
    assert row["note"] == "ask the lab; printed in a resin I will name later"


# ------------------------------------------------------------------------------ the pack
def test_typed_text_is_shown_as_stated_by_the_designer(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    import json

    step, ctx = step_files["two_link_arm"], tmp_path / "design_context.yaml"
    listing = runner.invoke(app, ["questions", str(step), "--json", "--context", str(ctx)])
    material = next(q for q in json.loads(listing.output)["questions"] if q["kind"] == "material")
    said = "bamboo composite"
    ok = runner.invoke(
        app,
        ["answer", str(step), "--context", str(ctx), "--id", material["id"], "--value", said],
    )
    assert ok.exit_code == 0, ok.output
    out = tmp_path / "out"
    res = runner.invoke(
        app, ["export", str(step), "-o", str(out), "--context", str(ctx), "--no-images"]
    )
    assert res.exit_code == 0, res.output
    pack = next(out.glob("*_stepscribe")) / "pack" / "context_pack.md"
    text = pack.read_text(encoding="utf-8")
    assert "Stated by the designer: " in text and said in text
    assert f"-> {OTHER}" not in text
    assert "Likely: bamboo" not in text  # never printed as a guess or a material


# --------------------------------------------------------------------------- what it cannot do
def test_a_typed_sentence_is_never_read_as_a_role_a_material_or_a_joint() -> None:
    for kind, refs in (("choose_role", ["PRT001"]), ("material", []), ("joint_drive", ["KJ1"])):
        q = Question(
            id="Q1",
            kind=kind,  # type: ignore[arg-type]
            priority=1,
            text="?",
            refs=refs,
            why="x",
            answer_type="single_choice",
            options=[AnswerOption(value="a", label="A")],
        )
        fx = collect_effects(
            {"Q1": {"status": "answered", "value": OTHER, "note": "free"}}, {"Q1": q}
        )
        assert not fx.roles and fx.material is None and not fx.drives, kind


def test_typed_text_is_cleaned_and_limited() -> None:
    q = _question("single_choice")
    hostile = "ok​ <script>alert(1)</script>‮ " + "x" * 2000
    value, note = typed_choice(q, hostile, None)
    assert value == OTHER and note is not None
    assert "​" not in note and "‮" not in note
    assert len(note) <= 600


def test_free_text_questions_are_not_touched() -> None:
    q = _question("text", kind="purpose")
    assert typed_choice(q, "a walking aid", None) == ("a walking aid", None)


def test_own_words_line_names_the_designer() -> None:
    assert own_words_line("What is it?", OTHER, "bamboo") == (
        "Stated by the designer: What is it? -> bamboo"
    )
    assert own_words_line("Which?", ["alu", OTHER], "and a lever") == (
        "Stated by the designer: Which? -> alu; and a lever"
    )


# ------------------------------------------------------------------------------ the web page
def test_web_page_has_a_text_box_for_every_choice_question() -> None:
    html = (ROOT / "stepscribe" / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="askOther"' in html
    assert "askTyped()" in html
    controls = html.split("function askControls", 1)[1].split("function askChoices", 1)[0]
    assert "single_choice" in controls and "multi_choice" in controls and "yes_no" in controls
    value_fn = html.split("function askValue", 1)[1].split("function askRender", 1)[0]
    assert "askTyped()" in value_fn
