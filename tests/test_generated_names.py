# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T052 (F023): a name made from the file name is never read as a hint about the part."""

from __future__ import annotations

import pytest

from stepscribe.semantics.names import hint_name


# ------------------------------------------------------------------------------- the rule
@pytest.mark.parametrize(
    ("name", "source", "expected"),
    [
        ("shaft_bearing_body1", "shaft_bearing.step", ""),  # made from the file name
        ("shaft_bearing_body12", "shaft_bearing.step", ""),
        (
            "band body again_body1",
            "band body again.step",
            "",
        ),  # a stem with spaces (the owner file)
        ("Housing_body1", "shaft_bearing.step", "Housing_body1"),  # a real product name
        ("bearing 608", "bearing 608.step", "bearing 608"),  # a single-part file keeps its name
        ("motor_mount", "robot.step", "motor_mount"),
        ("shaft_bearing", "shaft_bearing.step", "shaft_bearing"),  # not a split body
    ],
)
def test_hint_name(name: str, source: str, expected: str) -> None:
    assert hint_name(name, source) == expected


# ------------------------------------------------------------------------- the three solids
def test_no_part_is_called_a_bearing_because_of_the_file_name(analyses) -> None:  # type: ignore[no-untyped-def]
    a = analyses("bearing_unit_three_solids")
    assert len(a.report.parts) == 3
    for p in a.report.parts:
        assert not (p.hardware_guess and "in the name" in p.hardware_guess), (
            p.name,
            p.hardware_guess,
        )


def test_no_role_is_taken_from_the_file_name(analyses) -> None:  # type: ignore[no-untyped-def]
    a = analyses("bearing_unit_three_solids")
    for p in a.report.parts:
        u = p.understanding
        assert u is not None
        for role in u.roles:
            assert not any(e.code.startswith("name:") for e in role.evidence), (p.name, role)


# ----------------------------------------------------------------------------- the material
def test_a_material_word_in_the_file_name_gives_no_mass(analyses) -> None:  # type: ignore[no-untyped-def]
    """'steel_two_blocks.step' used to give both blocks a steel mass; nothing in the file says so."""
    for p in analyses("steel_two_blocks").report.parts:
        assert p.mass.mass_g is None and p.mass.material_source != "name_guess", p.mass


def test_a_single_part_named_like_its_file_keeps_the_name_hint(analyses) -> None:  # type: ignore[no-untyped-def]
    """The rule is only for names the tool made (<file>_body<n>). screw_m3x10 is one solid."""
    (p,) = analyses("screw_m3x10").report.parts
    assert p.name == "screw_m3x10"
