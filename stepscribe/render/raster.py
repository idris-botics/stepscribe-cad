# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Shaded rendering: white background, black edges, fixed lights.

VTK draws off-screen. Where it cannot, the built-in software renderer (render/soft.py) draws instead;
``STEPSCRIBE_RENDERER`` chooses: ``auto`` (that rule, the default), ``vtk`` or ``numpy``.
"""

from __future__ import annotations

import atexit
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache

import numpy as np
import vtk
from PIL import Image
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

from stepscribe import mainthread
from stepscribe.geometry.occ_utils import Vec
from stepscribe.procutil import spawn_kwargs
from stepscribe.render import soft
from stepscribe.render.scene import CameraSpec, SceneItem

DEFAULT_SIZE = (1600, 1200)
EDGE_WIDTH = 1.5
DEPTH_TOL = 2e-3
DIM_COLOR = (0.82, 0.82, 0.82)
HIGHLIGHT_COLOR = (0.95, 0.25, 0.15)
RENDERER_ENV = "STEPSCRIBE_RENDERER"
RENDERERS = ("auto", "vtk", "numpy")


@dataclass
class Rendered:
    """A rendered image plus what is needed to project and test visibility of 3D points."""

    image: Image.Image
    zbuffer: np.ndarray  # (h, w) depth in [0, 1], row 0 = top
    matrix: np.ndarray  # 4x4 world -> clip
    view_size: tuple[int, int] | None = None  # size the matrix was rendered for

    def __post_init__(self) -> None:
        if self.view_size is None:
            self.view_size = self.image.size

    @property
    def size(self) -> tuple[int, int]:
        """Pixel size of the rendered view (margins added later do not change it)."""
        assert self.view_size is not None
        return self.view_size

    def project(self, p: Vec) -> tuple[float, float, float]:
        """World point -> (x pixel, y pixel from the top, depth in [0, 1])."""
        w, h = self.size
        clip = self.matrix @ np.array([p[0], p[1], p[2], 1.0])
        ndc = clip[:3] / clip[3]
        return (ndc[0] + 1) / 2 * w, (1 - (ndc[1] + 1) / 2) * h, (ndc[2] + 1) / 2

    def project_many(self, pts: np.ndarray) -> np.ndarray:
        """Vectorised :meth:`project`; returns an (N, 3) array."""
        w, h = self.size
        homog = np.c_[pts, np.ones(len(pts))] @ self.matrix.T
        ndc = homog[:, :3] / homog[:, 3:4]
        result: np.ndarray = np.c_[
            (ndc[:, 0] + 1) / 2 * w, (1 - (ndc[:, 1] + 1) / 2) * h, (ndc[:, 2] + 1) / 2
        ]
        return result

    def visible(self, x: float, y: float, depth: float) -> bool:
        """True if nothing nearer than *depth* covers pixel (x, y) (3x3 neighbourhood)."""
        w, h = self.size
        xi, yi = int(round(x)), int(round(y))
        if not (0 <= xi < w and 0 <= yi < h):
            return False
        patch = self.zbuffer[max(0, yi - 1) : yi + 2, max(0, xi - 1) : xi + 2]
        return bool(depth <= float(patch.min()) + DEPTH_TOL)

    def visible_mask(self, proj: np.ndarray) -> np.ndarray:
        """Boolean visibility for an (N, 3) array from :meth:`project_many`."""
        w, h = self.size
        xi = np.clip(np.round(proj[:, 0]).astype(int), 0, w - 1)
        yi = np.clip(np.round(proj[:, 1]).astype(int), 0, h - 1)
        inside = (proj[:, 0] >= 0) & (proj[:, 0] < w) & (proj[:, 1] >= 0) & (proj[:, 1] < h)
        mask: np.ndarray = inside & (proj[:, 2] <= self.zbuffer[yi, xi] + DEPTH_TOL)
        return mask


def _polydata(points: np.ndarray, cells: np.ndarray, n_cells: int, lines: bool) -> vtk.vtkPolyData:
    pd = vtk.vtkPolyData()
    pts = vtk.vtkPoints()
    pts.SetData(numpy_to_vtk(np.ascontiguousarray(points, dtype=np.float64), deep=True))
    pd.SetPoints(pts)
    ca = vtk.vtkCellArray()
    ca.ImportLegacyFormat(numpy_to_vtkIdTypeArray(cells.astype(np.int64), deep=True))
    pd.SetLines(ca) if lines else pd.SetPolys(ca)
    return pd


def _surface_actor(item: SceneItem, color: tuple[float, float, float]) -> vtk.vtkActor | None:
    tris = item.mesh.triangles
    if len(tris) == 0:
        return None
    cells = np.hstack([np.full((len(tris), 1), 3), tris]).ravel()
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(_polydata(item.world_vertices(), cells, len(tris), False))
    mapper.ScalarVisibilityOff()
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(*color)
    prop.SetAmbient(0.35)
    prop.SetDiffuse(0.7)
    prop.SetSpecular(0.0)
    prop.SetInterpolationToFlat()
    return actor


def _edge_actor(item: SceneItem) -> vtk.vtkActor | None:
    if not item.mesh.edges:
        return None
    pts, cells, start = [], [], 0
    rot, trans = item.matrix[:3, :3], item.matrix[:3, 3] + item.offset
    for line in item.mesh.edges:
        pts.append(line @ rot.T + trans)
        cells.append(np.r_[len(line), np.arange(start, start + len(line))])
        start += len(line)
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(_polydata(np.vstack(pts), np.concatenate(cells), len(cells), True))
    mapper.ScalarVisibilityOff()
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(0, 0, 0)
    prop.SetLineWidth(EDGE_WIDTH)
    prop.LightingOff()
    return actor


class RenderUnavailable(RuntimeError):
    """This machine cannot render images (no usable OpenGL, for example a bare virtual machine)."""


def _smoke() -> None:
    """Render one empty frame; run in a child process because a broken driver crashes the process."""
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.SetSize(8, 8)
    win.AddRenderer(vtk.vtkRenderer())
    win.Render()
    win.Finalize()


@cache
def vtk_available() -> bool:
    """True when VTK can draw off-screen here; checked once per process in a child process."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", "from stepscribe.render.raster import _smoke; _smoke()"],
            capture_output=True,
            timeout=120,
            **spawn_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def renderer_setting() -> str:
    """What ``STEPSCRIBE_RENDERER`` asks for; "auto" when it is not set."""
    value = os.environ.get(RENDERER_ENV, "").strip().lower() or "auto"
    if value not in RENDERERS:
        raise ValueError(f"{RENDERER_ENV} must be one of {', '.join(RENDERERS)}, not {value!r}")
    return value


def active_renderer() -> str | None:
    """The renderer that draws here, "vtk" or "numpy"; None when VTK is insisted on and cannot draw."""
    setting = renderer_setting()
    if setting == "numpy":
        return "numpy"
    if vtk_available():
        return "vtk"
    return "numpy" if setting == "auto" else None


def rendering_available() -> bool:
    """True when images can be drawn here."""
    return active_renderer() is not None


def keeps_one_window(platform: str | None = None) -> bool:
    """True where every drawing goes into the same render window: macOS.

    There the buffers of an off-screen window are not given back by ``Finalize``: about 37 MB stayed for every
    1600 x 1200 drawing (measured on a GitHub macOS runner, VTK 9.6.2), and the test process reached 38 GB. With one
    window, resized for each drawing, the memory stays level. Other platforms keep a window per drawing. *platform* is
    for tests.
    """
    return (platform or sys.platform) == "darwin"


_window_lock = threading.Lock()
_kept: list[vtk.vtkRenderWindow] = []  # at most one, and only where keeps_one_window() is true


def _new_window() -> vtk.vtkRenderWindow:
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.SetMultiSamples(0)
    win.SetAlphaBitPlanes(0)
    return win


def _close_kept_window() -> None:
    while _kept:
        _kept.pop().Finalize()


atexit.register(_close_kept_window)


@contextmanager
def _window_for(ren: vtk.vtkRenderer, size: tuple[int, int]) -> Iterator[vtk.vtkRenderWindow]:
    """A window of *size* showing *ren*, for one drawing."""
    if not keeps_one_window():
        win = _new_window()
        win.SetSize(*size)
        win.AddRenderer(ren)
        try:
            yield win
        finally:
            win.Finalize()
        return
    with _window_lock:  # one window, so one drawing at a time
        if not _kept:
            _kept.append(_new_window())
        win = _kept[0]
        try:
            win.SetSize(*size)
            win.AddRenderer(ren)
            yield win
            win.RemoveRenderer(ren)  # releases the drawing's own graphics objects
        except BaseException:
            _close_kept_window()  # a window left in an unknown state is not used again
            raise


def render_scene(
    items: list[SceneItem],
    camera: CameraSpec,
    size: tuple[int, int] = DEFAULT_SIZE,
    highlight: set[str] | None = None,
) -> Rendered:
    """Render *items* with an orthographic camera; deterministic (fixed lights, no multisampling)."""
    chosen = active_renderer()
    if chosen is None:
        raise RenderUnavailable("off-screen rendering does not work on this machine")
    if chosen == "numpy":
        return _draw_soft(items, camera, size, highlight)
    try:
        return mainthread.call(lambda: _draw(items, camera, size, highlight))
    except mainthread.NoMainThread as exc:
        raise RenderUnavailable(str(exc)) from exc


def _item_color(item: SceneItem, highlight: set[str] | None) -> tuple[float, float, float]:
    if highlight is None:
        return item.color
    return HIGHLIGHT_COLOR if item.key in highlight or item.part_id in highlight else DIM_COLOR


def _draw_soft(
    items: list[SceneItem],
    camera: CameraSpec,
    size: tuple[int, int],
    highlight: set[str] | None,
) -> Rendered:
    colors = [_item_color(item, highlight) for item in items]
    rgb, zbuf, matrix = soft.draw(items, camera, size, colors)
    return Rendered(Image.fromarray(rgb), zbuf, matrix)


def _draw(
    items: list[SceneItem],
    camera: CameraSpec,
    size: tuple[int, int],
    highlight: set[str] | None,
) -> Rendered:
    w, h = size
    vtk.vtkMapper.SetResolveCoincidentTopologyToPolygonOffset()
    ren = vtk.vtkRenderer()
    ren.SetBackground(1.0, 1.0, 1.0)
    ren.AutomaticLightCreationOff()
    ren.RemoveAllLights()
    key = vtk.vtkLight()
    key.SetLightTypeToHeadlight()
    key.SetIntensity(0.75)
    fill = vtk.vtkLight()
    fill.SetLightTypeToCameraLight()
    fill.SetPosition(-1.0, 1.0, 1.0)
    fill.SetFocalPoint(0, 0, 0)
    fill.SetIntensity(0.45)
    ren.AddLight(key)
    ren.AddLight(fill)
    for item in items:
        color = _item_color(item, highlight)
        for actor in (_surface_actor(item, color), _edge_actor(item)):
            if actor is not None:
                ren.AddActor(actor)
    cam = ren.GetActiveCamera()
    cam.ParallelProjectionOn()
    cam.SetPosition(*camera.position)
    cam.SetFocalPoint(*camera.focal)
    cam.SetViewUp(*camera.view_up)
    cam.SetParallelScale(camera.scale)
    ren.ResetCameraClippingRange()
    with _window_for(ren, (w, h)) as win:
        win.Render()
        grab = vtk.vtkWindowToImageFilter()
        grab.SetInput(win)
        grab.SetInputBufferTypeToRGB()
        grab.ReadFrontBufferOff()
        grab.Update()
        rgb = np.array(
            vtk_to_numpy(grab.GetOutput().GetPointData().GetScalars()).reshape(h, w, 3)[::-1],
            order="C",
        )  # a copy: nothing returned may point into memory of the window or the filter
        z = vtk.vtkFloatArray()
        win.GetZbufferData(0, 0, w - 1, h - 1, z)
        zbuf = np.array(vtk_to_numpy(z).reshape(h, w)[::-1], copy=True)
        m = cam.GetCompositeProjectionTransformMatrix(w / h, -1, 1)
        matrix = np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)])
        grab.SetInput(None)  # the filter must not keep the window alive
    return Rendered(Image.fromarray(rgb), zbuf, matrix)
