# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T032: the pack says a thing once (the headline, a recognised motor)."""

from __future__ import annotations

from pathlib import Path

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import build_context_pack


def _pack(step: Path, out: Path) -> str:
    folder = build_context_pack(step, out, AnalyzeOptions(no_timestamp=True, material="alu"))
    return (folder / "context_pack.md").read_text(encoding="utf-8")


def test_the_headline_is_in_context_pack_once(step_files, tmp_path) -> None:  # type: ignore[no-untyped-def]
    text = _pack(step_files["four_bar_linkage"], tmp_path)
    assert text.count("Likely: a closed-loop linkage") == 1


def test_one_line_for_a_recognised_motor(step_files, tmp_path) -> None:  # type: ignore[no-untyped-def]
    text = _pack(step_files["mini_mobile_manipulator"], tmp_path)
    stepper = [ln for ln in text.splitlines() if "Stepper" in ln and "NEMA 17" in ln]
    assert stepper, "the recognised stepper is not described at all"
    for line in stepper:
        assert line.count("NEMA 17 stepper motor") <= 1
        assert "Likely: motor (" not in line
