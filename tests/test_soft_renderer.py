# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""The built-in software renderer: what it draws, that it matches VTK closely, and when it is the one that draws.

None of these needs a graphics driver; the comparison with VTK is skipped where VTK cannot draw.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest

from stepscribe.analysis import AnalyzeOptions
from stepscribe.api import build_context_pack
from stepscribe.geometry.tessellate import Mesh
from stepscribe.render import raster, soft
from stepscribe.render.scene import CameraSpec, SceneItem, standard_camera

# the picture of _two_boxes() at 320 x 240, frozen: the same on every platform
FROZEN = "dd992a285b0c35145d8ebc3b909eac7f1f0438bc7f88ba4abbbe731261cd24b4"


def _box(lo: tuple[float, float, float], hi: tuple[float, float, float], key: str) -> SceneItem:
    v = np.array(
        [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    )
    t = np.array(
        [
            (0, 1, 3),
            (0, 3, 2),
            (4, 6, 7),
            (4, 7, 5),
            (0, 4, 5),
            (0, 5, 1),
            (2, 3, 7),
            (2, 7, 6),
            (0, 2, 6),
            (0, 6, 4),
            (1, 5, 7),
            (1, 7, 3),
        ]  # fmt: skip
    )
    pairs = [
        (0, 1),
        (2, 3),
        (4, 5),
        (6, 7),
        (0, 2),
        (1, 3),
        (4, 6),
        (5, 7),
        (0, 4),
        (1, 5),
        (2, 6),
        (3, 7),
    ]
    mesh = Mesh(
        v.astype(float), t, np.zeros(len(t), dtype=int), [v[[a, b]].astype(float) for a, b in pairs]
    )
    return SceneItem(key, key, key, mesh, np.eye(4), (0.0, 0.45, 0.7))


def _two_boxes() -> tuple[list[SceneItem], CameraSpec]:
    """Two boxes, one partly in front of the other, seen at a slant. Numbers chosen once; no fitting."""
    items = [_box((-20, -10, -5), (20, 10, 5), "A"), _box((-5, -25, 0), (8, -12, 14), "B")]
    camera = CameraSpec(
        np.array([60.0, -80.0, 45.0]), np.array([0.0, -6.0, 3.0]), np.array([0.0, 0.0, 1.0]), 28.0
    )
    return items, camera


def _soft(items: list[SceneItem], camera: CameraSpec, size: tuple[int, int] = (320, 240)):  # type: ignore[no-untyped-def]
    return soft.draw(items, camera, size, [i.color for i in items])


def test_the_picture_depth_and_projection_agree() -> None:
    items, camera = _two_boxes()
    rgb, zbuf, matrix = _soft(items, camera)
    rendered = raster.Rendered(raster.Image.fromarray(rgb), zbuf, matrix)
    assert rgb.shape == (240, 320, 3) and zbuf.shape == (240, 320)
    assert (rgb[0, 0] == 255).all() and zbuf[0, 0] == 1.0  # the corner is background
    x, y, depth = rendered.project(camera.focal)
    assert (round(x), round(y)) == (
        160,
        120,
    ) and 0.0 < depth < 1.0  # the camera looks at the middle
    drawn = zbuf < 1.0
    assert 0.1 < drawn.mean() < 0.7 and (rgb[drawn] != 255).any(axis=-1).all()
    assert (rgb == 0).all(axis=-1).sum() > 200  # black edges
    # a corner in front is visible, the opposite corner of the same box is hidden behind it
    front = rendered.project(np.array([20.0, -10.0, 5.0]))
    back = rendered.project(np.array([-20.0, 10.0, -5.0]))
    assert rendered.visible(*front) and not rendered.visible(*back)


def test_the_picture_is_the_same_on_every_platform() -> None:
    rgb, _zbuf, _matrix = _soft(*_two_boxes())
    assert hashlib.sha256(rgb.tobytes()).hexdigest() == FROZEN


def test_the_nearer_surface_wins_whatever_the_order() -> None:
    items, camera = _two_boxes()
    a = _soft(items, camera)
    b = _soft(items[::-1], camera)
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])


def test_drawing_in_small_steps_gives_the_same_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    items, camera = _two_boxes()
    whole = _soft(items, camera)
    monkeypatch.setattr(soft, "BATCH", 7)
    monkeypatch.setattr(soft, "ROW_LIMIT", 5)
    pieces = _soft(items, camera)
    assert np.array_equal(whole[0], pieces[0]) and np.array_equal(whole[1], pieces[1])


def test_a_close_up_does_not_step_through_the_far_ends_of_edges() -> None:
    items, camera = _two_boxes()
    close = CameraSpec(
        np.array([80.0, -90.0, 50.0]), np.array([20.0, -10.0, 5.0]), camera.view_up, 1e-5
    )  # one corner filling the view: the other end of its edges is millions of pixels away
    rgb, _zbuf, _matrix = _soft(items, close)
    assert (rgb == 0).all(axis=-1).any()


def test_nothing_to_draw_gives_a_blank_picture() -> None:
    _items, camera = _two_boxes()
    rgb, zbuf, matrix = soft.draw([], camera, (40, 30), [])
    assert (rgb == 255).all() and (zbuf == 1.0).all() and np.isfinite(matrix).all()


@pytest.mark.skipif(
    not raster.vtk_available(), reason="off-screen rendering is not available on this machine"
)
def test_it_draws_nearly_what_vtk_draws(monkeypatch: pytest.MonkeyPatch) -> None:
    items, _camera = _two_boxes()
    camera = standard_camera("iso", items)
    monkeypatch.setenv(raster.RENDERER_ENV, "vtk")
    real = raster.render_scene(items, camera, (640, 480))
    monkeypatch.setenv(raster.RENDERER_ENV, "numpy")
    ours = raster.render_scene(items, camera, (640, 480))
    a, b = np.asarray(real.image, dtype=int), np.asarray(ours.image, dtype=int)
    differing = (np.abs(a - b).max(axis=-1) > 12).mean()
    assert differing < 0.02, differing  # edges fall on neighbouring pixels here and there
    assert np.abs(a - b).mean() < 1.5
    for point in (camera.focal, items[0].bounds()[1], items[1].bounds()[0]):
        va, ours_at = real.project(point), ours.project(point)
        assert ours_at[0] == pytest.approx(va[0], abs=0.5) and ours_at[1] == pytest.approx(
            va[1], abs=0.5
        )
        assert ours_at[2] == pytest.approx(va[2], abs=1e-6)


@pytest.mark.skipif(
    not raster.vtk_available(), reason="off-screen rendering is not available on this machine"
)
@pytest.mark.parametrize(
    ("hi", "view"),
    [((40, 20, 10), "iso"), ((8, 8, 0.5), "front"), ((400, 400, 0.01), "top")],  # last: very flat
)
def test_its_depths_are_between_the_same_planes_as_vtks(
    hi: tuple[float, float, float], view: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tolerance on a depth (is this sample point visible?) must mean the same distance under both."""
    items = [_box((0, 0, 0), hi, "A")]
    camera = standard_camera(view, items)
    monkeypatch.setenv(raster.RENDERER_ENV, "vtk")
    real = raster.render_scene(items, camera, (320, 240))
    monkeypatch.setenv(raster.RENDERER_ENV, "numpy")
    ours = raster.render_scene(items, camera, (320, 240))
    assert np.allclose(ours.matrix[2], real.matrix[2], rtol=1e-6, atol=1e-9)
    both = (ours.zbuffer < 1.0) & (real.zbuffer < 1.0)
    assert both.mean() > 0.05
    assert np.percentile(np.abs(ours.zbuffer - real.zbuffer)[both], 90) < 1e-4


def test_the_setting_chooses_the_renderer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(raster.RENDERER_ENV, raising=False)
    for can, want in ((True, "vtk"), (False, "numpy")):
        monkeypatch.setattr(raster, "vtk_available", lambda can=can: can)
        assert raster.active_renderer() == want and raster.rendering_available()
    monkeypatch.setenv(raster.RENDERER_ENV, "numpy")
    monkeypatch.setattr(raster, "vtk_available", lambda: True)
    assert raster.active_renderer() == "numpy"
    monkeypatch.setenv(raster.RENDERER_ENV, "VTK")
    monkeypatch.setattr(raster, "vtk_available", lambda: False)
    assert raster.active_renderer() is None and not raster.rendering_available()
    with pytest.raises(raster.RenderUnavailable):
        raster.render_scene(*_two_boxes())
    monkeypatch.setenv(raster.RENDERER_ENV, "gpu")
    with pytest.raises(ValueError, match="auto, vtk, numpy"):
        raster.active_renderer()


def test_where_vtk_cannot_draw_a_pack_still_has_images_and_says_who_drew_them(
    step_files: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(raster.RENDERER_ENV, raising=False)
    monkeypatch.setattr(raster, "vtk_available", lambda: False)
    folder = build_context_pack(
        step_files["plate_4xM3"], tmp_path, AnalyzeOptions(no_timestamp=True), images=True
    )
    assert list((folder / "images").rglob("*.png"))
    read_me = (folder / "00_READ_ME_FIRST.md").read_text("utf-8")
    assert "drawn by the built-in software renderer" in read_me
    assert "image not drawn" not in (folder / "data" / "report.json").read_text("utf-8")
