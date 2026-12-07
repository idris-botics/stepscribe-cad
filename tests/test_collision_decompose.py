# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""``--collision decompose``: several convex collision pieces per link, with the optional CoACD.

Shapes are made here. What CoACD returns is not frozen: it has not been compared across platforms.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from build123d import Box, Cylinder, Pos
from typer.testing import CliRunner

pytest.importorskip("coacd")

from stepscribe.cli import app
from stepscribe.pack import decompose
from stepscribe.pack.meshes import (
    LinkBody,
    Mesh,
    make_link_meshes,
    mesh_health,
    mesh_of_stl,
    mesh_shape,
    stl_bytes,
)
from stepscribe.pack.writer import write_pack

ZERO = np.zeros(3)


def _body(shape: Any, part: str = "PRT001", at: tuple[float, float, float] = (0, 0, 0)) -> LinkBody:
    matrix = np.eye(4)
    matrix[:3, 3] = at
    box = shape.bounding_box()
    return LinkBody(f"INS_{part}_{at}", part, shape.wrapped, matrix, float(box.diagonal))


def _channel() -> Any:
    """A U channel, 60 x 40 x 40 mm, open upwards, with a 30 mm wide and 30 mm deep trough."""
    return Box(60, 40, 40) - Pos(0, 0, 5) * Box(60, 30, 30)


def _inside(piece: Mesh, points: np.ndarray, slack: float) -> np.ndarray:
    """Which *points* (m) lie within *slack* of the inside of the convex *piece*."""
    v, t = piece
    corner = v[t[:, 0]]
    n = np.cross(v[t[:, 1]] - corner, v[t[:, 2]] - corner)
    length = np.linalg.norm(n, axis=1, keepdims=True)
    n, corner = (n / np.where(length > 0, length, 1))[length[:, 0] > 0], corner[length[:, 0] > 0]
    return (points @ n.T - (n * corner).sum(axis=1) <= slack).all(axis=1)


def _covered(pieces: list[Mesh], points: np.ndarray, slack: float) -> np.ndarray:
    return np.logical_or.reduce([_inside(p, points, slack) for p in pieces])


def _link(bodies: list[LinkBody], cap: int = 5000):  # type: ignore[no-untyped-def]
    return make_link_meshes(bodies, ZERO, cap, decomposer=decompose.Decomposer(bodies))


@pytest.fixture(scope="module")
def channel():  # type: ignore[no-untyped-def]
    return _link([_body(_channel())])


def test_a_hollow_part_is_cut_into_pieces_that_follow_it(channel) -> None:  # type: ignore[no-untyped-def]
    part = 60 * 40 * 40 - 60 * 30 * 30  # mm3
    assert channel.collision_kind == "pieces" and len(channel.pieces) >= 3
    health = channel.collision_health
    assert health.closed and health.triangles == sum(len(t) for _v, t in channel.pieces)
    assert health.volume_m3 == pytest.approx(part * 1e-9, rel=0.1)  # one hull: 2.3 times the part
    trough = np.array([[0.0, 0.0, 0.010], [0.020, 0.008, 0.015]])  # m: empty space in the channel
    assert not _covered(channel.pieces, trough, 0.0).any()
    surface = mesh_shape(_channel().wrapped, 0.5, 0.5)[0] * 1e-3
    assert _covered(channel.pieces, surface, 0.0015).all()  # no corner of the part left bare
    assert any("PRT001 cut into convex pieces" in n for n in channel.notes)


def test_the_same_input_gives_the_same_pieces(channel) -> None:  # type: ignore[no-untyped-def]
    again = _link([_body(_channel())])
    assert [stl_bytes(*p) for p in again.pieces] == [stl_bytes(*p) for p in channel.pieces]


def test_a_part_whose_hull_fits_is_not_given_to_the_library(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_a: Any) -> None:
        raise AssertionError("CoACD was asked about a convex part")

    monkeypatch.setattr(decompose, "_run_coacd", fail)
    res = _link([_body(Box(20, 10, 5)), _body(Cylinder(4, 12), "PRT002", (40, 0, 0))])
    assert res.collision_kind == "pieces" and len(res.pieces) == 2
    assert res.notes == ["collision: 2 convex piece(s)"]


def test_a_part_placed_twice_is_cut_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def halves(v: np.ndarray, _t: np.ndarray) -> list[np.ndarray]:
        calls.append(len(v))
        return [v[v[:, 1] <= 0], v[v[:, 1] >= 0]]  # the two walls

    monkeypatch.setattr(decompose, "_run_coacd", halves)
    shape = _channel()
    res = _link([_body(shape), _body(shape, at=(0, 100, 0))])
    assert len(calls) == 1 and len(res.pieces) == 4
    lows = sorted(round(float(v[:, 1].min()), 3) for v, _t in res.pieces)
    assert lows == [-0.020, 0.015, 0.080, 0.115]  # each placement has its own pieces, in metres


def test_a_piece_inside_a_larger_one_is_left_out() -> None:
    res = _link([_body(Box(40, 40, 40)), _body(Box(5, 5, 5), "PRT002", (3, 2, 1))])
    assert len(res.pieces) == 1


def test_the_triangle_cap_limits_the_pieces_and_says_so() -> None:
    bodies = [_body(Box(5, 5, 5), at=(20.0 * i, 0, 0)) for i in range(10)]
    res = _link(bodies, cap=48)
    assert len(res.pieces) == 4 and res.collision_health.triangles <= 48
    assert res.collision_health.closed
    assert any("10 pieces merged into 4" in n for n in res.notes)
    corners = np.array([[20.0 * i - 2.5, -2.5, -2.5] for i in range(10)]) * 1e-3
    assert _covered(res.pieces, corners, 1e-9).all()


def test_merging_keeps_neighbours_together() -> None:
    near = [_body(Box(5, 5, 5), at=(6.0 * i, 0, 0)) for i in range(4)]
    far = [_body(Box(5, 5, 5), at=(500 + 6.0 * i, 0, 0)) for i in range(4)]
    res = _link(near + far, cap=24)
    assert len(res.pieces) == 2
    assert sorted(float(np.ptp(v[:, 0])) for v, _t in res.pieces) == pytest.approx([0.023, 0.023])


@pytest.mark.parametrize(
    ("setup", "said"),
    [("limit", "kept as one hull (only 0 parts"), ("failed", "kept as one hull (CoACD returned")],
)
def test_a_part_that_is_not_cut_keeps_a_hull_and_is_named(
    setup: str, said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_a: Any) -> None:
        raise RuntimeError("no")

    if setup == "limit":
        monkeypatch.setattr(decompose, "MAX_PARTS", 0)
    monkeypatch.setattr(decompose, "_run_coacd", broken)
    res = _link([_body(_channel())])
    assert len(res.pieces) == 1 and any("PRT001" in n and said in n for n in res.notes)


def test_a_part_that_is_not_closed_keeps_a_hull_and_is_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        decompose, "_run_coacd", lambda *_a: pytest.fail("asked about an open part")
    )
    body = _body(_channel())
    body.source_closed = False
    res = _link([body])
    assert len(res.pieces) == 1 and any("no closed tessellation" in n for n in res.notes)


@pytest.fixture(scope="module")
def pack(analyses, tmp_path_factory):  # type: ignore[no-untyped-def]
    return write_pack(
        analyses("arm_6_axis"),
        tmp_path_factory.mktemp("cut"),
        meshes=True,
        mesh_collision="decompose",
    )


def test_the_pack_references_every_piece_and_each_is_closed(pack: Path) -> None:
    urdf = (pack / "robot.urdf").read_text(encoding="utf-8")
    root = ET.fromstring(urdf)
    named: list[str] = []
    most = 0
    for link in root.findall("link"):
        assert len(link.findall("visual")) == 1
        refs = [c.find("geometry/mesh").get("filename") for c in link.findall("collision")]  # type: ignore[union-attr]
        assert refs
        most = max(most, len(refs))
        named += refs  # type: ignore[arg-type]
    assert most > 1  # the arm has parts that are not convex
    on_disk = sorted(f"meshes/{p.name}" for p in (pack / "meshes").glob("*_collision*.stl"))
    assert sorted(named) == on_disk
    for rel in named:
        assert mesh_health([mesh_of_stl((pack / rel).read_bytes())]).closed, rel
    assert "convex pieces per link, one collision element each" in urdf
    read_me = (pack / "meshes" / "README.md").read_text(encoding="utf-8")
    assert "several convex pieces per link" in read_me and "convex piece(s) |" in read_me


def test_the_pack_passes_the_file_checks(pack: Path) -> None:
    result = CliRunner().invoke(app, ["validate-robot", str(pack)])
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--collision", "decompose"], "needs --meshes"),
        (["--meshes", "--collision", "fine"], "single, decompose"),
    ],
)
def test_the_command_refuses_a_wrong_use(
    args: list[str], said: str, step_files: dict[str, Path], tmp_path: Path
) -> None:
    result = CliRunner().invoke(
        app, ["pack", str(step_files["plate_4xM3"]), "--out", str(tmp_path), *args]
    )
    assert result.exit_code != 0 and _plain(said) in _plain(result.output)
    assert not list(tmp_path.iterdir())


def test_without_the_extra_the_command_says_how_to_install_it(
    step_files: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decompose, "available", lambda: False)
    result = CliRunner().invoke(
        app,
        [
            "pack",
            str(step_files["plate_4xM3"]),
            "--out",
            str(tmp_path),
            "--meshes",
            "--collision",
            "decompose",
        ],
    )
    assert result.exit_code != 0 and "stepscribe-cad[collision]" in _plain(result.output)
    with pytest.raises(ValueError, match=r"stepscribe-cad\[collision\]"):
        decompose.Decomposer([])


def _plain(text: str) -> str:
    """The message without colour codes (CI forces them), typer's box round it, or any spacing: a narrow
    terminal wraps anywhere."""
    return "".join(re.sub(r"\x1b\[[0-9;]*m", "", text).replace("│", "").split())
