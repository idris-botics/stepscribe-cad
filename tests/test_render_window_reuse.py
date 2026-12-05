# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""One render window on macOS, where the buffers of a finished off-screen window are never given back.

The drawing tests force the one-window path on every platform, so Linux and Windows show that it draws the same
pictures as a window per drawing. The memory itself can only be measured on macOS.

All drawings here are made on the main thread: on macOS, VTK ends the process when it draws on any other thread, with a
window per drawing as much as with one window.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys

import numpy as np
import pytest

from stepscribe.geometry.tessellate import Mesh
from stepscribe.render import raster
from stepscribe.render.scene import SceneItem, standard_camera

SIZES = [(640, 480), (900, 300), (320, 320), (640, 480), (1200, 900), (321, 457)]


def _item(waves: float) -> SceneItem:
    """A wavy sheet; *waves* changes its shape, so that a picture left over from another drawing would show."""
    n = 40
    x, y = np.meshgrid(np.linspace(0, 100, n), np.linspace(0, 80, n))
    v = np.c_[x.ravel(), y.ravel(), (np.sin(x / waves) * np.cos(y / 7) * 8).ravel()]
    i = np.arange(n * n).reshape(n, n)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    t = np.r_[np.c_[a, b, c], np.c_[a, c, d]]
    mesh = Mesh(v, t, np.zeros(len(t), dtype=int), [v[i[0]], v[i[-1]]])
    return SceneItem("INS-1", "PRT-1", "sheet", mesh, np.eye(4), (0.0, 0.45, 0.7))


def _draw(index: int) -> raster.Rendered:
    item = _item(6.0 + index)
    return raster.render_scene([item], standard_camera("iso", [item]), SIZES[index])


def _same(a: raster.Rendered, b: raster.Rendered) -> None:
    assert a.size == b.size
    assert np.array_equal(np.asarray(a.image), np.asarray(b.image))
    # depth values are not bit-exact from one drawing to the next on macOS (up to 4e-7 seen, with a window each too);
    # the visibility tolerance of the product is 2e-3
    assert np.allclose(a.zbuffer, b.zbuffer, rtol=0, atol=1e-5)
    assert np.allclose(a.matrix, b.matrix)


@pytest.fixture
def one_window(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    _draw(
        0
    )  # on macOS the first drawing of a process was seen to differ from the later ones by a pixel
    raster._close_kept_window()
    yield lambda on: monkeypatch.setattr(raster, "keeps_one_window", lambda platform=None: on)
    raster._close_kept_window()


def test_only_macos_keeps_one_window() -> None:
    assert raster.keeps_one_window("darwin")
    assert not raster.keeps_one_window("linux")
    assert not raster.keeps_one_window("win32")
    assert raster.keeps_one_window() == (sys.platform == "darwin")


def test_one_window_draws_what_a_window_per_drawing_draws(one_window) -> None:  # type: ignore[no-untyped-def]
    one_window(False)
    fresh = [_draw(i) for i in range(len(SIZES))]
    assert not raster._kept
    one_window(True)
    for order in (range(len(SIZES)), reversed(range(len(SIZES)))):  # larger after smaller and back
        for i in order:
            _same(_draw(i), fresh[i])
    assert len(raster._kept) == 1
    assert raster._kept[0].GetRenderers().GetNumberOfItems() == 0  # nothing of a drawing stays


def test_an_earlier_picture_is_not_changed_by_a_later_drawing(one_window) -> None:  # type: ignore[no-untyped-def]
    one_window(True)
    first = _draw(0)
    image, depth = np.array(first.image, copy=True), first.zbuffer.copy()
    for i in (1, 4, 2):
        _draw(i)
    assert np.array_equal(np.asarray(first.image), image)
    assert np.array_equal(first.zbuffer, depth)


def test_a_failed_drawing_does_not_leave_its_window_in_use(one_window) -> None:  # type: ignore[no-untyped-def]
    one_window(True)
    before = _draw(0)
    used = raster._kept[0]
    with (
        pytest.raises(RuntimeError, match="boom"),
        raster._window_for(raster.vtk.vtkRenderer(), (64, 64)),
    ):
        raise RuntimeError("boom")
    assert not raster._kept
    _same(_draw(0), before)
    assert raster._kept[0] is not used


def _footprint_mb() -> float:
    """The physical footprint of this process, the figure macOS limits (the resident size does not show the loss)."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    buf = ctypes.create_string_buffer(1024)
    assert lib.proc_pid_rusage(os.getpid(), 2, buf) == 0  # RUSAGE_INFO_V2
    return struct.unpack_from("<Q", buf, 72)[0] / 2**20  # ri_phys_footprint


@pytest.mark.skipif(sys.platform != "darwin", reason="only on macOS: the memory kept by drawing")
def test_drawing_many_pictures_does_not_keep_their_memory() -> None:
    item = _item(9.0)
    camera = standard_camera("iso", [item])
    sizes = [(1600, 1200), (1200, 1200), (1600, 900)]
    for size in sizes:  # the first drawings build shaders and the largest buffers
        raster.render_scene([item], camera, size)
    start = _footprint_mb()
    for k in range(30):
        raster.render_scene([item], camera, sizes[k % 3])
    grown = _footprint_mb() - start
    print(f"\ngrown over 30 drawings: {grown:.0f} MB")
    assert grown < 200, grown  # a window per drawing grew by about 1000 MB here
