# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T050: the designer states that two parts are one piece, and what a feature is for."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import analyze_full
from stepscribe.pack.design_context import load_context
from stepscribe.pack.writer import write_pack
from stepscribe.understanding.intent import parse_intent
from stepscribe.understanding.session import Session


def _analysis(step_files, name: str, ctx: dict[str, Any] | None):  # type: ignore[no-untyped-def]
    opts = AnalyzeOptions(no_timestamp=True)
    if ctx is not None:
        opts.extra["context"] = ctx
    return analyze_full(step_files[name], opts), opts


def _links(session: Session) -> dict[str, list[str]]:
    return {g.id: list(g.instance_ids) for g in session.understanding.kinematics.links}


def _asks_about(session: Session, a: str, b: str) -> bool:
    return any(
        q.kind == "connection_type" and set(q.refs) == {a, b} for q in session.all_questions()
    )


# ------------------------------------------------------------------------------ joined
def test_fixed_pair_is_one_link(step_files) -> None:  # type: ignore[no-untyped-def]
    a, opts = _analysis(step_files, "named_links_resting", None)
    before = Session(a, opts, limit=15)
    assert len(_links(before)) == 4 and _asks_about(before, "INS001", "INS002")

    a, opts = _analysis(step_files, "named_links_resting", {"joined": [["PRT001", "PRT002"]]})
    after = Session(a, opts, limit=15)
    links = _links(after)
    assert len(links) == 3
    assert sorted(next(m for m in links.values() if "INS001" in m)) == ["INS001", "INS002"]
    assert not _asks_about(after, "INS001", "INS002")  # the "glued or clamped" question is gone
    assert _asks_about(after, "INS002", "INS003")  # the others are still asked
    k = after.understanding.kinematics
    assert "joined with" in next(g for g in k.links if "INS001" in g.instance_ids).description
    assert "Designer: PRT001 and PRT002 are one rigid piece" in after.understanding.summary


def test_a_joined_pair_can_be_named_by_part_name_or_instance_and_carry_a_how(step_files) -> None:  # type: ignore[no-untyped-def]
    ctx = {"joined": [{"between": ["named_links_resting", "INS002"], "how": "bonded with epoxy"}]}
    a, opts = _analysis(step_files, "named_links_resting", ctx)
    s = Session(a, opts, limit=15)
    assert sorted(next(m for m in _links(s).values() if "INS001" in m)) == ["INS001", "INS002"]
    assert "bonded with epoxy" in s.understanding.kinematics.links[0].description


def test_a_pair_that_matches_nothing_is_reported_never_dropped(step_files) -> None:  # type: ignore[no-untyped-def]
    a, opts = _analysis(step_files, "named_links_resting", {"joined": [["PRT001", "NoSuchPart"]]})
    s = Session(a, opts, limit=15)
    assert len(_links(s)) == 4  # nothing was merged
    assert any("joined: nothing matches 'NoSuchPart'" in w for w in a.report.warnings)


def test_applying_twice_equals_once(step_files) -> None:  # type: ignore[no-untyped-def]
    ctx = {
        "joined": [["PRT001", "PRT002"], ["PRT001", "PRT002"], ["PRT003", "Missing"]],
        "features": {"PRT001": {"H999": "no such hole"}},
    }
    a, opts = _analysis(step_files, "named_links_resting", ctx)
    s = Session(a, opts, limit=15)
    once = (_links(s), list(a.report.warnings), s.understanding.summary)
    s.pipe.finish(s.answers, s.context)
    s.pipe.finish(s.answers, s.context)
    twice = (
        {g.id: list(g.instance_ids) for g in a.report.understanding.kinematics.links},  # type: ignore[union-attr]
        list(a.report.warnings),
        a.report.understanding.summary,  # type: ignore[union-attr]
    )
    assert once == twice
    assert len([w for w in a.report.warnings if "nothing matches 'Missing'" in w]) == 1


def test_a_joined_pair_on_a_single_part_says_so(step_files) -> None:  # type: ignore[no-untyped-def]
    a, opts = _analysis(step_files, "feature_notes_block", {"joined": [["PRT001", "PRT002"]]})
    Session(a, opts, limit=15)
    assert any("need an assembly" in w for w in a.report.warnings)


# ------------------------------------------------------------------------------ feature notes
def _pocket_id(a) -> str:  # type: ignore[no-untyped-def]
    part = a.report.parts[0]
    return part.pockets[0].id


def _pack(tmp_path: Path, step_files, ctx: dict[str, Any], name: str = "feature_notes_block"):  # type: ignore[no-untyped-def]
    path = tmp_path / "design_context.yaml"
    path.write_text(yaml.safe_dump(ctx), encoding="utf-8")
    a, _opts = _analysis(step_files, name, load_context(path))
    Session(a, _opts, limit=15)
    folder = write_pack(a, tmp_path / "pack", context_file=path)
    part = next((folder / "03_parts").glob("PRT001*.md")).read_text(encoding="utf-8")
    return a, folder, part


def test_feature_note_is_printed_with_the_feature(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    a0, _ = _analysis(step_files, "feature_notes_block", None)
    pk = _pocket_id(a0)
    cutout = a0.report.parts[0].pockets[0].cutout_id
    assert cutout  # the pocket is shown as this cut-out
    _a, folder, part = _pack(
        tmp_path, step_files, {"features": {"PRT001": {pk: "pocket for the board"}}}
    )
    row = next(ln for ln in part.splitlines() if ln.startswith(f"| {cutout} "))
    assert "Stated by the designer: pocket for the board" in row
    assert row.count("Stated by the designer") == 1
    page = (folder / "04_design_context.md").read_text(encoding="utf-8")
    assert "Feature notes: 1 placed, 0 not matched." in page
    assert "pocket for the board" in (folder / "context_pack.md").read_text(encoding="utf-8")


def test_unknown_target_is_reported(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    a, folder, part = _pack(
        tmp_path,
        step_files,
        {"features": {"PRT001": {"H999": "no such hole"}, "PRT404": {"C001": "x"}}},
    )
    assert any("nothing matches 'H999' of PRT001" in w for w in a.report.warnings)
    assert any("'PRT404' matches no part" in w for w in a.report.warnings)
    page = (folder / "04_design_context.md").read_text(encoding="utf-8")
    assert "Feature notes: 0 placed, 2 not matched." in page and "Not matched:" in page
    assert "no such hole" not in part  # a note that matched nothing is not printed as if it had


def test_notes_use_names_as_fallback(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    a0, _ = _analysis(step_files, "feature_notes_block", None)
    p = a0.report.parts[0]
    c = max(p.cutouts, key=lambda x: min(x.levels[0].width_mm, x.levels[0].length_mm))
    at = c.levels[0].center
    ctx = {
        "features": {
            p.name: {  # the part's name, not its ID
                f"cutout@{at.x + 0.04:.2f}, {at.y - 0.03:.2f}, {at.z:.2f}": "the big opening",  # a position
            }
        }
    }
    _a, _folder, part = _pack(tmp_path, step_files, ctx)
    row = next(ln for ln in part.splitlines() if ln.startswith(f"| {c.id} "))
    assert "Stated by the designer: the big opening" in row


def test_a_note_without_a_part_needs_a_feature_that_is_in_one_part(
    step_files, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    a0, _ = _analysis(step_files, "feature_notes_block", None)
    cid = a0.report.parts[0].cutouts[0].id
    _a, _f, part = _pack(tmp_path, step_files, {"features": {cid: "flat note"}})
    assert "Stated by the designer: flat note" in part


# ------------------------------------------------------------------------------ the file itself
def test_a_malformed_entry_is_refused_with_a_message_that_names_it(tmp_path: Path) -> None:
    for text, needle in (
        ("joined: [[PRT001]]\n", "joined 1 needs exactly two parts"),
        ("joined: PRT001\n", "joined: must be a list of pairs"),
        ("features: {PRT001: {PK001: ''}}\n", "is empty"),
        ("features: {PRT001: {'hole@1,2': 'x'}}\n", "is not kind@x,y,z"),
        ("features: [a, b]\n", "features: must be a mapping"),
    ):
        path = tmp_path / "c.yaml"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match=needle):
            load_context(path)


def test_parse_keeps_the_statements_in_order() -> None:
    intent = parse_intent(
        {
            "joined": [["A", "B"], {"between": ["C", "D"], "how": "pressed"}],
            "features": {"PRT001": {"PK001": "a", "hole@1, 2, 3": "b"}, "C002": "c"},
        }
    )
    assert [(j.a, j.b, j.how) for j in intent.joined] == [("A", "B", None), ("C", "D", "pressed")]
    assert [(f.part, f.target, f.note) for f in intent.features] == [
        ("PRT001", "PK001", "a"),
        ("PRT001", "hole@1, 2, 3", "b"),
        (None, "C002", "c"),
    ]
    assert not parse_intent({}) and not parse_intent(None)


def test_a_context_without_these_keys_prints_nothing_new(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    _a, folder, part = _pack(tmp_path, step_files, {"purpose": "a test block"})
    assert "Stated by the designer" not in part
    assert "Stated about the design" not in (folder / "04_design_context.md").read_text(
        encoding="utf-8"
    )


def test_the_export_carries_the_statements_too(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """The single-file export writes the design-context page by a second path; it must not break."""
    from typer.testing import CliRunner

    from stepscribe.cli import app

    a0, _ = _analysis(step_files, "feature_notes_block", None)
    cid = a0.report.parts[0].cutouts[0].id
    ctx = tmp_path / "design_context.yaml"
    ctx.write_text(
        yaml.safe_dump({"features": {"PRT001": {cid: "for the cover"}, "PRT001 ": {"H9": "x"}}}),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    res = CliRunner().invoke(
        app,
        [
            "export",
            str(step_files["feature_notes_block"]),
            "-o",
            str(out),
            "--context",
            str(ctx),
            "--no-images",
        ],
    )
    assert res.exit_code == 0, res.output
    root = next(out.glob("*_stepscribe"))
    full = next(root.glob("*_FULL.md")).read_text(encoding="utf-8")  # the second path to the page
    assert "Stated by the designer: for the cover" in full
    assert "Feature notes: 1 placed, 1 not matched." in full
    page = (root / "pack" / "04_design_context.md").read_text(encoding="utf-8")
    assert "Feature notes: 1 placed, 1 not matched." in page
