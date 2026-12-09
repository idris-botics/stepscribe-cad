# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""T047: choose which pictures and sections to make, by group, instead of basic, standard, full."""

from __future__ import annotations

from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from stepscribe.cli import _image_params, app
from stepscribe.render.extra_images import (
    GROUP_NAMES,
    assembly_types_for,
    custom_set,
    groups_of,
    parse_groups,
    types_for,
    wants_dimensions,
)

runner = CliRunner()


# --------------------------------------------------------------------------------- the rules
def test_group_names_are_listed_in_one_place() -> None:
    assert GROUP_NAMES == (
        "dimensions",
        "holes",
        "features",
        "details",
        "inside",
        "sections",
        "thickness",
        "weak",
        "assembly",
    )


def test_parse_groups_accepts_a_comma_list_in_any_order_and_case() -> None:
    assert parse_groups("Weak, holes") == ["holes", "weak"]  # canonical order, no duplicates
    assert parse_groups("holes,holes") == ["holes"]
    assert parse_groups("none") == []


def test_parse_groups_rejects_an_unknown_name_and_lists_the_valid_ones() -> None:
    with pytest.raises(ValueError, match=r"unknown group 'stress'.*dimensions, holes"):
        parse_groups("holes,stress")


def test_a_custom_set_names_its_groups_and_maps_to_image_types() -> None:
    s = custom_set(["weak", "holes"])
    assert s == "custom:holes+weak" and groups_of(s) == ["holes", "weak"]
    assert types_for(s) == ("holes", "weak")
    assert assembly_types_for(s) == ()
    assert types_for(custom_set(["sections", "thickness", "dimensions"])) == (
        "views",
        "section",
        "walls",
        "cuts",
    )
    assert assembly_types_for(custom_set(["assembly"])) == (
        "contacts",
        "links",
        "kinematic",
        "ranges",
    )


def test_dimension_text_is_on_by_default_and_off_when_the_groups_leave_it_out() -> None:
    for s in ("basic", "standard", "full", "none"):
        assert wants_dimensions(s)
    assert wants_dimensions(custom_set(["dimensions", "holes"]))
    assert not wants_dimensions(custom_set(["holes"]))


# ---------------------------------------------------------------------------- the old flags
def test_without_include_the_image_parameters_are_exactly_the_old_ones() -> None:
    assert _image_params("basic", 1200, False, None) == (True, {})
    assert _image_params("full", 900, False, None) == (
        True,
        {"image_set": "full", "image_max_side": 900},
    )
    assert _image_params("full", 900, True, None) == (False, {})  # --no-images
    assert _image_params("none", 1200, False, None) == (False, {})


def test_include_none_is_the_same_as_no_images() -> None:
    assert _image_params("basic", 1200, False, "none") == (False, {})


def test_include_replaces_images_and_keeps_the_size_option() -> None:
    on, export = _image_params("basic", 1000, False, "holes,weak")
    assert on and export == {"image_set": "custom:holes+weak", "image_max_side": 1000}


def test_a_bad_group_is_a_usage_error() -> None:
    with pytest.raises(typer.BadParameter, match="stress"):
        _image_params("basic", 1200, False, "stress")


# ------------------------------------------------------------------------------ the output
def _export(step: Path, out: Path, *extra: str) -> Path:
    res = runner.invoke(app, ["export", str(step), "-o", str(out), *extra])
    assert res.exit_code == 0, res.output
    return next(out.glob("*_stepscribe"))


def test_only_the_chosen_groups_are_written(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    pack = _export(step_files["plate_4xM3"], tmp_path, "--include", "holes")
    names = {p.name for p in (pack / "images" / "parts").glob("*.png")}
    assert "PRT001_holes.png" in names
    assert not {
        n
        for n in names
        if n.endswith(("_views.png", "_weak.png", "_walls.png", "_section.png", "_cuts.png"))
    }
    assert any(n.endswith("_iso.png") for n in names)  # the overview pictures stay
    part = next((pack / "pack" / "03_parts").glob("PRT001*.md")).read_text(encoding="utf-8")
    assert "## Dimensions" not in part  # dimensions was not chosen


def test_dimensions_gives_the_drawing_and_the_text(step_files, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    pack = _export(step_files["plate_4xM3"], tmp_path, "--include", "dimensions")
    names = {p.name for p in (pack / "images" / "parts").glob("*.png")}
    assert "PRT001_views.png" in names and "PRT001_holes.png" not in names
    part = next((pack / "pack" / "03_parts").glob("PRT001*.md")).read_text(encoding="utf-8")
    assert "## Dimensions (part axes, mm)" in part


def test_the_chosen_groups_change_the_cache_key() -> None:
    from stepscribe.exporter import _params

    a = _params({"image_set": "custom:holes", "image_max_side": 1200})
    b = _params({"image_set": "custom:weak", "image_max_side": 1200})
    assert a != b and a["image_set"] == "custom:holes"
    assert "image_set" not in _params({})  # the default set leaves the key as it was
